import asyncio
import json
import os
from pathlib import Path
import runpy
import shlex
import sys
import tempfile
import unittest

from musegadget.service import Service


class LinkTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(tmp.cleanup)
        self.socket = tmp.name + '/service.sock'
        self.env = dict(os.environ, HOME=tmp.name, MUSEGADGET_SOCKET=self.socket)
        self.env.pop('MUSE_BRIDGE_LINK', None)
        self.sent = []
        self.queue = asyncio.Queue()
        self.connected = True
        self.subscribed = None

        class LocalService(Service):
            def _routable(inner):
                return self if self.connected else None

        service = LocalService(identity=None, executor=None)
        service._current = self
        self.server = await asyncio.start_unix_server(service._handle_local, self.socket)
        self.addAsyncCleanup(self.server.wait_closed)
        self.addCleanup(self.server.close)

    async def subscribe_chat(self, ident, opened):
        self.subscribed = ident
        opened.set()
        while True:
            yield await self.queue.get()

    async def send_chat(self, message, ident):
        self.assertEqual(self.subscribed, ident)
        self.sent.append(ident)
        for mid, value in [('echo', 'A'), ('phone', 'B，附言')]:
            self.queue.put_nowait({'type':'event','event':'message.user',
                'payload':{'role':'user','session_id':ident,'message_id':mid,'content':value}})
        return {'ok':True,'response':{'result':{'message_id':'echo'}}}

    async def cli(self, *args, code=0):
        proc = await asyncio.create_subprocess_exec(
            sys.executable, '-B', str(Path(__file__).with_name('bridge.py')), *args,
            env=self.env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), 10)
        self.assertEqual(proc.returncode, code, err.decode())
        return json.loads(out) if out else None

    async def test_existing_service_no_credentials(self):
        result = await self.cli('--link','ask','选择','左','右','--timeout','6')
        self.assertEqual(result['choice'], 'B')
        self.assertEqual(result['comment'], '附言')
        self.assertEqual(self.sent, [result['request_id']])
        self.assertEqual(await self.cli('--link','status',result['request_id']),result)
        self.assertFalse((Path(self.env['HOME'])/'.local/state/muse-bridge/gadget').exists())

    async def test_background(self):
        job = await self.cli('--link','ask','--background','--timeout','8','选择','左','右')
        for _ in range(10):
            await asyncio.sleep(.2)
            result = await self.cli('--link','status',job['request_id'])
            if result['status']=='answered':
                break
        self.assertEqual(result['choice'],'B')
        self.assertEqual(len(self.sent),1)

    async def test_no_socket_no_fallback(self):
        self.env['MUSEGADGET_SOCKET'] += '.missing'
        await self.cli('--link','demo',code=2)
        self.assertEqual(self.sent,[])

    def test_remote_arguments(self):
        command = runpy.run_path(str(Path(__file__).with_name('muse-remote')))['command']
        args = ['ask','--background',"Alice's report?",'a b','price $5']
        self.assertEqual(shlex.split(command('box',args)[-1])[1:],args)
        with self.assertRaises(ValueError):
            command('-bad',args)


if __name__ == '__main__':
    unittest.main()
