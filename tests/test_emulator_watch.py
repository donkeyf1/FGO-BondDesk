"""真实观察循环与故障恢复决策。设备、进程、BBC 返回值和时间均为隔离输入。"""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch, call
import numpy as np

import bridge
import device
import diagnostics
import ds_recovery
import frameio
import mumu_wake
import watch
import resume_retry


def capture_error(size=False):
    if size:
        return frameio.CaptureError([frameio.Attempt('PNG',100,'尺寸不符',(800,600))])
    return frameio.CaptureError([frameio.Attempt(kind,-1,'超时')
                                 for kind in ('PNG','PNG','RAW','Shell PNG')])


def status(left,available=True,active=None):
    return dict(ready=True, device_available=available,
                device_running=bool(left) if active is None else active,
                battle_settings=dict(run_times=left,battle_type_index=0))


def frame(kind):
    return (b'',kind,None)


class EmulatorWatchTests(TestCase):
    def setUp(self):
        self.log=Mock()
        self.eligible=Mock(return_value=True)
        self.cancelled=Mock(return_value=False)
        self.bound=object()
        self.enterContext(patch.object(device,'SERIAL','127.0.0.1:16384'))
        self.bind=self.enterContext(patch.object(mumu_wake,'bind',return_value=self.bound))
        self.resume=self.enterContext(patch.object(mumu_wake,'try_resume',return_value=True))
        self.suspended=self.enterContext(patch.object(mumu_wake,'is_suspended',return_value=False))
        self.observe=self.enterContext(patch.object(watch.widget_events,'observe'))
        self.clock=self.enterContext(patch.object(watch,'time'))
        self.clock.monotonic.return_value=10
        self.w=watch.EmulatorWatch(self.eligible,self.log)

    def read(self,fn):
        return watch.observe(fn,self.cancelled,self.log,'只读检查',wake=self.w)

    def test_unbound_or_replaced_device(self):
        self.bind.return_value=None
        self.w=watch.EmulatorWatch(self.eligible,self.log)
        self.assertFalse(self.w.probe())
        fn=Mock(side_effect=bridge.DeviceUnavailable('offline'))
        with self.assertRaises(bridge.DeviceUnavailable):self.read(fn)
        fn.assert_called_once()
        self.bind.return_value=self.bound
        self.w=watch.EmulatorWatch(self.eligible,self.log)
        device.SERIAL='127.0.0.1:16416'
        self.assertFalse(self.w.probe())
        self.resume.assert_not_called()

    def test_conditions_remain_live(self):
        self.eligible.return_value=False
        self.assertFalse(self.w.probe())
        self.resume.assert_not_called()
        self.eligible.return_value=True
        def recovery(binding,*,eligible,log):
            self.assertIs(binding,self.bound)
            self.assertTrue(eligible())
            self.eligible.return_value=False
            return eligible()
        self.resume.side_effect=recovery
        self.assertFalse(self.w.probe())
        self.assertFalse(self.w.pending)

    def test_stale_rate_limit_and_rearm(self):
        stalls=SimpleNamespace(reported=False)
        self.assertFalse(self.w.stale(100,stalls))
        self.resume.assert_not_called()
        stalls.reported=True
        self.resume.side_effect=[False,True,True]
        self.assertFalse(self.w.stale(101,stalls))
        self.assertFalse(self.w.stale(110.9,stalls))
        self.resume.assert_called_once()
        self.assertTrue(self.w.stale(111,stalls))
        self.assertTrue(self.w.pending)
        for result in (None,True):
            self.suspended.return_value=result
            self.w.verified()
            self.assertTrue(self.w.pending)
            self.assertFalse(self.w.stale(140,stalls))
        self.assertEqual(self.resume.call_count,2)
        self.suspended.return_value=False
        self.w.verified()
        self.assertFalse(self.w.pending)
        self.assertTrue(self.w.stale(151,stalls))
        self.assertEqual(self.resume.call_count,3)

    def test_bridge_reports_unavailable_but_not_malformed(self):
        for fault in ({'ready':False}, {'ready':True,'device_available':False}):
            with patch.object(bridge,'_request',return_value=fault):
                with self.assertRaises(bridge.DeviceUnavailable):bridge.state()
        with patch.object(bridge,'_request',return_value=dict(ready=True,device_available=True)) as read:
            with self.assertRaisesRegex(RuntimeError,'运行状态未知'):self.read(bridge.state)
            read.assert_called_once()
        self.resume.assert_not_called()

    def test_transient_hiccup_or_bad_geometry_does_not_wake(self):
        for kind in (bridge.ReadInterrupted,bridge.DeviceUnavailable):
            self.assertEqual(self.read(Mock(side_effect=[kind('offline'),'ok'])),'ok')
        with self.assertRaises(frameio.CaptureError):self.read(Mock(side_effect=capture_error(True)))
        self.cancelled.return_value=True
        with self.assertRaises(frameio.CaptureError):self.read(Mock(side_effect=capture_error()))
        self.resume.assert_not_called()

    def test_persistent_outage_bounded_without_duplicate_wake(self):
        fn=Mock(side_effect=bridge.DeviceUnavailable('offline'))
        with self.assertRaises(bridge.DeviceUnavailable):self.read(fn)
        self.assertEqual(fn.call_count,6)
        self.resume.assert_called_once()
        self.assertTrue(self.w.pending)
        self.suspended.assert_not_called()
        self.assertNotIn(call(device='已恢复'),self.observe.call_args_list)

    def test_finalized_batch_reports_only_cleanup_not_missing_result(self):
        timer=watch.WatchTimers(0,self.log)
        timer.settled(10,True)
        with patch.object(diagnostics,'stall') as stalled, patch('disk_health.warnings',return_value=[]):
            for now in (56,500,1000):
                timer.progress(now,'loot',True)
                timer.warn(now,None)
        self.assertEqual(self.log.call_count,1)
        self.assertIn('收尾',self.log.call_args.args[0])
        self.assertNotIn('未见结算',self.log.call_args.args[0])
        stalled.assert_called_once()

    def run_batch(self,states,frames,*,times=None,control=None,on_resume=None,starts=1,popup=None):
        trace=[]
        writes=[]
        self.writes=writes
        device_under_test=device.Device(self.log,self.cancelled)
        states=iter(states)
        frames=iter(frames)
        def poll(cmd):
            if cmd=='get_popups' and popup is not None:
                trace.append('popup')
                return {'popups':[popup]}
            self.assertEqual(cmd,'get_status')
            trace.append('status')
            return next(states)
        def snap():
            trace.append('snap')
            value=next(frames)
            if isinstance(value,Exception):raise value
            return value
        def detect(image):
            kind='battle' if isinstance(image,np.ndarray) else image
            trace.append(kind)
            return dict(kind=kind,proof=kind in ('loot','victory','repeat'),evidence=kind)
        device_under_test.snap=snap
        if on_resume is not None:
            device_under_test.guard=Mock()
        device_under_test.run=Mock(side_effect=AssertionError('no input'))
        if times is not None:self.clock.monotonic.side_effect=times
        self.enterContext(patch.object(bridge,'_request',side_effect=poll))
        start=self.enterContext(patch.object(bridge,'start_batch',side_effect=lambda n,c,send:send()))
        self.started=start
        stop=self.enterContext(patch.object(bridge,'stop'))
        ai=self.enterContext(patch.object(ds_recovery,'request'))
        self.enterContext(patch.object(watch.rv,'detect_frame',side_effect=detect))
        self.stall=self.enterContext(patch.object(diagnostics,'stall'))
        out=watch.launch(device_under_test,2,self.log,lambda n,msg:writes.append(n),
                         self.cancelled,control=control,on_resume=on_resume)
        self.assertEqual(out.won,2)
        self.assertEqual(writes,[1,2])
        self.assertEqual(start.call_count,starts)
        self.assertEqual([c.args[:2] for c in start.call_args_list],[(2,device_under_test.expected)]*starts)
        stop.assert_not_called()
        ai.assert_not_called()
        device_under_test.run.assert_not_called()
        return trace

    def test_reissue_from_unchanged_battle_only_once(self):
        anchor=(np.zeros((63,110),bool),np.zeros((9,46,44,3),np.uint8))
        resume=Mock(return_value=dict(kind='battle',proof=False,_panel=anchor))
        waiting=status(2,active=False)
        alert=dict(status(2),popup_queue_size=1)
        with patch.object(resume_retry,'panel',return_value=anchor),patch.object(diagnostics,'incident') as saved:
            # 首次启动可能先读到一次空闲。停止后复拍一帧，两局只计两次。
            trace=self.run_batch([waiting,alert,waiting,waiting,status(2),status(1),status(1),status(0)],
                [frame(x) for x in ('battle','battle','battle','battle','battle','battle','loot','battle','loot')],
                times=[0,.2,2,5,7,7.3,8,10,12,14],on_resume=resume,starts=2,
                popup=dict(type='showinfo',title='脚本停止',message='未识别到战斗界面'))
        self.assertEqual(trace.count('popup'),1)
        saved.assert_called_once()
        resume.assert_called_once()
        self.assertEqual(sum('重发一次' in c.args[0] for c in self.log.call_args_list),1)

    def test_reissue_stops_after_one_failed_repeat(self):
        anchor=(np.zeros((63,110),bool),np.zeros((9,46,44,3),np.uint8))
        resume=Mock(return_value=dict(kind='battle',proof=False,_panel=anchor))
        idle=status(2,active=False)
        alert=dict(status(2),popup_queue_size=1)
        with patch.object(resume_retry,'panel',return_value=anchor),patch.object(diagnostics,'incident'),self.assertRaisesRegex(RuntimeError,'只核实到 0/2'):
            self.run_batch([alert,idle,idle,alert,idle,idle,idle],[frame('battle')]*8,
                times=[0,1,3,5,5.1,7,9,11,21],on_resume=resume,starts=2,
                popup=dict(type='showinfo',title='脚本停止'))
        self.assertEqual(self.started.call_count,2)
        resume.assert_called_once()

    def test_reissue_does_not_override_user_stop(self):
        anchor=(np.zeros((63,110),bool),np.zeros((9,46,44,3),np.uint8))
        resume=Mock(return_value=dict(kind='battle',proof=False,_panel=anchor))
        idle=status(2,active=False)
        with patch.object(resume_retry,'panel',return_value=anchor),self.assertRaisesRegex(RuntimeError,'只核实到 0/2'):
            self.run_batch([dict(status(2),popup_queue_size=1),idle,idle,idle],
                [frame('battle')]*4,times=[0,1,3,6,14],on_resume=resume,
                popup=dict(type='showinfo',title='脚本停止',message='用户手动暂停'))
        self.started.assert_called_once()
        resume.assert_called_once()

    def test_recheck_does_not_drop_one_frame_of_loot(self):
        anchor=(np.zeros((63,110),bool),np.zeros((9,46,44,3),np.uint8))
        resume=Mock(return_value=dict(kind='battle',proof=False,_panel=anchor))
        idle=status(2,active=False)
        end=status(1,active=False)
        with patch.object(resume_retry,'panel',return_value=anchor),self.assertRaisesRegex(RuntimeError,'只核实到 1/2'):
            self.run_batch([dict(status(2),popup_queue_size=1),idle,idle,end,end],
                [frame('battle')]*3+[frame('loot'),frame('unknown')],times=[0,1,3,6,7,16],on_resume=resume,
                popup=dict(type='showinfo',title='脚本停止'))
        self.assertEqual(self.writes,[1])
        self.started.assert_called_once()
        resume.assert_called_once()

    def test_reissue_requires_identical_script_and_count_on_final_read(self):
        cfg={f'servant_{i}_name':str(i) for i in range(3)}
        for actual,count in ((dict(cfg,master_equip='changed'),2),(cfg,1)):
            sending=Mock()
            with patch.object(bridge,'bbc_idle',return_value=actual),patch.object(bridge,'_request',
                    return_value=dict(battle_type_index=0,run_times=count)) as request,self.assertRaises(RuntimeError):
                bridge.start_batch(2,cfg,sending)
            sending.assert_not_called()
            self.assertNotIn(call('start_battle'),request.call_args_list)

    def test_screenshot_wake_discards_status_before_wake(self):
        trace=self.run_batch([status(n) for n in (2,1,1,1,0)],
            [frame('battle'),frame('loot'),capture_error(),frame('old'),frame('battle'),frame('loot')])
        self.assertEqual(trace,['status','snap','battle','status','snap','loot',
                                 'status','snap','snap','status','snap','battle',
                                 'status','snap','loot'])
        self.resume.assert_called_once()
        self.suspended.assert_called_once_with(self.bound)
        self.assertIn(call(device='已恢复'),self.observe.call_args_list)

    def test_status_wake_before_first_fresh_pair(self):
        lost=status(1,False)
        self.run_batch([status(2),status(1),lost,lost,lost,status(1),status(0)],
                       [frame(k) for k in ('battle','loot','battle','loot')])
        self.resume.assert_called_once()
        self.suspended.assert_called_once_with(self.bound)
        self.assertIn(call(device='已恢复'),self.observe.call_args_list)

    def _after_wake(self,following):
        trace=self.run_batch([status(n) for n in (2,1,1,1,0,0,0)],
            [frame('battle'),frame('loot'),frame('battle'),capture_error(),
             frame('loot'),frame(following),frame('unknown'),frame('unknown')],
            times=[0,1,2,3,4,5,18,29])
        self.resume.assert_called_once()
        self.assertIn('恢复首帧',''.join(c.args[0] for c in self.log.call_args_list))
        self.assertEqual(trace[11:15],['snap','status','loot','snap'])

    def test_only_loot_after_wake_credits_one(self):
        self._after_wake('unknown')

    def test_duplicate_loot_after_wake_credits_one(self):
        self._after_wake('loot')

    def test_first_loot_kept_while_waiting_for_instance(self):
        self.suspended.side_effect=[None,True,False]
        self._after_wake('unknown')
        self.assertEqual(self.suspended.call_count,3)

    def test_replaced_process_after_wake_does_not_commit(self):
        self.suspended.return_value=None
        with self.assertRaisesRegex(RuntimeError,'确认原 MuMu'):
            self._after_wake('loot')
        self.assertNotIn('恢复首帧',''.join(c.args[0] for c in self.log.call_args_list))
        self.resume.assert_called_once()

    def test_only_victory_after_wake_needs_exact_count_drop(self):
        self.run_batch([status(n) for n in (2,1,1,1,0,0,0)],
            [frame('battle'),frame('loot'),frame('battle'),capture_error(),
             frame('victory'),frame('unknown'),frame('unknown'),frame('unknown')],
            times=[0,1,2,3,4,5,18,29])
        self.resume.assert_called_once()
        tracker=watch.Evidence(2)
        tracker.accept({'kind':'battle','proof':False})
        self.assertFalse(watch._count_fell_once({'run_times':2},{'run_times':2},tracker))
        self.assertFalse(watch._count_fell_once({'run_times':2},{'run_times':0},tracker))
        self.assertFalse(tracker.accept({'kind':'victory','proof':True,'evidence':'title'}))
        self.assertEqual(tracker.won,0)

    def test_only_victory_when_status_read_recovers(self):
        self.run_batch([status(2),status(1),status(1),status(1,False),status(1,False),status(0)],
                       [frame('battle'),frame('loot'),frame('battle'),frame('victory')])
        self.resume.assert_called_once()

    def test_wake_never_counts_counter_alone_or_another_batch(self):
        dev=device.Device(self.log,self.cancelled)
        tracker=watch.Evidence(3)
        tracker.fighting=True
        before=status(2)['battle_settings']
        tracker.won=1
        for d,after in ((dict(kind='loot',proof=False),status(1)['battle_settings']),
                        (dict(kind='loot',proof=True),{}),
                        (dict(kind='loot',proof=True),status(3)['battle_settings']),
                        (dict(kind='loot',proof=True),status(0)['battle_settings']),
                        (dict(kind='loot',proof=True),dict(run_times=1,battle_type_index=1))):
            self.assertFalse(watch._resume_proof(dev,d,before,after,tracker,self.cancelled,self.log))
        dev.expected={'test':'A'}
        with patch.object(bridge,'_request',return_value={'config':{'test':'B'}}):
            with self.assertRaisesRegex(RuntimeError,'编成已变化'):
                watch._resume_proof(dev,dict(kind='loot',proof=True),before,
                                    status(1)['battle_settings'],tracker,self.cancelled,self.log)
        self.assertEqual(tracker.won,1)

    def test_stale_image_resumes_at_same_run(self):
        frozen=frame(np.zeros((720,1280,3),dtype=np.uint8))
        self.run_batch([status(n) for n in (2,1,1,1,1,0)],
                       [frame('battle'),frame('loot'),frozen,frozen,frame('battle'),frame('loot')],
                       times=[0,1,2,3,149,150,151])
        self.stall.assert_called_once()
        self.resume.assert_called_once()
        self.suspended.assert_called_once_with(self.bound)
        self.assertIn(call(device='已恢复'),self.observe.call_args_list)

    def test_user_request_after_current_round_prevents_wake(self):
        control=SimpleNamespace(mode='after',boundary=Mock(),take_result=Mock(return_value=None))
        self.run_batch([status(n) for n in (2,1,1,0)],
                       [capture_error(),frame('battle'),frame('loot'),frame('battle'),frame('loot')],
                       control=control)
        self.resume.assert_not_called()


