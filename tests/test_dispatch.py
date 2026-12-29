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
