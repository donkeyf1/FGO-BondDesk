"""隔离测试超时、ANR 与超时后的第一帧，不使用设备或 API。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch,call
import numpy as np
import bridge,device,ds_recovery as ds,mumu_wake,relaunch,stalled_game as sg,supply,watch
from widget_control import PauseControl

SERIAL='127.0.0.1:16384'
FOREGROUND=b'mCurrentFocus=Window{acb u0 com.bilibili.fatego/.MyActivity}'
ANR=b'mCurrentFocus=Window{def u0 Application Not Responding: com.bilibili.fatego}'
PROCESSES=b"""ACTIVITY MANAGER RUNNING PROCESSES
  *APP* UID 10010 ProcessRecord{48ad 2843:com.bilibili.fatego/u0a10}
    user #0 uid=10010
    crashing=false notResponding=true
  *APP* UID 10011 ProcessRecord{efad 3213:other.app/u0a11}
    notResponding=true"""


class PolicyTests(TestCase):
    def test_explicit_opt_in_persistence_and_clear(self):
        root=self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(ds,'CONFIG',Path(root)/'opt.json'))
        self.enterContext(patch.dict(ds.os.environ,{'DEEPSEEK_API_KEY':'offline'}))
        for d in ({},{'enabled':True},{'enabled':False,'bbcTakeover':True,'restartGame':True}):
            self.assertEqual(ds.recovery_options(d),dict(restartGame=False,bbcTakeover=False,stallMinutes=8))
        row=ds.api(dict(op='ds-save',enabled=True,bbcTakeover=True,stallMinutes=12,restartGame=False))
        self.assertTrue(row['bbcTakeover'])
        self.assertNotIn('offline',str(row))
        self.assertEqual(ds.api(dict(op='ds-save',enabled=True)),row)
        for bad in [True,-1,0,2,61,8.2,'10']:
            with self.assertRaisesRegex(RuntimeError,'整数分钟'):
                ds.api(dict(op='ds-save',enabled=True,bbcTakeover=True,stallMinutes=bad))
            self.assertEqual(ds.api(dict(op='ds-status')),row)
        self.assertFalse(ds.api(dict(op='ds-save',enabled=False))['bbcTakeover'])
        self.assertFalse(ds.api(dict(op='ds-save',enabled=True))['bbcTakeover'])
        self.assertFalse(ds.api(dict(op='ds-clear'))['restartGame'])

    def test_current_foreground_only(self):
        normal=PROCESSES.replace(b'notResponding=true',b'notResponding=false',1)
        self.assertEqual(sg.process_info(FOREGROUND,normal),sg.Process(2843,False))
        self.assertEqual(sg.process_info(FOREGROUND,PROCESSES),sg.Process(2843,True))
        self.assertEqual(sg.process_info(ANR,PROCESSES),sg.Process(2843,True))
        self.assertIsNone(sg.process_info(ANR,normal))
        for other in (b'',b'mCurrentFocus=null',ANR.replace(b'fatego',b'fatego.other'),
                      FOREGROUND.replace(b'fatego/',b'fatego:x/'),ANR+b'\n'+FOREGROUND):
            self.assertIsNone(sg.process_info(other,PROCESSES))
        for table in (b'',PROCESSES+PROCESSES,PROCESSES.replace(b'fatego',b'fatego.other')):
            self.assertIsNone(sg.process_info(FOREGROUND,table))
        old=PROCESSES.split(b'crashing')[0]+b' Last ANR\n  notResponding=true'
        self.assertEqual(sg.process_info(FOREGROUND,old),sg.Process(2843,False))


class StalledGame(TestCase):
    def setUp(self):
        self.opts=dict(enabled=True,bbcTakeover=True,restartGame=True,stallMinutes=3)
        self.enterContext(patch.object(ds,'settings',return_value=self.opts))
        self.enterContext(patch.object(device,'SERIAL',SERIAL))
        self.enterContext(patch.object(bridge,'_SERIAL',SERIAL))
        self.enterContext(patch.object(mumu_wake,'bind',return_value=None))
        self.enterContext(patch('time.sleep'))
        self.policy=sg.Policy.load()
        self.ctrl=PauseControl()
        self.log=Mock()
        self.dev=device.Device(self.log,Mock(return_value=False))
        self.dev.ds_batch=True
        self.dev.bbc_active=True
        self.dev.recovery_policy=self.policy
        self.dev.expected={'server':'CH','team':'A'}
        self.dev.ds_quest={'name':'示例'}
        self.dev.run=Mock(side_effect=AssertionError('no adb'))
        self.status={'device_running':True,'popup_queue_size':0,'battle_settings':dict(battle_type_index=0,run_times=1)}
        self.state=self.enterContext(patch.object(bridge,'state',return_value=self.status))
        self.cfg=self.enterContext(patch.object(bridge,'_request',return_value={'config':dict(self.dev.expected)}))
        self.idle=self.enterContext(patch.object(bridge,'bbc_idle',return_value=dict(self.dev.expected)))
        self.stop=self.enterContext(patch.object(bridge,'stop'))
        self.probe=self.enterContext(patch.object(sg,'probe',return_value=sg.Process(2843,False)))
        self.request=self.enterContext(patch.object(ds,'request',side_effect=AssertionError('no network')))
        self.gate=sg.Detector(self.dev)
        self.image=np.full((720,1280,3),30,np.uint8)
        self.batch=watch.Settlement(watch.Evidence(1),Mock())
        self.batch.tracker.fighting=True

    def check(self,t,scene='battle'):
        return self.gate.review(self.dev,self.image,scene,t,self.status,self.batch,self.ctrl)

    def until(self):
        for t in range(0,181,10):self.assertIsNone(self.check(t))

    def test_deadline_and_identity(self):
        self.until()
        self.cfg.assert_not_called()
        self.assertEqual(self.check(181),sg.Ticket(sg.Process(2843,False),True,0,'battle'))
        self.request.assert_not_called()
        self.stop.assert_not_called()
        self.dev.run.assert_not_called()

    def test_motion_long_sleep_and_count_changes_restart_the_timer(self):
        self.until()
        self.image[:]=170
        self.assertIsNone(self.check(181))
        self.assertIsNone(self.check(540))
        self.assertIsNone(self.check(541))
        self.status['battle_settings']['run_times']=0
        for t in range(542,781,10):self.assertIsNone(self.check(t))
        self.cfg.assert_not_called()

    def battle_panel(self):
        import resume_retry
        self.image[14:32,910:968]=255
        self.image[50:71,900:968]=255
        self.image[89:107,886:966]=255
        self.enterContext(patch.object(resume_retry.rv,'_templates',return_value={'attack':1,'menu':2}))
        self.enterContext(patch.object(resume_retry.rv,'_match',return_value=True))

    def test_battle_background_does_not_hide_stall(self):
        import diagnostics
        self.battle_panel()
        st=diagnostics.BBCStallWatch()
        with patch.object(diagnostics,'stall') as logged:
            for sec in range(182):
                self.image[115:540]=(sec*67)%255
                st.observe(self.image,('battle',0,1),sec,'等待战斗',145)
                hint=self.check(sec)
                if sec<181:self.assertIsNone(hint)
            self.assertEqual(hint,sg.Ticket(sg.Process(2843,False),True,0,'battle'))
            logged.assert_called_once_with('等待战斗',145)
        self.stop.assert_not_called()
        self.request.assert_not_called()

    def test_each_battle_progress_indicator_resets_timeout(self):
        self.battle_panel()
        start=0
        for x,y in [(918,12),(917,52),(909,88),(229,558),(836,627)]:
            for sec in range(start,start+181,10):
                self.assertIsNone(self.check(sec))
            self.image[y:y+18,x:x+35]=128
            start+=181
            self.assertIsNone(self.check(start))
            self.assertEqual(self.gate.since,start)
        self.stop.assert_not_called()
        self.cfg.assert_not_called()

    def test_default_or_no_live_batch_is_passive(self):
        for policy in (None,sg.Policy(SERIAL),sg.Policy(SERIAL,False,True,3),self.policy):
            self.dev.recovery_policy=policy
            self.dev.ds_batch=policy!=self.policy
            self.gate=sg.Detector(self.dev)
            for t in range(0,7202,10):self.assertIsNone(self.check(t))
        self.probe.assert_not_called()
        self.cfg.assert_not_called()
        self.request.assert_not_called()

    def test_no_takeover_on_ambiguous_progress_player_pause_or_supply(self):
        for block in ('new job','mismatch','supply','unknown','popup','paused','after','serial','timeout','proof','disabled'):
            with self.subTest(block=block):
                self.gate=sg.Detector(self.dev)
                self.until()
                from contextlib import ExitStack
                with ExitStack() as stack:
                    def mock(obj,name,value):stack.enter_context(patch.object(obj,name,value))
                    if block=='new job':mock(self.cfg,'return_value',{'config':{'team':'B'}})
                    if block=='mismatch':mock(self.batch,'mismatch',2)
                    if block=='supply':mock(supply,'meter',lambda d:SimpleNamespace(frame=object(),pending=None))
                    if block=='unknown':mock(self.probe,'return_value',None)
                    if block=='popup':stack.enter_context(patch.dict(self.status,popup_queue_size=1))
                    if block=='paused':mock(self.dev,'cancelled',lambda:True)
                    if block=='after':mock(self.ctrl,'_mode','after')
                    if block=='serial':mock(device,'SERIAL','127.0.0.1:16416')
                    if block=='timeout':mock(self.cfg,'side_effect',bridge.ReadInterrupted())
                    if block=='proof':mock(self.batch.tracker,'hits',1)
                    if block=='disabled':stack.enter_context(patch.dict(self.opts,enabled=False))
                    self.assertIsNone(self.check(181))
        self.request.assert_not_called()
        self.dev.run.assert_not_called()

    def test_anr_stopped_and_rechecked_before_single_close(self):
        self.probe.return_value=sg.Process(2843,True)
        self.until()
        ticket=self.check(181)
        with self.assertRaises(RuntimeError):sg.restart(self.dev,ticket.process,self.ctrl,during_bbc=True)
        self.dev.bbc_active=False
        self.dev.run.side_effect=None
        with patch.object(relaunch,'on_launcher',side_effect=[False,True]):
            sg.restart(self.dev,ticket.process,self.ctrl,during_bbc=True)
        self.dev.run.assert_called_once_with('shell','am','force-stop','com.bilibili.fatego')
        self.request.assert_not_called()

    def test_no_close_if_recovered_changed_cancelled_unverified_or_disabled(self):
        self.dev.bbc_active=False
        identity=sg.Process(2843,True)
        for next_ in (None,sg.Process(2843,False),sg.Process(2424,True)):
            self.probe.side_effect=[identity,next_]
            with self.assertRaises(RuntimeError):sg.restart(self.dev,identity,self.ctrl,during_bbc=False)
        self.probe.side_effect=None
        self.probe.return_value=identity
        with patch.dict(self.opts,restartGame=False):
            with self.assertRaises(RuntimeError):sg.restart(self.dev,identity,self.ctrl,during_bbc=False)
        self.ctrl.request('now')
        with self.assertRaises(RuntimeError):sg.restart(self.dev,identity,self.ctrl,during_bbc=True)
        self.dev.run.assert_not_called()

    def replay(self,first_after,*,kind='battle',after=None):
        self.dev.bbc_active=False
        self.enterContext(patch.object(watch,'time',monotonic=Mock(side_effect=range(0,800,10))))
        self.start=self.enterContext(patch.object(bridge,'start_batch',side_effect=lambda n,c,s:s()))
        def state():
            state=dict(self.status,device_running=not self.stop.called)
            if after is not None and self.stop.called:state.update(after)
            return state
        self.state.side_effect=state
        self.dev.snap=Mock(return_value=(b'',self.image,None))
        phases=iter(first_after)
        def classify(image):
            name=next(phases) if self.stop.called else kind
            return dict(kind=name,proof=name in ('loot','repeat','victory'),evidence=name)
        self.enterContext(patch.object(watch.rv,'detect_frame',side_effect=classify))
        self.enterContext(patch('diagnostics.incident'))
        self.enterContext(patch('diagnostics.stall'))
        self.commit=Mock()
        return watch.launch(self.dev,1,self.log,self.commit,self.dev.cancelled,control=self.ctrl)

    def test_live_battle_handoff_does_not_send_start_twice(self):
        with self.assertRaises(sg.Interrupted) as info:self.replay(['battle'])
        self.assertEqual(info.exception.route,'battle')
        self.stop.assert_called_once()
        self.start.assert_called_once()
        self.commit.assert_not_called()
        self.request.assert_not_called()

    def test_battle_settles_while_stopping(self):
        result=self.replay(['loot','loot','loot'])
        self.assertEqual(result.won,1)
        self.commit.assert_called_once_with(1,'loot')
        self.stop.assert_called_once()
        self.start.assert_called_once()
        self.request.assert_not_called()

    def test_network_request_only_after_stop(self):
        def assist(dev,a,stage,**kwargs):
            self.assertTrue(self.stop.called)
            self.assertFalse(dev.bbc_active)
            self.assertEqual(stage,'网络重连')
            return True
        with patch.object(ds,'fallback',side_effect=assist) as fallback:
            with self.assertRaises(sg.Interrupted) as info:
                self.replay(['disconnect','battle'],kind='disconnect')
            self.assertEqual(info.exception.route,'battle')
            fallback.assert_called_once()

    def test_single_result_while_stopping_requires_count_drop(self):
        after=dict(battle_settings=dict(battle_type_index=0,run_times=0))
        result=self.replay(['victory','unknown','unknown'],after=after)
        self.assertEqual(result.won,1)
        self.commit.assert_called_once_with(1,'victory')
        self.stop.assert_called_once()
        self.start.assert_called_once()

    def test_no_handoff_with_stale_settings_after_stop(self):
        with self.assertRaisesRegex(RuntimeError,'次数或弹窗发生变化'):
            self.replay(['battle'],after=dict(battle_settings=None))
        self.commit.assert_not_called()
        self.request.assert_not_called()

    def test_no_handoff_when_script_changes_after_stop(self):
        self.idle.return_value={'server':'CH','team':'B'}
        with self.assertRaisesRegex(RuntimeError,'编成已变化'):
            self.replay(['battle'])
        self.commit.assert_not_called()
        self.request.assert_not_called()
        self.start.assert_called_once()
        self.stop.assert_called_once()
        self.commit.assert_not_called()