class ResumeGuardTests(TestCase):
    def setUp(self):
        self.battle={'kind':'battle'}
        self.pic=np.zeros((720,1280,3),np.uint8)
        self.pic[15:32,878:952]=255
        self.pic[90:105,900:944]=255
        self.pic[552:598,45:91]=207
        self.enterContext(patch.object(watch.rv,'_templates',return_value={'attack':1,'menu':2}))
        self.match=self.enterContext(patch.object(watch.rv,'_match',return_value=True))
        self.alert=dict(status(2),popup_queue_size=1,retryNotice='stopped')
        self.empty=dict(status(2,active=False),popup_queue_size=0)
        self.reset_retry()
        self.assertIsNotNone(self.retry.anchor)

    def test_panel_ignores_background_but_detects_turn_wave_and_skill(self):
        a=self.retry.anchor
        moved=self.pic.copy()
        moved[170:532]=239
        self.assertTrue(resume_retry.same(a,resume_retry.panel(moved)))
        for y,x in ((15,883),(90,920),(561,54)):
            other=moved.copy()
            other[y:y+14,x:x+18]=0
            self.assertFalse(resume_retry.same(a,resume_retry.panel(other)))
        self.match.return_value=False
        for img in (moved,None,object(),moved[:600],moved.astype(float)):
            self.assertIsNone(resume_retry.panel(img))
        with patch.object(watch.rv,'_templates',side_effect=frameio.TemplateError('缺失')):
            self.assertIsNone(resume_retry.panel(moved))

    def step(self,s,age,**kw):
        return self.retry.observe(s,age,2,self.pic,kw.get('reading',self.battle),kw.get('allow',True))

    def test_waits_for_notice_then_two_idle_frames_and_cannot_repeat(self):
        stopped=dict(self.empty,popup_queue_size=1,popups=[dict(type='showinfo',title='脚本停止')])
        self.assertFalse(self.step(status(2),1))
        self.assertFalse(self.step(stopped,3))
        self.assertFalse(self.step(stopped,5))
        self.assertFalse(self.step(self.empty,6))
        self.assertFalse(self.step(self.empty,7))
        self.assertTrue(self.step(self.empty,8))
        self.assertFalse(self.step(self.empty,10))

    def test_expired_changed_ambiguous_paused_or_no_alert_never_resends(self):
        for first,at,second,opts in [
            (status(2),1,self.empty,{}),(dict(self.alert,retryNotice='other'),1,self.empty,{}),
            (self.alert,1,self.empty,{'allow':False}),
            (self.alert,1,self.empty,{'reading':{'kind':'loot'}}),
            (self.alert,1,self.empty,{'reading':{'kind':'defeat'}}),
            (self.alert,1,dict(self.empty,retryBlocked=True),{}),
            (self.alert,1,status(1,active=False),{}),
            (self.alert,1,dict(self.empty,battle_settings={'run_times':2,'battle_type_index':1}),{}),
            (self.alert,1,dict(self.empty,battle_settings=None),{}),
        ]:
            with self.subTest(first=first,second=second,options=opts):
                self.reset_retry()
                self.assertFalse(self.step(first,at))
                self.assertFalse(self.step(second,10,**opts))
                self.assertFalse(self.step(self.empty,12))
                self.assertFalse(self.step(self.empty,14))

    def reset_retry(self):
        self.retry=resume_retry.Retry()
        self.retry.anchor=resume_retry.panel(self.pic)

    def test_late_idle_and_spontaneous_restart_disarm(self):
        for s,age in ((status(2),5),(self.empty,35.1)):
            self.reset_retry()
            self.assertFalse(self.step(self.alert,1))
            self.assertFalse(self.step(self.empty,3))
            self.assertFalse(self.step(s,age))
            self.assertIsNone(self.retry.anchor)

    def test_late_stop_on_unstable_frame_needs_clean_recheck(self):
        self.assertFalse(self.step(status(2),1))
        self.assertFalse(self.step(self.alert,12,reading={'kind':'unknown'}))
        self.assertFalse(self.step(self.empty,13))
        self.assertTrue(self.step(self.empty,15.1))
        self.assertFalse(self.step(self.empty,17))

    def test_late_popup_does_not_extend_window_forever(self):
        for event in (dict(self.alert,retryNotice='vanished'),self.alert):
            start=9 if event['retryNotice']=='vanished' else 26
            self.reset_retry()
            self.assertFalse(self.step(event,start))
            self.assertFalse(self.step(self.empty,start+1))
            self.assertFalse(self.step(self.empty,start+4))

    def test_popup_categories_survive_bridge_without_raw_text(self):
        for text,label in (('自动连接成功','other'),('阵容已加载','other'),('脚本已停止','stopped'),
                           ('用户手动停止','blocked'),('脚本停止，已满仓','blocked'),('战斗初始化失败','stopped'),('','vanished')):
            items=[dict(type='showinfo',title=text)] if text else []
            with patch.object(bridge,'_request',side_effect=[dict(status(2),popup_queue_size=1),{'popups':items}]):
                active=bridge.state()
            self.assertEqual(active['retryNotice'],label)
            if text:self.assertNotIn(text,str(active))
            self.reset_retry()
            self.assertFalse(self.step(active,2))
            self.assertFalse(self.step(self.empty,4))
            self.assertEqual(self.step(self.empty,6),label in ('stopped','vanished'))

    def test_stop_notifications_are_not_questions_or_user_requests(self):
        self.assertTrue(resume_retry.blocked([{'type':'askyesno','title':'重新出击'}]))
        for message in ('手动停止','满仓','羁绊已满','使用苹果','队伍配置错误','快捷键'):
            self.assertTrue(resume_retry.blocked([dict(type='showinfo',title='脚本停止',message=message)]))
        self.assertFalse(resume_retry.blocked([dict(type='showinfo',title='脚本停止',message='初始化失败')]))
