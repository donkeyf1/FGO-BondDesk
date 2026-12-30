"""隔离回放调度器。使用内存 BBC、模拟画面和临时存档，不访问正在运行的客户端。"""
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import bridge
import ds_recovery as ds
import embers
import engine
import lantern
import navigation
import overflow
import relaunch
import runner
import sortie
import stagegoals
import stalled_game
import watch
from runstate import Run, Services

if __package__:
    from . import test_batchcfg as fixture
else:
    import test_batchcfg as fixture


class Dispatch(TestCase):
    def setUp(self):
        self.lab = fixture.Switch()
        self.addCleanup(self.lab.doCleanups)
        self.lab.setUp()
        self.plan, _ = self.lab.prep()
        self.lab.mock(ds, 'enabled', return_value=True)
        self.lab.mock(relaunch, 'missing', return_value=False)
        self.lab.mock(relaunch, 'known', return_value=None)
        self.prompt = self.lab.mock(relaunch, 'battle_prompt', return_value=False)
        self.resume = self.lab.mock(relaunch, 'resume', return_value=False)
        self.enter = self.lab.mock(relaunch, 'enter_battle')
        self.recover = self.lab.mock(ds, 'recover')

    def tearDown(self):
        self.assertEqual(self.lab.live, fixture.strategy())
        self.assertEqual(self.lab.leases, [])

    def test_immediate_pause_on_map_after_loot_is_not_a_failure_and_resumes_once(self):
        from widget_control import PauseControl
        control = self.plan['_pause_control'] = PauseControl()
        def cancel(dev, *args, **kwargs):
            control.request('now')
            raise navigation.ReturnPaused('已请求暂停。')
        with patch.object(navigation, 'back_to_team', side_effect=cancel):
            text = engine.run('auto', self.plan, 1, 3, '127.0.0.1:16384', Mock(),
                              lambda:control.mode == 'now', self.lab.counters.append)
        self.assertIn('已立即暂停，下一局为第 2 局', text)
        saved = engine.resume_info(self.plan)
        self.assertEqual((saved['state'], saved['pending'], saved['next']), ('paused', False, 2))
        self.assertTrue(control.stopped)
        self.assertEqual(self.lab.counters, [2])
        self.assertEqual(self.lab.leases, [])
        self.plan['_pause_control'] = PauseControl()
        with patch.object(navigation,'last_quest',return_value=(600,100)):
            self.lab.execute(self.plan, first=2)
        self.assertEqual(self.lab.counters, [2,3,4])

    def test_unconfirmed_pause_never_suppresses_an_error(self):
        from widget_control import PauseControl
        self.plan['_pause_control'] = PauseControl()
        with patch.object(navigation, 'back_to_team', side_effect=navigation.ReturnPaused('已请求暂停。')):
            with self.assertRaisesRegex(RuntimeError, '已请求暂停'):
                self.lab.execute(self.plan)
        self.assertFalse(self.plan['_pause_control'].stopped)
        self.assertEqual(self.lab.counters, [2])

    def test_mixed_interruptions_never_skip_a_run_or_leave_temporary_slots(self):
        attempts = []
        def launch(*args, **kwargs):
            attempts.append(self.lab.live['servant_1_name'])
            if len(attempts) == 2:
                raise ds.Lost(0)
            if len(attempts) == 3:
                raise relaunch.Exited(0)
            return self.lab.launch(*args, **kwargs)

        def check_restored(*args, **kwargs):
            self.assertEqual([k for k, _, _ in self.lab.leases], ['script'])
            self.assertEqual(self.lab.counters, [2])
            self.assertFalse(bridge.state()['device_running'])
            return False

        self.recover.side_effect = self.resume.side_effect = check_restored
        watch.launch.side_effect = launch
        self.lab.execute(self.plan)
        self.assertEqual(attempts, ['角色2','角色8','角色8','角色8','角色2'])
        self.assertEqual(self.lab.counters, [2,3,4])
        self.assertEqual(engine.resume_info(self.plan)['state'], 'done')
        self.recover.assert_called_once()
        self.resume.assert_called_once()
        self.enter.assert_not_called()

    def test_timeout_while_switching_teams_reattaches_live_battle_once(self):
        seen=[]
        def launch(dev,*args,**kw):
            seen.append(self.lab.live['servant_1_name'])
            if len(seen)==2:
                token=stalled_game.Ticket(stalled_game.Process(2843,False),True,0,'battle')
                raise stalled_game.Interrupted(token,'battle')
            if len(seen)==3:
                self.assertIn('on_resume',kw)
                self.assertEqual(kw['on_resume']()['kind'],'battle')
            return self.lab.launch(dev,*args,**kw)
        watch.launch.side_effect=launch
        with patch.object(watch.rv,'detect_frame',return_value={'kind':'battle','proof':False}), \
                patch.object(runner,'prepare',wraps=runner.prepare) as prep:
            self.lab.execute(self.plan)
        self.assertEqual(seen,['角色2','角色8','角色8','角色2'])
        self.assertEqual(self.lab.counters,[2,3,4])
        self.assertEqual(prep.call_count,3)
        self.assertEqual(engine.verify_launch.call_count,3)
        self.resume.assert_not_called()
        self.enter.assert_not_called()

    def test_timeout_anr_resume_and_no_prompt_no_relaunch(self):
        def launch(dev,*args,**kw):
            if watch.launch.call_count==1:
                token=stalled_game.Ticket(stalled_game.Process(2843,True),True,0,'battle')
                raise stalled_game.Interrupted(token,'anr')
            return self.lab.launch(dev,*args,**kw)
        watch.launch.side_effect=launch
        self.resume.return_value=False
        with patch.object(stalled_game,'restart') as restart:
            with self.assertRaisesRegex(RuntimeError,'未见原战斗续接'):
                self.lab.execute(self.plan,last=1)
            restart.assert_called_once()
        self.enter.assert_not_called()
        watch.launch.assert_called_once()
        self.assertEqual(self.lab.counters,[])
        self.assertEqual(engine.resume_info(self.plan)['next'],1)

    def test_crash_in_fight_without_prompt_persists_device_and_does_not_restart(self):
        self.plan['_scores']=True
        watch.launch.side_effect=relaunch.Exited(0,fighting=True)
        with self.assertRaisesRegex(RuntimeError,'未见原战斗续接'):
            self.lab.execute(self.plan,last=1)
        saved=engine.resume_info(self.plan)
        self.assertEqual((saved['next'],saved['state'],saved['pending']),(1,'uncertain',True))
        self.assertTrue(saved['unsettledBattle'] and saved['battlePaused'] and saved['resumeLogin'])
        self.assertEqual(len(saved['pauseDevice']),64)
        self.assertTrue(relaunch.can_resume(saved,1,1))
        self.assertFalse(relaunch.can_resume(saved,2,2))
        self.assertEqual(sorted(saved['scoreOrder']),list(range(5)))
        watch.launch.assert_called_once()
        self.assertEqual(self.lab.counters,[])
        with patch('deskcfg.devices',side_effect=OSError()):
            with self.assertRaisesRegex(RuntimeError,'暂停时的模拟器'):
                engine.run('auto',self.plan,1,1,'127.0.0.1:5555',Mock(),lambda:False,self.lab.counters.append,ack=True)
        self.assertEqual(engine.resume_info(self.plan),saved)
        watch.launch.assert_called_once()

    def test_crash_in_fight_goes_straight_to_battle(self):
        def reboot(dev,*args,**kw):
            self.assertTrue(dev.watch_interrupted_fight)
            dev.resumed_live=True
            return True
        def launch(dev,*args,**kw):
            if watch.launch.call_count==1:
                raise relaunch.Exited(0,fighting=True)
            self.assertFalse(dev.watch_interrupted_fight)
            self.assertEqual(kw['on_resume']()['kind'],'battle')
            return self.lab.launch(dev,*args,**kw)
        self.resume.side_effect=reboot
        watch.launch.side_effect=launch
        with patch.object(watch.rv,'detect_frame',return_value={'kind':'battle','proof':False}):
            self.lab.execute(self.plan,last=1)
        self.enter.assert_not_called()
        self.assertEqual(self.lab.counters,[2])
        self.assertEqual(engine.verify_launch.call_count,1)
        self.assertNotIn('unsettledBattle',engine.resume_info(self.plan))

    def test_crash_in_battle_recovers_result_once_then_changes_team(self):
        def launch(dev,*args,**kw):
            if watch.launch.call_count==1:
                raise relaunch.Exited(0,fighting=True)
            return self.lab.launch(dev,*args,**kw)
        def login(dev,*args,**kw):
            relaunch.interrupted_page(dev,None)
            self.fail('结算应交回原批次')
        self.resume.side_effect=login
        watch.launch.side_effect=launch
        with patch.object(watch.rv,'detect_frame',return_value={'kind':'loot','proof':True}):
            self.lab.execute(self.plan)
        self.assertEqual(engine.resume_info(self.plan)['state'],'done')
        self.assertEqual(self.lab.counters,[2,3,4])
        self.assertEqual(watch.launch.call_count,3)
        self.enter.assert_not_called()

    def test_recovery_result_needs_two_frames_and_a_live_checkpoint(self):
        watch.launch.side_effect=relaunch.Exited(0,fighting=True)
        self.resume.side_effect=relaunch.RecoveredResult('first')
        def frame(a):
            return {'kind':'loot','proof':a=='first'}
        with patch.object(watch.rv,'detect_frame',side_effect=frame):
            with self.assertRaisesRegex(RuntimeError,'尚未连续看到'):
                self.lab.execute(self.plan,last=1)
        self.assertEqual(self.lab.counters,[])
        self.assertTrue(engine.resume_info(self.plan)['unsettledBattle'])
        self.assertIsNone(relaunch.interrupted_page(SimpleNamespace(),'first'))
        watch.launch.assert_called_once()

    def test_timeout_positive_anr_recovers_original_prompt_in_second_team(self):
        def launch(dev,*args,**kw):
            if watch.launch.call_count==2:
                token=stalled_game.Ticket(stalled_game.Process(2843,True),True,0,'battle')
                raise stalled_game.Interrupted(token,'anr')
            return self.lab.launch(dev,*args,**kw)
        def reboot(dev,quest,*,allow_battle):
            self.assertTrue(allow_battle)
            self.assertFalse(dev.bbc_active)
            self.prompt.return_value=True
            return True
        self.resume.side_effect=reboot
        watch.launch.side_effect=launch
        with patch.object(stalled_game,'restart') as restart:
            self.lab.execute(self.plan)
        restart.assert_called_once()
        self.enter.assert_called_once()
        self.assertEqual(engine.verify_launch.call_count,3)
        self.assertEqual(self.lab.counters,[2,3,4])
        self.assertEqual(engine.resume_info(self.plan)['state'],'done')

    def test_frozen_preparation_restarts_before_counting_anything(self):
        count=0
        original=runner.prepare
        def freeze(*args,**kw):
            nonlocal count
            count+=1
            if count==2:raise RuntimeError('游戏前台无响应')
            return original(*args,**kw)
        with patch.object(stalled_game,'idle_process',return_value=stalled_game.Process(2843,True)), \
                patch.object(stalled_game,'restart') as restart,patch.object(runner,'prepare',side_effect=freeze):
            self.lab.execute(self.plan)
        restart.assert_called_once()
        self.assertFalse(restart.call_args.kwargs['during_bbc'])
        self.assertFalse(self.resume.call_args.kwargs['allow_battle'])
        self.assertEqual(self.lab.counters,[2,3,4])
        self.assertEqual(engine.verify_launch.call_count,3)
        self.assertEqual(count,4)

    def test_prepare_retries_on_steady_confirm_page_not_on_configuration_error(self):
        original=runner.prepare
        def prepare(*args,**kw):
            if prep.call_count==2:raise RuntimeError('卡片列表仍在移动，请检查画面。')
            return original(*args,**kw)
        with patch.object(ds,'fallback') as fallback,patch.object(runner,'prepare',side_effect=prepare) as prep:
            self.lab.execute(self.plan)
        self.assertEqual(prep.call_count,4)
        self.assertEqual([a[1] for a in self.lab.actions if a[0]=='assist'],[1,2,3])
        self.assertEqual(self.lab.counters,[2,3,4])
        fallback.assert_not_called()

    def test_unfamiliar_scene_only_uses_ai_after_local_wait_and_checks_actual_return(self):
        import run_recovery
        original=runner.prepare
        checks=[]
        def prepare(*args,**kw):
            if prep.call_count==1:raise RuntimeError('卡面或列表仍在移动')
            return original(*args,**kw)
        def page(*args):
            checks.append('frame')
            return 'confirm' if len(checks)>3 else ''
        def ai(dev,image,stage,**kw):
            self.assertEqual(len(checks),3)
            self.assertFalse(dev.bbc_active)
            self.assertFalse(self.lab.leases)
            self.assertEqual(stage,'出击前恢复')
            return True
        with patch.object(ds,'fallback',side_effect=ai) as fallback,patch.object(runner,'prepare',side_effect=prepare) as prep, \
                patch.object(run_recovery,'prep_page',side_effect=page):
            self.lab.execute(self.plan,last=1)
        fallback.assert_called_once()
        self.assertEqual(self.lab.counters,[2])
        self.assertEqual(len(checks),6)

    def test_ai_reply_without_a_page_is_not_an_order_to_launch(self):
        import run_recovery
        with patch.object(run_recovery,'prep_page',return_value=''),patch.object(ds,'fallback',return_value=True) as fallback, \
                patch.object(runner,'prepare',side_effect=RuntimeError('卡面或列表仍在移动')):
            with self.assertRaisesRegex(RuntimeError,'仍在移动'):
                self.lab.execute(self.plan,last=1)
        fallback.assert_called_once()
        watch.launch.assert_not_called()
        self.assertFalse(self.lab.counters)

    def test_no_retry_if_bbc_starts_or_invalid_team(self):
        def takeover(*args,**kwargs):
            bridge.state.return_value={'device_running':True}
            raise RuntimeError('卡面或列表仍在移动')
        with patch.object(ds,'fallback') as fallback,patch.object(runner,'prepare',side_effect=takeover) as prep:
            with self.assertRaisesRegex(RuntimeError,'仍在移动'):
                self.lab.execute(self.plan,last=1)
            prep.assert_called_once()
        bridge.state.return_value={'device_running':False}
        with patch.object(runner,'prepare',side_effect=RuntimeError('编队不兼容')) as prep:
            with self.assertRaisesRegex(RuntimeError,'编队不兼容'):
                self.lab.execute(self.plan,last=1)
            prep.assert_called_once()
        fallback.assert_not_called()
        watch.launch.assert_not_called()

    def test_preparation_recovery_has_shared_limit(self):
        with patch.object(runner,'prepare',side_effect=RuntimeError('卡面或列表仍在移动')) as prep:
            with self.assertRaisesRegex(RuntimeError,'仍在移动'):
                self.lab.execute(self.plan,last=1)
            self.assertEqual(prep.call_count,4)
        watch.launch.assert_not_called()
        self.assertFalse(self.lab.counters)

    def test_no_restart_if_bbc_launch_response_is_lost(self):
        watch.launch.side_effect=RuntimeError('未知结果')
        with patch.object(stalled_game,'idle_process') as probe,patch.object(stalled_game,'restart') as restart:
            with self.assertRaisesRegex(RuntimeError,'未知结果'):
                self.lab.execute(self.plan)
        probe.assert_not_called()
        restart.assert_not_called()
        self.assertFalse(self.lab.counters)
        self.assertEqual(engine.resume_info(self.plan)['state'],'uncertain')

    def test_recovery_in_battle_skips_team_rebuild_and_new_launch_checks(self):
        def resume(*args, **kwargs):
            self.prompt.return_value = True
            return True

        def launch(*args, **kwargs):
            if watch.launch.call_count == 1:
                raise relaunch.Exited(0)
            return self.lab.launch(*args, **kwargs)

        self.resume.side_effect = resume
        watch.launch.side_effect = launch
        with patch.object(runner, 'prepare', wraps=runner.prepare) as prep:
            self.lab.execute(self.plan, last=1)
        self.assertEqual(self.lab.counters, [2])
        self.assertEqual(prep.call_count, 1)
        engine.verify_launch.assert_called_once()
        self.enter.assert_called_once()
        self.assertEqual(watch.launch.call_count, 2)

    def test_running_or_mismatched_bbc_never_enters_recovery(self):
        watch.launch.side_effect = ds.Lost(1)
        with self.assertRaisesRegex(RuntimeError, '支援失效时的局数'):
            self.lab.execute(self.plan)
        self.recover.assert_not_called()
        self.assertFalse(self.lab.counters)
        info = engine.resume_info(self.plan)
        self.assertEqual((info['next'], info['state'], info['pending']), (1, 'uncertain', True))

    def test_fourth_interruption_at_one_checkpoint_stops_without_repeating(self):
        watch.launch.side_effect = [ds.Lost(0), relaunch.Exited(0), ds.Lost(0), relaunch.Exited(0)]
        with self.assertRaisesRegex(RuntimeError, '反复闪退'):
            self.lab.execute(self.plan)
        self.assertEqual((self.recover.call_count, self.resume.call_count), (2, 1))
        self.assertFalse(self.lab.counters)
        self.assertEqual(engine.resume_info(self.plan)['next'], 1)

    def test_old_save_resumes_at_next_run_and_uses_bound_script(self):
        # 字段与 1.1.0-beta 的存档一致，不依赖新版 save 写入。
        key = engine.key(self.plan)
        engine.STORE.mkdir(exist_ok=True)
        saved = dict(plan=key, next=2, last=3, state='ready', reason='', pending=False,
                     updated='2026-12-27 01:02:03')
        (engine.STORE / (key + '.json')).write_text(json.dumps(saved), 'utf8')
        with patch.object(navigation, 'last_quest', return_value=True):
            self.lab.execute(self.plan, first=2)
        self.assertEqual(self.lab.counters, [3,4])
        self.assertEqual([a[2] for a in self.lab.actions if a[0]=='assist'], ['角色20', '角色1'])
        self.assertEqual(engine.resume_info(self.plan)['state'], 'done')

    def test_feed_pending_after_lost_reply_never_replays_spend(self):
        self.plan.update(feeds=[dict(afterRun=1, id=2, name='角色2', level=12)], feedCount=1)
        self.lab.mock(lantern, 'to_list')
        handle = self.lab.mock(lantern, 'handle', side_effect=RuntimeError('确认后结果待核实'))
        with self.assertRaisesRegex(RuntimeError, '结果待核实'):
            engine.run('auto', self.plan, 1, 3, '127.0.0.1:16384', Mock(), lambda:False,
                       self.lab.counters.append, lanterns=dict(plan='plan'))
        self.assertEqual(self.lab.counters, [2])
        self.assertEqual(engine.resume_info(self.plan)['state'], 'feeds')
        import local_data
        with patch.object(local_data, 'feed_record', return_value={'state':'pending'}):
            with self.assertRaisesRegex(RuntimeError, '禁止重复使用'):
                engine.run('auto', self.plan, 2, 3, '127.0.0.1:16384', Mock(), lambda:False,
                           self.lab.counters.append, ack=True, lanterns=dict(plan='plan', profile='x'))
        handle.assert_called_once()
        watch.launch.assert_called_once()

    def test_changed_next_script_blocks_resume_before_feeding_previous_team(self):
        self.plan.update(feeds=[dict(afterRun=1, id=2, name='角色2', level=12)],
                         feedCount=1, _catch_up=True, _resume_extra=True)
        self.lab.path.write_text(json.dumps(fixture.strategy(8, 21)), 'utf8')
        handle = self.lab.mock(lantern, 'handle')
        route = self.lab.mock(lantern, 'to_list')
        with self.assertRaisesRegex(RuntimeError, '脚本已修改'):
            engine.run('auto', self.plan, 2, 3, '127.0.0.1:16384', Mock(), lambda:False,
                       self.lab.counters.append, ack=True, lanterns=dict(plan='plan'))
        route.assert_not_called()
        handle.assert_not_called()
        watch.launch.assert_not_called()
        self.assertFalse(self.lab.counters)

    def test_last_result_full_still_processes_planned_feed_once(self):
        self.plan.update(feeds=[dict(afterRun=1, id=2, name='角色2', level=12)],
                         feedCount=1, _embers=dict(mode='store'))
        self.lab.mock(overflow, 'detect', return_value=False)
        order = []
        self.lab.mock(embers, 'handle', side_effect=lambda *a: order.append('storage'))
        self.lab.mock(lantern, 'to_list')
        self.lab.mock(lantern, 'handle', side_effect=lambda *a: order.append('feed'))

        def launch(dev, n, log, commit, cancelled, **kw):
            order.append('win')
            commit(1, 'offline')
            if len(order) == 1:
                raise overflow.Full(1)
            return SimpleNamespace(won=1, capped=False)

        watch.launch.side_effect = launch
        engine.run('auto', self.plan, 1, 3, '127.0.0.1:16384', Mock(), lambda:False,
                   self.lab.counters.append, lanterns=dict(plan='plan'))
        self.assertEqual(order, ['win','storage','feed','win','win'])
        self.assertEqual(self.lab.counters, [2,3,4])

    def test_extra_and_normal_share_preparation_without_reusing_tea(self):
        self.plan.update(feeds=[dict(afterRun=2, id=8, name='角色8', level=12)], feedCount=1,
                         _catch_up=True, _record_extra=Mock(), _allow_items=True, _auto_master=True)
        self.plan['steps'][1]['tea'] = True
        self.lab.mock(lantern, 'to_list')
        self.lab.mock(lantern, 'handle', side_effect=[lantern.NeedBond(self.plan['feeds'][0]), None])
        self.lab.mock(bridge, 'cap_available', return_value=False)
        self.lab.mock(stagegoals, 'CapDetector')
        self.lab.mock(navigation, 'back_to_team')
        master = self.lab.mock(runner.gear, 'master')
        teas = []
        engine.verify_launch.side_effect = lambda dev, team: teas.append(team['tea'])
        with patch.object(sortie, 'arrange', wraps=sortie.arrange) as prepare:
            engine.run('auto', self.plan, 1, 3, '127.0.0.1:16384', Mock(), lambda:False,
                       self.lab.counters.append, lanterns=dict(plan='plan'))
        self.assertEqual((prepare.call_count, master.call_count), (4, 4))
        self.assertEqual(teas, [False, True, False, False])
        self.assertEqual(self.lab.counters, [2,3,4])
        self.plan['_record_extra'].assert_called_once_with(2, 1, None, 8)

    def test_one_session_per_execution(self):
        services = Services(*(Mock() for _ in range(5)))
        def new():
            return Run(self.plan, 1, 3, Mock(), Mock(), Mock(), Mock(), services, {})
        a, b = new(), new()
        a.step['_ce_session']['checked'] = True
        a.select(2, 3)
        self.assertTrue(a.step['_ce_session']['checked'])
        self.assertFalse(b.ce_session)
        self.assertNotIn('_ce_session', self.plan['steps'][0])
