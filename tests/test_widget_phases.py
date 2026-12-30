"""用模拟任务观察小窗状态，无设备、网络、存档或游戏操作。"""
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import ds_recovery as ds
import feed_task
import navigation
import overflow
import sortie
import watch
import widget_events


class WidgetPhases(TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.history = []
        self.current = 'running'
        self.visible = True
        self.stack.enter_context(widget_events.bind(self))

    def phase(self, name):
        if name != self.current:
            self.history.append(name)
            self.current = name

    def stub(self, name, **kwargs):
        return self.stack.enter_context(patch(name, **kwargs))

    def test_watch_uses_observed_frames_and_throttles_optional_probes(self):
        timers = watch.WatchTimers(0, Mock())
        image = SimpleNamespace(shape=(720, 1280, 3))
        probe = self.stub('navigation.assist_page', side_effect=[True, RuntimeError()])
        self.visible = False
        timers.display(0, image, 'unknown', True, False)
        self.visible = True
        timers.display(1, image, 'unknown', True, True)
        probe.assert_not_called()
        timers.display(2, image, 'ap', True, False)
        timers.display(3, image, 'unknown', True, False)
        timers.display(3.1, image, 'unknown', True, False)
        probe.assert_called_once_with(image)
        timers.display(4, image, 'unknown', True, False)
        self.assertEqual(self.history, ['ap', 'support', 'running'])
        timers.display(5, image, 'ap', True, False)
        timers.display(6, image, 'battle', True, False)
        self.assertEqual(self.current, 'running')

    def test_team_only_for_changes_then_running_on_handoff(self):
        self.stub('runner.prepare', return_value={'same': True})
        args = Mock(), {}, {}, {}, Mock(), Mock()
        sortie.arrange(*args, check=True)
        self.assertEqual(self.history, [])
        sortie.arrange(*args)
        self.assertEqual(self.current, 'team')
        self.stub('watch.launch', return_value=Mock())
        self.stub('diagnostics.phase')
        run = Mock(bundle={}, quest={}, number=1, step={'slots': []})
        sortie._observe(run, sortie.Batch({}, 1, [], Mock()), 1)
        self.assertEqual(self.current, 'running')

    def test_return_refill_then_support_error_restores_previous_state(self):
        dev = Mock()
        dev.cancelled.return_value = False
        dev.snap.side_effect = [(None, screen, None) for screen in ('map', 'refill', 'assist')]
        self.stub('navigation.targets')
        self.stub('navigation._check_capacity')
        self.stub('navigation._action', return_value=('上次执行的关卡', (22, 42)))
        self.stub('navigation.checked_card', return_value=('map', (22, 42)))
        self.stub('navigation.duel_entry_target', return_value='')
        self.stub('navigation.assist_page', side_effect=lambda screen: screen == 'assist')
        self.stub('navigation.time.sleep')
        self.stub('apguard.supply.meter', return_value=None)
        self.stub('apguard.panel', side_effect=[None, 'list', None])
        self.stub('apguard.replenish', return_value='apple')
        self.stub('navigation.select_support', side_effect=navigation._select_support)
        self.stub('bridge.assist_ready', side_effect=RuntimeError('offline'))
        with self.assertRaisesRegex(RuntimeError, 'offline'):
            navigation.back_to_team(dev, {}, {}, {}, verified_list=True)
        self.assertEqual(self.history, ['ap', 'running', 'support', 'running'])

    def test_native_training_store_and_sell_own_the_display_until_return(self):
        import bbc_embers
        import widget_render
        def during(dev,kind,stars,targets,**kwargs):
            self.assertEqual(self.current,kind)
            self.assertIs(widget_render._asset(kind),widget_render._asset('ember'))
            self.assertIsNot(widget_render._asset(kind),widget_render._asset('running'))
        self.stub('bbc_embers._delegate',side_effect=during)
        with widget_events.scoped('ember'):
            for kind in ('train','store','sell'):
                bbc_embers.run(None,kind,[5])
                self.assertEqual(self.current,'ember')
        self.assertEqual(self.current,'running')

    def test_train_stays_visible_during_failure_cleanup(self):
        import bbc_embers
        self.stub('bbc_embers._delegate',side_effect=RuntimeError('interrupted'))
        with self.assertRaises(RuntimeError),widget_events.scoped('ember',keep_on_error=True):
            bbc_embers.run(None,'train',[4,5])
        self.assertEqual(self.history,['ember','train'])

    def test_nested_cleanup_restores_lantern_state(self):
        run = Mock(manage=True, number=1, last=2, bundle={'feeds': [{'afterRun': 0}]})
        run.cancelled.return_value = False
        self.stub('diagnostics.phase')
        self.stub('bridge.state', return_value={'device_running': False})
        self.stub('lantern.to_list', side_effect=overflow.Full())
        self.stub('lantern.handle')
        self.stub('embers.handle')
        feed_task.feed_at(run, 0, True)
        self.assertEqual(self.history, ['lantern', 'ember', 'lantern', 'running'])

    def test_ai_shows_only_during_actual_advice_and_execution(self):
        dev = Mock(ds_quest={'name': 'test'}, bbc_active=False)
        dev.cancelled.return_value = False
        enabled = self.stub('ds_recovery.enabled', return_value=False)
        self.stub('ds_recovery.incident')
        self.stub('ds_recovery.decide', return_value={'action': 'wait'})
        self.stub('ds_recovery.apply_hint', side_effect=RuntimeError('test'))
        self.assertFalse(ds.fallback(dev, None, 'test'))
        self.assertEqual(self.history, [])
        enabled.return_value = True
        with self.assertRaisesRegex(RuntimeError, 'test'):
            ds.fallback(dev, None, 'test')
        self.assertEqual(self.history, ['recover', 'running'])
