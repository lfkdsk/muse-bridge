import asyncio
import json
import unittest
from bridge import NoCommands, connect, create, get, relay, accept, prompt

def event(mid,text,role='user',chat=None):
    return {'type':'event','event':'message.'+role,'payload':{
        'message_id':mid,'role':role,'content':text,'session_id':chat}}

class FakeLink:
    def __init__(self):
        self.sent=[]
        self.events=[]
    async def send_chat(self,text,session_id):
        self.sent.append((text,session_id))
        return {'ok':True,'response':{'result':{'message_id':'device'}}}
    async def subscribe_chat(self,session_id):
        for item in self.events:
            yield item

class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db=connect(':memory:')
        self.addCleanup(self.db.close)
        self.link=FakeLink()
        self.id=create(self.db,'owner','选什么？',['摘要','详情'],60)
    def row(self):
        return get(self.db,self.id)
    def test_card(self):
        body=prompt(self.row())
        self.assertIn('单选提问工具',body)
        self.assertIn('若无法显示卡片',body)
        self.assertIn('B. 详情',body)
        self.db.execute("UPDATE decisions SET state='waiting'")
        self.assertTrue(accept(self.db,self.row(),'B. 详情'))
        self.assertEqual(json.loads(self.row()['reply']),dict(choice='B',option='详情',comment=''))

    def test_card_label_only(self):
        self.db.execute("UPDATE decisions SET state='waiting'")
        self.assertTrue(accept(self.db,self.row(),'摘要'))
        self.assertEqual(json.loads(self.row()['reply'])['choice'],'A')

    async def test_only_matching_user(self):
        self.link.events=[event('device','A'),event('1','A','assistant'),event('2','A',chat='other'),
                          event('3','C'), event('3','A'), event('4','B，先备份',chat=self.id)]
        await relay(self.db,self.row(),self.link)
        self.assertEqual(self.link.sent[0][1],self.id)
        self.assertEqual(json.loads(self.row()['reply']),dict(choice='B',option='详情',comment='先备份'))
        self.assertFalse(accept(self.db,self.row(),'A'))
    async def test_resume_without_resending(self):
        await relay(self.db,self.row(),self.link)
        self.assertEqual(self.row()['state'],'waiting')
        self.link.events=[event('mobile','a')]
        await relay(self.db,self.row(),self.link)
        self.assertEqual(self.row()['state'],'answered')
        self.assertEqual(len(self.link.sent),1)
    async def test_timeout(self):
        self.db.execute('update decisions set expires=0')
        await relay(self.db,self.row(),self.link)
        self.assertEqual(self.row()['state'],'expired')
        self.assertFalse(self.link.sent)
    async def test_parallel(self):
        second=create(self.db,'owner','另一个问题',['左','右'],60)
        self.link.events=[event('1','B',chat=second),event('2','A',chat=self.id)]
        await asyncio.gather(relay(self.db,self.row(),self.link),relay(self.db,get(self.db,second),self.link))
        self.assertEqual(json.loads(self.row()['reply'])['choice'],'A')
        self.assertEqual(json.loads(get(self.db,second)['reply'])['choice'],'B')
    def test_commands_off(self):
        self.assertEqual(NoCommands().specs(),{})
        self.assertFalse(NoCommands().run('exec')['ok'])

class SetupTests(unittest.TestCase):
    def setUp(self):
        from mac_pair import ConfirmSetup
        from unittest.mock import Mock
        self.controller = object.__new__(ConfirmSetup)
        self.controller.token_only = False
        self.controller._network = Mock()
        self.controller.send_encrypted_json = Mock()
        self.controller.send_status = Mock()

    def test_capabilities(self):
        from unittest.mock import patch
        from mac_pair import SetupController
        with patch.object(SetupController, "device_info", side_effect=lambda: {"network_ready":True}):
            for token_only in (True, False):
                self.controller.token_only = token_only
                info = self.controller.device_info()
                self.assertEqual(info["mgcommands"], 1)
                self.assertEqual(info["wifi"], "none" if token_only else "required")
                self.assertEqual("network_ready" in info, not token_only)

    def test_existing_network_only(self):
        c = self.controller
        for online in (True,False):
            c._network.cached_online.return_value = online
            c._handle_wifi_scan()
            networks = c.send_encrypted_json.call_args.args[0]["networks"]
            self.assertEqual([n["ssid"] for n in networks], ["Use current connection"] if online else [])

    def test_no_wifi_provision(self):
        import threading
        from unittest.mock import Mock
        from mac_pair import ConfirmSetup
        done = threading.Event()
        pairing = Mock()
        pairing.mark_provisioning.return_value = 1
        pairing.commit_provisioning.side_effect = lambda generation, save: save()
        saved = []
        c = ConfirmSetup(pairing=pairing, identity=Mock(), version="test",
                         transport=Mock(), network=Mock(),
                         provision=lambda creds, commit: commit(lambda: saved.append(creds) or True),
                         on_complete=done.set)
        c.token_only = True
        c.send_status = Mock()
        c._handle_provision(dict(token_type="device",access_token="fixture",refresh_token="fixture"))
        self.assertTrue(done.wait(2))
        self.assertEqual(len(saved),1)
        c.send_status.assert_called_once_with("auth_ok",1)
        c._network.is_online.assert_not_called()

    def test_reject_password(self):
        c = self.controller
        c._handle_provision({"ssid":"test","password":"test"})
        c.send_status.assert_called_once_with("error_wifi_unsupported")

if __name__=='__main__':
    unittest.main()
