"""Offline checks for battle counting and the per-batch BBC option."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, Mock

import bbc_assist
import bridge
import watch


def frame(name, proof=True):
    return dict(kind=name, proof=proof, evidence=name)


def rows(a, b, extra=None):
    return [[100, a] if a else None, None, [150, b] if b else None, extra, None]


class Accounting(TestCase):
    def replay(self, current, loot=200, repeat=201, prior=None, limit=3, confirmed=True):
        history = prior if prior is not None else {-1: rows(900, None), 0: rows(None, 800)}
        e = watch.Evidence(limit, history)
        seen = []

        def commit(won, why, scores=None):
            seen.append((won, scores))

        for at, kind in [(0, 'battle'), (1, 'victory'), (2, 'victory'), (loot, 'loot'),
                         (repeat, 'repeat'), (245, 'battle'), (345, 'victory'), (346, 'victory')]:
            if e.accept(frame(kind, confirmed or kind != 'loot'), at):
                e.account(current if at == 346 else None, commit)
        return seen

    def test_missing_battle_requires_next_victory_and_two_columns(self):
        current = rows(500, 350)
        self.assertEqual(self.replay(current), [(1, None), (2, None), (3, current)])

    def test_no_extra_credits_from_ordinary_pages(self):
        for kwargs in [dict(loot=4, repeat=6), dict(loot=155), dict(confirmed=False),
                       dict(limit=2), dict(prior={})]:
            self.assertEqual(len(self.replay(rows(500, 350), **kwargs)), 2)

    def test_no_match_on_missing_or_conflicting_scores(self):
        for current in [None, rows(500, None), rows(600, 500), rows(600, 350),
                        rows(500, 3500), rows(0, 350)]:
            self.assertEqual(len(self.replay(current)), 2)
        prior = {0: rows(800, 800, [100, 600])}
        self.assertEqual(len(self.replay(rows(500, 350, [100, 400]), prior=prior)), 2)

    def test_loss_and_support_errors_still_stop(self):
        for kind in ('defeat', 'disconnect', 'support_lost'):
            with self.assertRaises(RuntimeError):
                watch.Evidence(3).accept(frame(kind))


class ContinueBond(TestCase):
    def setUp(self):
        self.page = SimpleNamespace(SS={'fullFriendshipStop': 1, 'apple_type': 'unchanged'},
                                    device=SimpleNamespace(running=False, available=True), stopping=False)
        self.start = Mock(return_value={'success': True})
        self.handlers = {'start_battle': self.start}
        self.scope = dict(CommandDispatcher=SimpleNamespace(HANDLERS=self.handlers),
                          get_bb_page=lambda: self.page,
                          popup_event_queue=SimpleNamespace(empty=lambda: True))
        exec(bbc_assist.EXTENSION, self.scope)
        self.thread = patch('threading.Thread')
        self.thread.start()
        self.addCleanup(self.thread.stop)

    def test_scoped_success_and_no_double_start(self):
        self.assertTrue(self.handlers['bond_continue_start']()['success'])
        self.assertEqual(self.page.SS['fullFriendshipStop'], 0)
        self.assertFalse(self.handlers['start_battle']()['success'])
        self.page.device.running = True
        self.assertFalse(self.handlers['bond_continue_finish']()['success'])
        self.page.device.running = False
        self.assertTrue(self.handlers['bond_continue_finish']()['success'])
        self.assertEqual(self.page.SS, {'fullFriendshipStop': 1, 'apple_type': 'unchanged'})
        self.start.assert_called_once()

    def test_original_start_and_failure_restore(self):
        self.handlers['start_battle']()
        self.assertEqual(self.page.SS['fullFriendshipStop'], 1)
        self.start.return_value = {'success': False}
        self.assertFalse(self.handlers['bond_continue_start']()['success'])
        self.assertEqual(self.page.SS['fullFriendshipStop'], 1)
        self.start.side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            self.handlers['bond_continue_start']()
        self.assertEqual(self.page.SS['fullFriendshipStop'], 1)

    def test_watcher_restores_when_planner_exits(self):
        self.handlers['bond_continue_start']()
        page = self.page
        running = iter((True, True, False))

        def advance(delay):
            page.device.running = next(running)

        with patch('time.sleep', side_effect=advance):
            self.scope['_bd_watch'](self.scope['_bd_session'])
        self.assertEqual(page.SS['fullFriendshipStop'], 1)

    @patch('bridge._request')
    def test_normal_start_respects_bbc_stop_settings(self, request):
        for value in (0,1):
            cfg=dict(fullFriendshipStop=value,servant_0_name='A',servant_1_name='B',servant_2_name='C')
            request.reset_mock()
            request.return_value=dict(battle_type_index=0,run_times=3)
            with patch.object(bridge,'bbc_idle',return_value=cfg):
                bridge.start_batch(3,cfg)
            self.assertEqual([c.args[0] for c in request.call_args_list],['get_settings','start_battle'])
            self.assertEqual(cfg['fullFriendshipStop'],value)


class PassiveBBC(TestCase):
    def setUp(self):
        self.dev=Mock(expected={})
        self.dev.cancelled.return_value=False
        self.dev.snap.return_value=(None,None,None)
        self.enterContext(patch('time.sleep'))
        self.sent=self.enterContext(patch.object(bridge,'start_batch',side_effect=lambda n,c,send,**kw:send()))
        self.stop=self.enterContext(patch.object(bridge,'stop'))
        self.state=self.enterContext(patch.object(bridge,'state'))
        self.active=dict(device_running=True,battle_settings=dict(battle_type_index=0,run_times=2))

    def test_ocr_error_does_not_interrupt_active_bbc(self):
        self.state.return_value=self.active
        self.dev.snap.side_effect=RuntimeError('截图失败')
        with self.assertRaisesRegex(RuntimeError,'截图失败'):
            watch.launch(self.dev,2,Mock(),Mock(),lambda:False)
        self.stop.assert_not_called()
        self.assertTrue(self.dev.bbc_active)

    def test_transient_io_and_late_counter(self):
        import frameio
        down=frameio.CaptureError([frameio.Attempt("RAW",0,"返回为空")])
        one=dict(self.active,battle_settings=dict(battle_type_index=0,run_times=1))
        self.state.side_effect=[bridge.ReadInterrupted("timeout"),self.active,one,one,one,one,
                                dict(one,device_running=False)]
        self.dev.snap.side_effect=[down]+[(None,None,None)]*6
        commit=Mock()
        with patch.object(watch.rv,"detect_frame",side_effect=[frame(k) for k in
                ("battle","unknown","unknown","loot","battle","loot")]),patch.object(
                watch.time,"monotonic",side_effect=[0,1,4,18,19,32,42]):
            tracker=watch.launch(self.dev,2,Mock(),commit,lambda:False)
        self.assertEqual(tracker.won,2)
        self.assertEqual(commit.call_count,2)
        self.sent.assert_called_once()
        self.stop.assert_not_called()

    def test_missing_result_needs_battle_counter_and_followup(self):
        for saw_battle in (False,True):
            track=watch.Evidence(3)
            update=watch.Handoff()
            settings=dict(battle_type_index=0,run_times=3)
            if saw_battle:track.accept(frame("battle"))
            self.assertFalse(update.sample(track,settings,frame("unknown"),0))
            settings.update(run_times=2)
            self.assertFalse(update.sample(track,settings,frame("unknown"),5))
            self.assertFalse(update.sample(track,settings,frame("unknown"),35))
            self.assertEqual(update.sample(track,settings,frame("friend"),36),saw_battle)
            self.assertFalse(update.sample(track,settings,frame("friend"),37))
            self.assertEqual(track.won,int(saw_battle))

    def test_user_pause_is_honored(self):
        self.state.return_value=dict(device_running=False)
        with self.assertRaisesRegex(RuntimeError,'已请求暂停'):
            watch.launch(self.dev,2,Mock(),Mock(),Mock(side_effect=[False,False,True,True]))
        self.stop.assert_called_once()
        self.assertFalse(self.dev.bbc_active)

    def test_no_close_or_setting_changes_while_busy(self):
        self.state.side_effect=[self.active,dict(self.active,device_running=False)]
        with patch.object(bridge,'slots_ready'),patch.object(bridge,'_request') as req,patch.object(bridge,'bbc_idle',side_effect=[{},dict(servant_2_name='A')]):
            with self.assertRaisesRegex(RuntimeError,'通道断开'):
                with bridge.temporary_team(self.dev,{},dict(servant_2_name='A')):
                    self.dev.bbc_active=True
                    raise RuntimeError('通道断开')
            self.assertNotIn('bond_slots_release',[x.args[0] for x in req.call_args_list])
        self.stop.assert_not_called()

    def test_retry_before_assist_selection_only(self):
        import navigation
        self.dev.guard.return_value={}
        self.dev.snap.return_value=self.dev.peek.return_value=(None,None,'confirm')
        self.state.return_value=dict(device_running=False)
        with patch.object(bridge,'assist_ready'),patch.object(navigation,'assist_page',return_value=True),patch.object(navigation,'_check_capacity'),patch.object(navigation.rv,'detect_frame',return_value=frame('unknown')),patch.object(bridge,'_request') as send:
            miss=dict(state='failed',detail='screen / RuntimeError')
            send.side_effect=[{},miss,{},dict(state='done')]
            self.assertEqual(navigation._select_support(self.dev,{},{})[2],'confirm')
            for failure,attempts in [(miss,4),(dict(state='failed',detail='support / RuntimeError'),1)]:
                send.reset_mock()
                send.side_effect=[{},failure]*attempts
                with self.assertRaisesRegex(RuntimeError,'未完成'):
                    navigation._select_support(self.dev,{},{})
                self.assertEqual(send.call_count,attempts*2)
        self.stop.assert_not_called()

    def test_support_only_waits_for_bbc(self):
        import navigation
        self.dev.guard.return_value={}
        self.dev.snap.return_value=(None,None,'confirm')
        self.dev.peek.return_value=(None,None,'confirm')
        self.state.return_value=dict(device_running=False)
        with patch.object(bridge,'assist_ready'), patch.object(navigation,'assist_page',return_value=True), \
             patch.object(navigation,'_check_capacity'),patch.object(navigation.rv,'detect_frame',return_value=frame('unknown')), \
             patch.object(bridge,'_request',side_effect=[{},dict(state='working'),dict(state='done')]) as send:
            self.assertEqual(navigation._select_support(self.dev,{},{})[2],'confirm')
            self.assertEqual([x.args[0] for x in send.call_args_list],['bond_assist_select','bond_assist_status','bond_assist_status'])
        self.assertNotIn('_bd_thread.Timer(',bbc_assist.EXTENSION)
        self.assertFalse(self.dev.bbc_active)
