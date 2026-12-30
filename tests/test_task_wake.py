"""模拟一轮自动运行中的设备故障，不连接模拟器或 BBC。"""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch
import subprocess
import numpy as np
import bridge,device,engine,frameio,mumu_wake,task_wake,watch


class TaskRecovery(TestCase):
    def setUp(self):
        self.serial='127.0.0.1:16384'
        self.enterContext(patch.object(device,'SERIAL',self.serial))
        self.enterContext(patch.object(bridge,'_SERIAL',self.serial))
        self.binding=object()
        self.bind=self.enterContext(patch.object(mumu_wake,'bind',return_value=self.binding))
        self.restore=self.enterContext(patch.object(mumu_wake,'try_resume',return_value=True))
        self.alive=self.enterContext(patch.object(mumu_wake,'is_suspended',return_value=False))
        self.enterContext(patch.object(task_wake,'time'))
        self.cmd=self.enterContext(patch.object(subprocess,'check_output',side_effect=AssertionError('offline')))
        self.exchange=self.enterContext(patch.object(bridge,'_exchange',side_effect=AssertionError('offline')))
        self.log=Mock()
        self.cancel=Mock(return_value=False)
        self.ctrl=SimpleNamespace(mode=None)
        self.dev=device.Device(self.log,self.cancel)
        self.screen=np.zeros((720,1280,3),np.uint8)

    def scope(self):
        return task_wake.scope(self.cancel,self.log,self.ctrl)

    def test_context_bound_once_for_multiple_devices_and_battle(self):
        self.cmd.side_effect=[subprocess.TimeoutExpired('focus',8),b'game',b'',b'current']
        with self.scope() as w:
            self.assertEqual(self.dev.run(*frameio.FOCUS),b'game')
            team=device.Device(self.log,self.cancel)
            self.assertEqual(team.run(*frameio.FOCUS),b'current')
            with task_wake.battle():
                self.assertIsNone(task_wake.current())
                self.assertIs(watch.EmulatorWatch(lambda:True,self.log).binding,self.binding)
            self.assertIs(task_wake.current(),w)
            self.assertEqual(w.generation,2)
        self.assertIsNone(task_wake.current())
        self.bind.assert_called_once()
        self.assertEqual(self.restore.call_count,2)

    def test_failing_screen_read_keeps_first_fresh_view(self):
        err=frameio.CaptureError([frameio.Attempt('PNG',0,'返回为空')])
        self.dev.capture.get=Mock(side_effect=[err,(b'image',self.screen)])
        self.dev.capture.attempts=(frameio.Attempt('PNG',100,'通过'),)
        with self.scope(),patch.object(device,'classify',return_value='edit'):
            self.assertIs(self.dev.peek()[1],self.screen)
            self.assertEqual(self.dev._seen_wake,1)
            self.assertEqual(self.dev.capture.get.call_count,2)
        self.restore.assert_called_once()

    def test_early_recovery_on_adb_timeout_and_no_start_replay(self):
        self.cmd.side_effect=[subprocess.TimeoutExpired('shot',4),b'png']
        self.exchange.side_effect=[bridge.ReadInterrupted('reply lost'),{'state':'done'}]
        with self.scope():
            self.assertEqual(self.dev._screen_data(None,self.serial,frameio.COMMANDS['PNG']),b'png')
            with self.assertRaises(bridge.ReadInterrupted):
                bridge._request('bond_ember_start',{'kind':'sell'})
            self.assertEqual(bridge._request('bond_ember_status',{'token':'fixture'})['state'],'done')
        self.assertEqual(self.exchange.call_count,2)
        self.restore.assert_called_once()

    def test_ember_support_and_idle_queries_retry_only_read(self):
        with self.scope() as w:
            for op in ('bond_ember_status','bond_assist_status','get_status','get_config','get_settings'):
                fault={'ready':True,'device_available':False} if op=='get_status' else bridge.ReadInterrupted('no reply')
                self.exchange.side_effect=[fault,{'ok':True}]
                self.assertEqual(bridge._request(op),{'ok':True})
            self.assertEqual(w.generation,5)
            self.assertEqual(self.exchange.call_count,10)

    def test_never_retry_writes_or_unknown_commands(self):
        self.cmd.side_effect=OSError('unknown')
        self.exchange.side_effect=bridge.ReadInterrupted('unknown')
        with self.scope():
            for op in ('bond_ember_start','bond_assist_select','set_run_times','start_battle','stop_battle',
                       'popup_response','bond_script_bind','bond_slots_release','other'):
                with self.assertRaises(bridge.ReadInterrupted):bridge._request(op)
            for op in [('shell','input','tap',640,500),('shell','input','swipe',5,5,9,9),
                       ('shell','am','force-stop','fixture'),('shell','am','start')]:
                with self.assertRaises(RuntimeError):self.dev.run(*op)
        self.assertEqual(self.cmd.call_count,4)
        self.assertEqual(self.exchange.call_count,9)
        self.restore.assert_not_called()

    def test_ignore_wrong_device_cancel_pause_size_and_no_context(self):
        self.cmd.side_effect=OSError('absent')
        with self.assertRaises(RuntimeError):self.dev.run(*frameio.FOCUS)
        with self.scope():
            for cancel,mode,changed in ((True,None,False),(False,'after',False),(False,None,True)):
                self.ctrl.mode=mode
                self.cancel.return_value=cancel
                bridge._SERIAL='different' if changed else self.serial
                with self.assertRaises(RuntimeError):self.dev.run(*frameio.FOCUS)
            bridge._SERIAL=self.serial
            bad=frameio.CaptureError([frameio.Attempt('PNG',1,'尺寸不符',(800,600))])
            with self.assertRaises(frameio.CaptureError):task_wake.frame(Mock(side_effect=bad))
        self.restore.assert_not_called()

    def test_volatile_read_or_replaced_process_never_sends_input(self):
        self.alive.return_value=None
        self.cmd.side_effect=[OSError('gone'),b'other']
        with self.scope():
            with self.assertRaisesRegex(RuntimeError,'原实例'):self.dev.run(*frameio.FOCUS)
            with self.assertRaisesRegex(RuntimeError,'尚未恢复'):self.dev.run('shell','input','tap',40,90)
        self.assertEqual(self.cmd.call_count,2)

    def test_changed_button_rejects_old_input(self):
        self.dev._seen_view=self.screen
        changed=self.screen.copy()
        changed[450:550,600:680]=200
        self.dev.peek=Mock(return_value=(None,changed,'edit'))
        with self.scope() as w:
            w.generation=1
            with self.assertRaisesRegex(RuntimeError,'按钮已变化'):
                self.dev.run('shell','input','tap',640,511)
        self.cmd.assert_not_called()

    def test_pending_resume_blocks_new_commands_but_permits_cleanup(self):
        with self.scope() as w:
            w.pending=True
            for op in ('bond_ember_start','bond_assist_select','start_battle','popup_response'):
                with self.assertRaisesRegex(RuntimeError,'尚未恢复'):bridge._request(op)
            with self.assertRaisesRegex(RuntimeError,'尚未恢复'):
                self.dev.run('shell','am','force-stop','fixture')
            self.exchange.assert_not_called()
            self.cmd.assert_not_called()
            self.exchange.side_effect=[{},{}]
            bridge._request('stop_battle')
            bridge._request('bond_slots_release',{'token':'fixture'})
            self.assertEqual(self.exchange.call_count,2)

    def test_only_team_is_enabled_check_is_read_only(self):
        cfg={'runs':1,'steps':[{'start':1,'end':1}],'feeds':[]}
        from contextlib import nullcontext
        with patch.object(engine,'exclusive',nullcontext),patch.object(engine,'_preview',side_effect=lambda *args:task_wake.current()):
            args=(cfg,1,1,self.serial,self.log,self.cancel,Mock())
            self.assertIsNone(engine.run('check',*args))
            self.bind.assert_not_called()
            self.assertIsNotNone(engine.run('team',*args))
            self.bind.assert_called_once()
        self.assertIsNone(task_wake.current())
