"""模拟 BBC、战斗画面和本地记录，不需要登录或出击。"""
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

import bridge
import engine
import rotation_host
import run_entry
import sortie
import watch
from widget_control import PauseControl, RoundPause
from widget_status import RunDisplay


class ReturnToMap(TestCase):
    def test_manual_stop_after_repeat_does_not_swallow_ap_or_entry_uncertainty(self):
        nav = run_entry.navigation
        for title, pending, safe in [('战利品下一步',False,True),('关闭连续出击提示',False,True),
                                     ('关闭连续出击提示',True,False),('上次执行的关卡',False,False)]:
            with self.subTest(title=title, pending=pending):
                dev = Mock(bbc_active=False)
                dev.cancelled.side_effect = lambda:bool(dev.run.call_count)
                dev.snap.return_value = (None,object(),None)
                meter = Mock(pending=pending)
                point = (100,210)
                with patch.object(nav,'targets'), patch.object(nav,'_check_capacity'), \
                     patch.object(nav.apguard.supply,'meter',return_value=meter), \
                     patch.object(nav.apguard,'panel',return_value=None), \
                     patch.object(nav,'assist_page',return_value=False), \
                     patch.object(nav,'_action',return_value=(title,point)), \
                     patch.object(nav,'checked_card',return_value=(None,point)), \
                     patch.object(nav,'duel_entry_target',return_value=''), \
                     patch.object(nav.time,'sleep'), self.assertRaises(RuntimeError) as err:
                    nav.back_to_team(dev, {}, {}, {}, verified_list=title=='上次执行的关卡')
                self.assertEqual(isinstance(err.exception,nav.ReturnPaused),safe)
                dev.run.assert_called_once_with('shell','input','tap',*point)


