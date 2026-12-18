import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from cc_router import Router, MuseCommands
from cc_mcp import tools


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name).resolve()
        self.r=Router(self.path,{'demo':str(self.path)})
        self.s={'session':'demo1'}
        self.request=dict(self.s,message='hello')

    def create(self):
        return self.r.call('create_session',dict(self.request,project='demo'))

    def test_restricted(self):
        for project in ('..','/tmp','other'):
            with self.assertRaises(ValueError):
                self.r.call('create_session',dict(self.request,project=project))
        with self.assertRaises(ValueError):
            self.r.call('send_message',self.request)
        cmd=MuseCommands(self.r)
        self.assertEqual(len(cmd.specs()),5)
        self.assertFalse(cmd.run('system.run',{})['ok'])
        self.assertEqual(len(tools(None)),5)
        self.assertEqual([x['name'] for x in tools('alias')],['reply'])

    def test_resume(self):
        self.create()
        j=self.r.take()
        self.assertFalse(j['started'])
        with self.assertRaises(ValueError):
            self.r.call('resume_session',self.request)
        with patch('subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(
                dict(session_id=j['id'],result='ok')))) as run:
            self.r.execute(j)
            self.assertNotIn('hello',run.call_args.args[0])
            self.assertIn('--restricted',run.call_args.args[0])
        self.assertEqual(self.r.call('get_progress',self.s)['reply'],'ok')
        self.r.call('resume_session',self.request)
        next_job=self.r.take()
        self.assertTrue(next_job['started'])
        self.assertEqual(next_job['id'],j['id'])

    def test_queue(self):
        self.create()
        j=self.r.take()
        self.r.call('send_message',self.request)
        self.assertIsNone(self.r.take())
        self.r.finish(j,'done')
        self.assertEqual(self.r.take()['name'],'demo1')

    def test_channel(self):
        token=self.r.enroll('demo1','demo',self.path)
        self.r.call('send_message',self.request)
        self.assertIsNone(self.r.take())
        j=self.r.take(token)
        self.assertEqual(j['message'],'hello')
        self.r.finish(j,'answer')
        self.assertEqual(self.r.call('get_progress',self.s)['reply'],'answer')
        with self.assertRaises(ValueError):
            self.r.enroll('demo1','demo',self.path)

    def test_activity_scope(self):
        result=[dict(kind='interactive',cwd=str(self.path),name='hidden'),
                dict(kind='interactive',cwd='/another',name='private')]
        with patch('subprocess.run',return_value=SimpleNamespace(stdout=json.dumps(result))):
            info=self.r.call('list_sessions',{})
        self.assertEqual(info['interactive_counts'],{'demo':1})
        self.assertNotIn('hidden',str(info))
        self.assertNotIn('/another',str(info))

    @patch.object(Router,'activity',return_value={})
    def test_removed_project(self,unused):
        self.create()
        self.r.allowed.clear()
        self.assertIsNone(self.r.take())
        self.assertEqual(self.r.call('list_sessions',{})['sessions'],[])


if __name__=='__main__':
    unittest.main()
