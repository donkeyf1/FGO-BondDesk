"""只使用全新的临时配置、假密钥和模拟连接。"""
import os
import queue
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import live_ai as ai


class SharedSettings(TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.file = Path(temp)/'deepseek.json'
        self.enterContext(patch.object(ai.ds, 'CONFIG', self.file))
        self.enterContext(patch.dict(os.environ, DEEPSEEK_API_KEY=''))
        self.guard = self.enterContext(patch.object(ai.engine,'exclusive',side_effect=nullcontext))
        self.request = self.enterContext(patch.object(ai.ds,'request',return_value={'ok':True}))
        self.secret = 'fake-test-value-019'
        self.protect = self.enterContext(patch.object(ai.ds,'protect',side_effect=lambda value,*args:value[::-1]))

    def test_screen_consent_defaults_and_persistence(self):
        self.assertFalse(ai._call('ds-status',screen_flags=True)[0]['maskGame'])
        self.assertIsNone(ai._call('ds-save',self.secret,True,mask_game=False)[0])
        self.assertFalse(self.file.exists())
        flags,_=ai._call('ds-save',self.secret,True,mask_game=False,confirmed=True,screen_flags=True)
        self.assertTrue(flags['screenNotice'])
        self.assertTrue(ai.ds.full_game_frame(ai.ds.settings()))
        ai._call('ds-save',enabled=True,mask_game=True)
        self.assertFalse(ai.ds.full_game_frame(ai.ds.settings()))
        self.assertIsNone(ai._call('ds-save',enabled=True,mask_game=False)[0])
        self.assertFalse(ai.ds.full_game_frame(ai.ds.settings()))
        self.request.assert_not_called()

    def test_masked_status_does_not_decrypt_key(self):
        flags,_ = ai._call('ds-save', self.secret, enabled=True)
        self.assertEqual(flags,dict(enabled=True,saved=True,env=False))
        self.assertNotIn(self.secret,self.file.read_text('utf-8'))
        self.protect.reset_mock()
        self.assertEqual(ai._call('ds-status')[0],flags)
        self.protect.assert_not_called()
        self.assertNotIn(self.secret,str(flags))
        self.request.assert_not_called()

    def test_probe_does_not_persist_new_key(self):
        q = queue.Queue()
        ai._probe(self.secret,q)
        flags,message=q.get_nowait()
        self.assertEqual(flags,{})
        self.assertIn('保存',message)
        self.assertFalse(self.file.exists())
        key,parts=self.request.call_args.args
        self.assertEqual(key,self.secret)
        self.assertEqual([p['type'] for p in parts],['text'])
        self.assertNotIn(key,str(parts))
        self.guard.assert_not_called()

    def test_keep_existing_while_toggling_then_clear(self):
        ai._call('ds-save',self.secret)
        self.assertTrue(ai._call('ds-save',enabled=True)[0]['enabled'])
        ai._call('ds-test')
        self.assertEqual(self.request.call_args.args[0],self.secret)
        flags,_=ai._call('ds-clear')
        self.assertFalse(flags['saved'] or flags['enabled'])
        self.assertFalse(self.file.exists())

    def test_environment_fallback_survives_clear(self):
        with patch.dict(os.environ,DEEPSEEK_API_KEY=self.secret):
            self.assertEqual(ai._call('ds-save',enabled=True)[0],dict(saved=False,enabled=True,env=True))
            self.assertNotIn(self.secret,self.file.read_text('utf-8'))
            self.assertEqual(ai._call('ds-clear')[0],dict(saved=False,enabled=False,env=True))

    def test_errors_hide_paths_and_credentials(self):
        for error in (RuntimeError(self.secret),OSError(str(self.file)),ValueError(self.secret)):
            self.request.side_effect=error
            flags,message=ai._call('ds-test',self.secret)
            self.assertIsNone(flags)
            self.assertNotIn(self.secret,message)
            self.assertNotIn(str(self.file),message)

    def test_busy_does_not_touch_configuration(self):
        self.guard.side_effect=RuntimeError('另一窗口正在执行，请勿重复启动。')
        flags,message=ai._call('ds-save',self.secret,True)
        self.assertIsNone(flags)
        self.assertIn('任务',message)
        self.assertFalse(self.file.exists())

    def test_invalid_token_never_dispatched(self):
        flags,message=ai._call('ds-test','fake')
        self.assertIsNone(flags)
        self.assertIn('格式',message)
        self.request.assert_not_called()