class WidgetCommands(TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.clock = 0.
        self.jobs = j = rotation_host.Jobs()
        self.enterContext(patch.object(rotation_host, 'diagnostics'))
        self.display = j.display = RunDisplay(folder, lambda: self.clock, Mock(), j.widget_action)
        j.mode, j.active, j.job, j.busy = 'auto', 'e' * 24, 'task', True
        j.control = PauseControl()
        self.display.configure(True, False)
        self.display.begin(j.job, j.active, 300, {}, 7, 29, None, title='示例', control=j.control)
        self.command = self.display.factory.call_args.kwargs['on_action']
        self.state = self.display.snapshot()

    def test_pause_modes_and_stale_menu(self):
        self.assertEqual(self.state['last'], 29)
        self.command('after', self.state)
        self.assertEqual(self.display.snapshot()['pausing'], 'after')
        self.assertFalse(self.jobs.stop.is_set())
        self.command('cancel', self.state)
        self.jobs.control.boundary()
        self.command('now', dict(self.state, job='old'))
        self.assertFalse(self.jobs.stop.is_set())
        self.command('after', self.state)
        self.command('now', self.state)
        self.command('cancel', self.state)
        self.assertTrue(self.jobs.stop.is_set())
        self.assertEqual(self.display.snapshot()['pausing'], 'now')

    def test_pinning_is_persistent_and_never_stops(self):
        for command, expected in [('pin', True), ('unpin', False)]:
            self.command(command, self.state)
            other = RunDisplay(self.display.path.parent, factory=Mock())
            other.restore()
            self.assertEqual(other.state()['topmost'], expected)
            self.assertEqual(self.display.state()['topmost'], expected)
        self.assertFalse(self.jobs.stop.is_set())

    def test_resume_goes_to_one_correct_page_once_and_expires(self):
        self.jobs.busy = False
        self.display.finish(True, False, '暂停', can_resume=True)
        self.assertFalse(self.display.wait('task', 0, timeout=0, resume_only=True))
        self.command('resume', self.state)
        self.assertTrue(self.display.wait('task', 0, timeout=0, resume_only=True))
        request = self.display.state()['resumeRequest']
        self.assertTrue(request)
        claim = dict(op='widget-claim', job='task', key=self.jobs.active, request=request)
        with patch('widget_control.focus_resume_page') as focus:
            self.assertFalse(self.jobs.api(dict(claim, key='stale'))['accepted'])
            self.assertTrue(self.jobs.api(claim)['accepted'])
            self.assertFalse(self.jobs.api(claim)['accepted'])
            self.command('resume', self.state)
            claim['request'] = self.display.state()['resumeRequest']
            self.clock += 26
            self.assertFalse(self.jobs.api(claim)['accepted'])
            focus.assert_called_once_with(request)
        self.assertFalse(self.jobs.busy)


class RoundBoundary(TestCase):
    def setUp(self):
        self.ctrl = PauseControl()
        self.enterContext(patch.object(run_entry.device, 'SERIAL', '127.0.0.1:16384'))
        self.devices = self.enterContext(patch.object(run_entry.deskcfg, 'devices'))
        self.dev = Mock(expected={}, ds_batch=False)
        self.dev.cancelled.return_value = False
        self.dev.snap.return_value = (None, None, None)
        self.enterContext(patch('time.sleep'))
        self.calls = []
        def start(n, cfg, send):
            send()
            self.calls.append('start')
        self.enterContext(patch.object(bridge, 'start_batch', side_effect=start))
        self.enterContext(patch.object(bridge, 'stop', side_effect=lambda: self.calls.append('stop')))
        self.enterContext(patch.object(bridge, 'state', side_effect=lambda: dict(
            device_running='stop' not in self.calls, battle_settings=dict(battle_type_index=0, run_times=5))))

    def replay(self, frames, cancelled=lambda: False):
        def next_frame(_):
            self.assertTrue(frames)
            name, request = frames.pop(0)
            self.calls.append(name)
            if request:
                self.ctrl.request(request)
            return dict(kind=name, proof=name != 'unknown', evidence=name)
        with patch.object(watch.rv, 'detect_frame', side_effect=next_frame):
            watch.launch(self.dev, 5, Mock(), lambda n, *_: self.calls.append(n),
                         cancelled, control=self.ctrl)

    def test_deferred_stops_after_one_confirmed_commit_not_first_frame(self):
        with self.assertRaises(RoundPause):
            self.replay([('battle','after'), ('battle',None), ('victory',None),
                         ('victory',None), ('battle',None)])
        self.assertEqual(self.calls, ['start','battle','battle','victory','victory',1,'stop'])
        self.assertFalse(self.dev.bbc_active)
        self.assertFalse(self.ctrl.request('cancel'))

    def test_late_request_on_loot_and_cancel_in_battle(self):
        with self.assertRaises(RoundPause):
            self.replay([('battle','after'), ('battle','cancel'), ('loot',None),
                         ('battle',None), ('loot',None), ('repeat','after')])
        self.assertEqual(self.calls, ['start','battle','battle','loot',1,'battle','loot',2,'repeat','stop'])

    def test_pending_before_send_never_starts_or_stops_bbc(self):
        self.ctrl.request('after')
        with self.assertRaises(RoundPause):
            self.replay([])
        self.assertFalse(self.calls)

    def resume_fixture(self):
        # 保留真实调度、战斗交接、记账、断点写入。所有外部读写替换为模拟接口及临时目录。
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(engine, 'STORE', Path(folder)))
        self.enterContext(patch.object(engine.device, 'Device', return_value=self.dev))
        self.enterContext(patch.object(engine, '_connect'))
        self.enterContext(patch.object(engine, 'refresh_apple'))
        self.enterContext(patch.object(engine, 'validate'))
        self.enterContext(patch.object(engine, 'after_batch', return_value={}))
        self.enterContext(patch.object(bridge, 'select_device'))
        self.enterContext(patch.object(bridge, 'assist_ready'))
        self.enterContext(patch.object(bridge, 'set_count', return_value='ok'))
        self.enterContext(patch.object(bridge, 'temporary_team'))
        self.enterContext(patch.object(run_entry.ds, 'enabled', return_value=False))
        self.enterContext(patch.object(run_entry.navigation.apguard, 'panel', return_value=''))
        self.enterContext(patch.object(run_entry.navigation, 'assist_page', return_value=False))
        self.enterContext(patch.object(engine.diagnostics, 'phase'))
        self.enterContext(patch.object(engine.runner, 'sync_names', return_value={}))
        slots = [dict(id=sid) for sid in ('1', '2', '', '3', '4', '5')]
        self.enterContext(patch.object(engine.runner, 'targets', return_value=(slots, None, 3)))
        self.prepare = self.enterContext(patch.object(engine.runner, 'prepare', return_value=dict(
            same=True, slots=slots, support=3, target_ids=['1', '2', '', '3', '4', '5'])))
        self.verify = self.enterContext(patch.object(engine, 'verify_launch'))
        self.bundle = dict(quest={'name':'样例'}, runs=2, feeds=[], _pause_control=self.ctrl,
                           steps=[dict(start=n, end=n, slots=slots) for n in (1, 2)])
        self.ctrl.battle_paused = True
        engine.save(self.bundle, 1, 2, 'uncertain', '暂停原战斗', True)
        self.saved = engine.resume_info(self.bundle)
        self.ctrl = self.bundle['_pause_control'] = PauseControl()
        self.frames = self.enterContext(patch.object(watch.rv, 'detect_frame'))
        self.frames.return_value = dict(kind='battle', proof=False)
        self.resume = lambda: engine.run('auto', self.bundle, 1, 2, '127.0.0.1:16384', Mock(),
                                         lambda: self.ctrl.mode == 'now', self.calls.append, ack=True)

    def test_early_deferred_resume_waits_for_original_result_not_second_launch(self):
        self.resume_fixture()
        self.ctrl.request('after')
        self.frames.side_effect = [dict(kind='battle', proof=False)] * 3 + [
            dict(kind='loot', proof=True, evidence='战利品')]
        self.assertIn('预约暂停', self.resume())
        self.assertEqual(self.calls, ['start', 2, 'stop'])
        bridge.set_count.assert_called_once_with(1)
        self.prepare.assert_not_called()
        self.verify.assert_not_called()
        saved = engine.resume_info(self.bundle)
        self.assertEqual((saved['next'], saved['pending'], saved['state']), (2, False, 'paused'))
        self.assertNotIn('battlePaused', saved)

    def test_immediate_before_resume_handoff_preserves_original_checkpoint(self):
        self.resume_fixture()
        def stop_before_send(n, cfg, send):
            self.ctrl.request('now')
            send()
            self.fail('不得交给 BBC')
        with patch.object(bridge, 'start_batch', side_effect=stop_before_send) as start:
            with self.assertRaisesRegex(RuntimeError, '原断点已保留'):
                self.resume()
            start.assert_called_once()
        self.assertEqual(engine.resume_info(self.bundle), self.saved)
        self.assertFalse(self.calls)
        # 刚点继续又立即暂停，连入口截图都没读到。
        with patch.object(engine, '_connect', side_effect=RuntimeError('已请求暂停')), \
             self.assertRaisesRegex(RuntimeError, '原断点已保留'):
            self.resume()
        self.assertEqual(engine.resume_info(self.bundle), self.saved)
        self.assertFalse(self.calls)

    def test_old_battle_record_on_confirm_still_checks_new_launch(self):
        self.resume_fixture()
        self.dev.snap.return_value = (None, None, 'confirm')
        self.frames.return_value = dict(kind='unknown', proof=False)
        self.verify.side_effect = lambda *_: self.ctrl.request('after')
        self.assertIn('预约暂停', self.resume())
        self.prepare.assert_called_once()
        self.verify.assert_called_once()
        self.assertFalse(self.calls)

    def test_immediate_stop_in_battle_has_no_credit(self):
        with self.assertRaisesRegex(RuntimeError,'暂停'):
            self.replay([('battle','now')], lambda: self.ctrl.mode == 'now')
        self.assertTrue(self.ctrl.battle_paused)
        self.assertEqual(self.calls, ['start','battle','stop'])

    def test_immediate_after_committed_loot_uses_safe_checkpoint(self):
        with self.assertRaises(RoundPause) as pause:
            self.replay([('battle', None), ('loot', 'now')], lambda: self.ctrl.mode == 'now')
        self.assertTrue(pause.exception.immediate)
        self.assertFalse(self.ctrl.battle_paused)
        self.assertEqual(self.calls, ['start','battle','loot',1,'stop'])

    def test_immediate_between_committed_result_and_next_capture(self):
        def between_frames(_):
            if self.calls[-1] == 1:
                self.ctrl.request('now')
        with patch('time.sleep', side_effect=between_frames), self.assertRaises(RoundPause):
            self.replay([('battle', None), ('victory', None), ('victory', None)],
                        lambda: self.ctrl.mode == 'now')
        self.assertEqual(self.calls, ['start','battle','victory','victory',1,'stop'])

    def test_one_victory_frame_or_already_in_next_battle_is_not_a_safe_pause(self):
        for frames, credit, in_battle in (
            ([('battle',None), ('victory','now')], [], False),
            ([('battle',None), ('loot',None), ('battle','now')], [1], True),
        ):
            self.calls.clear()
            self.ctrl = PauseControl()
            with self.assertRaisesRegex(RuntimeError, '暂停'):
                self.replay(frames, lambda: self.ctrl.mode == 'now')
            self.assertEqual([x for x in self.calls if isinstance(x, int)], credit)
            self.assertEqual(self.ctrl.battle_paused, in_battle)

    def test_immediate_stop_failure_is_not_retried(self):
        with patch.object(watch, 'stop_owned', side_effect=RuntimeError('BBC 未停止')) as stop:
            with self.assertRaisesRegex(RuntimeError, 'BBC 未停止'):
                self.replay([('battle',None), ('loot','now')], lambda: self.ctrl.mode == 'now')
        stop.assert_called_once()
        self.assertTrue(self.dev.bbc_active)

    def test_stop_during_ap_confirmation_never_grants_auto_close(self):
        for panel in ('amount', 'confirm', 'header', ''):
            self.calls.clear()
            self.ctrl = PauseControl()
            with patch.object(run_entry.navigation.apguard, 'panel', return_value=panel):
                with self.assertRaisesRegex(RuntimeError, '补给是否已提交待核实'):
                    self.replay([('battle',None), ('loot',None), ('ap','after')])
            self.assertFalse(self.ctrl.ap_list_paused)
            self.assertEqual(self.calls, ['start','battle','loot',1,'ap','stop'])
            self.dev.run.assert_not_called()

    def paused_run(self, **info):
        saved=dict(state='paused', next=8, pending=False, apListPaused=True,
                   pauseDevice=run_entry.pause_device('localhost:16384'))
        saved.update(info)
        run=Mock(first=8, number=8, ack=False, info=saved, dev=self.dev, returned=False,
                 in_battle=False, bundle={}, meter=None, initial_assist=False)
        run.cancelled.return_value=False
        return run

    def test_deferred_on_ap_list_resume_closes_once_and_returns_via_repeat(self):
        self.enterContext(patch.object(run_entry.ds,'enabled',return_value=False))
        nav=run_entry.navigation
        with patch.object(nav.apguard, 'panel', return_value='list'), self.assertRaises(RoundPause) as pause:
            self.replay([('battle',None), ('loot',None), ('ap','after')])
        self.assertFalse(pause.exception.immediate)
        self.assertTrue(self.ctrl.ap_list_paused)
        self.assertEqual(self.calls, ['start','battle','loot',1,'ap','stop'])
        self.dev.run.assert_not_called()
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(engine,'STORE',Path(folder)))
        self.enterContext(patch.object(bridge,'select_device'))
        self.enterContext(patch.object(engine.device,'Device',return_value=self.dev))
        self.enterContext(patch.object(engine.diagnostics,'phase'))
        bundle=dict(quest={'name':'样例'}, runs=50, feeds=[], _pause_control=self.ctrl,
                    steps=[dict(start=1,end=50)])
        def at_result(run, due):
            run.number+=1
            raise pause.exception
        with patch.object(engine,'_dispatch',side_effect=at_result):
            engine.run('auto',bundle,7,29,'127.0.0.1:16384',Mock(),lambda:False,Mock())
        saved=engine.resume_info(bundle)
        self.assertEqual((saved['next'], saved['state'], saved['pending'], saved['apListPaused']),
                         (8, 'paused', False, True))
        self.assertEqual(saved['pauseDevice'], run_entry.pause_device('localhost:16384'))
        self.assertNotIn('16384', saved['pauseDevice'])
        run=self.paused_run(**saved)
        self.dev.snap.side_effect=[(None, name, None) for name in ('list','list','list','repeat','repeat')]
        with patch.object(nav.apguard,'panel',side_effect=lambda a:'list' if a=='list' else ''), \
             patch.object(nav.apguard,'replenish') as refill, \
             patch.object(nav,'assist_page',return_value=False), \
             patch.object(nav,'last_quest',return_value=None), \
             patch.object(nav,'back_to_team') as back, \
             patch.object(run_entry.run_recovery,'if_full',return_value=run_entry.SKIP), \
             patch.object(watch.rv,'detect_frame',return_value=dict(kind='repeat',proof=True)):
            entry=run_entry.inspect_entry(run,False,'')
            run_entry.to_team(run,entry,'')
            self.assertEqual(entry, 'repeat')
            self.dev.run.assert_called_once_with('shell','input','tap',640,616)
            refill.assert_not_called()
            back.assert_called_once()
            run.progress.assert_not_called()

    def test_foreign_ap_list_pending_confirmation_and_busy_bbc_never_clicked(self):
        self.enterContext(patch.object(run_entry.ds,'enabled',return_value=False))
        for info, observations, active in (
            (dict(apListPaused=False), ['list'], False),
            (dict(pauseDevice=None), ['list'], False),
            (dict(next=7), ['list'], False),
            (dict(pending=True), ['list'], False),
            ({}, ['confirm'], False),
            ({}, ['list','amount'], False),
            ({}, ['list','list'], True),
        ):
            with patch.object(bridge,'state',return_value=dict(device_running=active)), \
                 patch.object(run_entry.navigation.apguard,'panel',side_effect=observations), \
                 self.assertRaisesRegex(RuntimeError, '行动力'):
                run_entry.inspect_entry(self.paused_run(**info),False,'')
        self.dev.run.assert_not_called()

    def test_ap_list_stays_open_no_second_tap(self):
        self.calls.append('stop')
        with patch.object(run_entry.ds,'enabled',return_value=False), \
             patch.object(run_entry.navigation.apguard,'panel',return_value='list'), \
             self.assertRaisesRegex(RuntimeError, '不重复点击'):
            run_entry.inspect_entry(self.paused_run(),False,'')
        self.dev.run.assert_called_once_with('shell','input','tap',640,616)

    def test_stop_failure_keeps_credit_and_does_not_claim_a_safe_pause(self):
        with patch.object(watch,'stop_owned',side_effect=RuntimeError('BBC 未停止')):
            with self.assertRaisesRegex(RuntimeError, 'BBC 未停止'):
                self.replay([('battle','after'), ('loot',None)])
        self.assertEqual(self.calls, ['start','battle','loot',1])
        self.assertTrue(self.dev.bbc_active)
        self.assertFalse(self.ctrl.stopped)

    def test_resume_does_not_reenter_a_live_battle_or_reselect_party(self):
        run = Mock(first=7, number=7, ack=True, info=dict(state='uncertain', battlePaused=True,
                   next=7, pending=True, pauseDevice=run_entry.pause_device('localhost:16384')),
                   dev=self.dev, returned=False, in_battle=False,
                   live_battle=False, bundle={}, initial_assist=False)
        with patch.object(run_entry.ds,'enabled',return_value=False), \
             patch.object(run_entry.navigation.apguard,'panel',return_value=None), \
             patch.object(run_entry.navigation,'assist_page',return_value=False), \
             patch.object(run_entry.navigation,'back_to_team') as back, \
             patch.object(run_entry.run_recovery,'if_full',return_value=run_entry.SKIP), \
             patch.object(watch.rv,'detect_frame',return_value=dict(kind='battle')), \
             patch.object(sortie.relaunch,'enter_battle') as enter, \
             patch.object(bridge,'set_count',return_value='ok'):
            run.cancelled.return_value=False
            run.step={}
            page=run_entry.inspect_entry(run,False,'')
            self.assertTrue(run.live_battle and run.in_battle)
            run_entry.to_team(run,page,'')
            sortie._preflight(run,sortie.Batch({},1,[],Mock()),1)
            run.services.verify_launch.assert_not_called()
            enter.assert_not_called()
            back.assert_not_called()
            self.devices.assert_not_called()

    def test_alias_requires_two_live_endpoints_with_the_same_identity(self):
        self.enterContext(patch.object(run_entry.ds, 'enabled', return_value=False))
        self.enterContext(patch.object(run_entry.navigation.apguard, 'panel', return_value='list'))
        close = self.enterContext(patch.object(run_entry, '_close_paused_ap_list', return_value='done'))
        self.enterContext(patch.object(run_entry.navigation, 'assist_page', return_value=False))
        self.enterContext(patch.object(run_entry.navigation, 'last_quest', return_value=None))
        run_entry.device.SERIAL='emulator-5554'
        current='11111111-1111-1111-1111-111111111111'
        other='22222222-2222-2222-2222-222222222222'
        for old in (other, '', None, current):
            def read(argv):
                if argv[1]=='devices':
                    return 'emulator-5554 device\n'+('127.0.0.1:16384 device\n' if old is not None else '')
                return current if argv[2]=='emulator-5554' else old
            self.devices.return_value=bridge.em.Devices('adb',read,lambda:[],lambda _: {})
            if old==current:
                self.assertEqual(run_entry.inspect_entry(self.paused_run(),False,''),'done')
                close.assert_called_once()
            else:
                with self.assertRaises(run_entry.PauseDeviceMismatch):
                    run_entry.inspect_entry(self.paused_run(),False,'')
                close.assert_not_called()
        self.dev.run.assert_not_called()

    def test_live_battle_mismatch_preserves_original_checkpoint(self):
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(engine,'STORE',Path(folder)))
        self.enterContext(patch.object(bridge,'select_device'))
        self.enterContext(patch.object(engine.device,'Device',return_value=self.dev))
        self.enterContext(patch.object(run_entry.ds,'enabled',return_value=False))
        self.enterContext(patch.object(watch.rv,'detect_frame',return_value=dict(kind='battle')))
        self.devices.side_effect=RuntimeError('旧端点已离线')
        bundle=dict(quest={'name':'样例'},runs=20,feeds=[],steps=[dict(start=1,end=20)],
                    _pause_control=self.ctrl)
        self.ctrl.battle_paused=True
        engine.save(bundle,7,15,'uncertain','手动暂停',True)
        saved=engine.resume_info(bundle)
        self.assertEqual(saved['pauseDevice'],run_entry.pause_device('localhost:16384'))
        self.assertTrue(saved['battlePaused'])
        bundle['_pause_control']=PauseControl()
        with patch.object(engine,'_dispatch',side_effect=lambda run,due: run_entry.inspect_entry(run,False,due)), \
             self.assertRaises(run_entry.PauseDeviceMismatch):
            engine.run('auto',bundle,7,15,'127.0.0.1:16416',Mock(),lambda:False,Mock(),ack=True)
        self.assertEqual(saved,engine.resume_info(bundle))
        self.dev.run.assert_not_called()
        self.assertFalse(self.calls)

    def test_legacy_marker_requires_manual_battle_exit_but_not_team_or_support(self):
        self.enterContext(patch.object(run_entry.ds,'enabled',return_value=False))
        self.enterContext(patch.object(run_entry.navigation.apguard, 'panel', return_value=''))
        self.enterContext(patch.object(run_entry.navigation, 'last_quest', return_value=None))
        self.enterContext(patch.object(run_entry.run_recovery,'if_full',return_value=run_entry.SKIP))
        select=self.enterContext(patch.object(run_entry.navigation, 'select_support'))
        assist=self.enterContext(patch.object(run_entry.navigation,'assist_page'))
        screen=self.enterContext(patch.object(watch.rv,'detect_frame'))
        run=self.paused_run(state='uncertain',pending=True,battlePaused=True,apListPaused=False)
        run.ack=True
        del run.info['pauseDevice']
        screen.return_value=dict(kind='battle')
        with self.assertRaises(run_entry.PauseDeviceMismatch):
            run_entry.inspect_entry(run,False,'')
        self.assertFalse(run.in_battle)
        self.dev.run.assert_not_called()
        screen.return_value=dict(kind='unknown')
        for support in (False,True):
            assist.return_value=support
            self.dev.snap.return_value=(None,None,None if support else 'confirm')
            entry=run_entry.inspect_entry(run,False,'')
            run_entry.to_team(run,entry,'')
            self.assertFalse(run.in_battle)
        select.assert_called_once()
        self.devices.assert_not_called()

    def test_round_checkpoint_preserves_selected_end_and_extra_number(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(engine,'STORE',Path(folder)))
        self.enterContext(patch.object(bridge,'select_device'))
        self.enterContext(patch.object(engine.device,'Device',return_value=self.dev))
        self.enterContext(patch.object(engine.diagnostics,'phase'))
        for extra in (False, True):
            control=PauseControl()
            bundle=dict(quest={'name':'样例'}, runs=50, feeds=[], _pause_control=control,
                        steps=[dict(start=1,end=50)], _session=str(extra))
            def at_result(run, due):
                if extra:
                    run.extra_count+=1
                else:
                    run.number+=1
                raise RoundPause()
            with patch.object(engine,'_dispatch',side_effect=at_result):
                engine.run('auto', bundle,7,29,'127.0.0.1:16384',Mock(),lambda:False,Mock())
            saved=engine.resume_info(bundle)
            self.assertEqual((saved['next'],saved['last'],saved['pending'],saved['state']),
                             (7 if extra else 8,29,False,'paused'))
            self.assertTrue(control.stopped)
