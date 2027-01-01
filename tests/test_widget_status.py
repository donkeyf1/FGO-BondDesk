"""End-to-end status projection with an isolated settings directory and virtual clock."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest import TestCase
from unittest.mock import Mock, patch

import rotation_host as host
import widget_events
from widget_status import RunDisplay


class RunDisplayTests(TestCase):
    key = 'e' * 24

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.now = 1.
        self.factory = Mock()
        self.jobs = host.Jobs()
        self.display = self.jobs.display = RunDisplay(self.root, lambda: self.now, self.factory)

    def start(self):
        self.display.begin('abc', self.key, 100,
                           {'intervals': [[1, 5], [8, 9]], 'extras': {'5': [{}]}}, 10, 40,
                           {'completed': 8, 'cards': 2, 'quartz': 32})

    def test_preference_round_trip_and_manual_close_during_run(self):
        self.display.restore()
        self.factory.assert_not_called()
        self.start()
        self.jobs.busy = True
        self.jobs.api(dict(op='widget-settings', visible=True, topmost=True))
        _, close, fail, position = self.factory.call_args.args
        self.assertEqual(position.parent, self.root)
        self.now += 91
        close()
        state = self.jobs.api(dict(op='state'))['widget']
        self.assertFalse(state['visible'])
        self.assertTrue(state['running'])
        self.assertEqual(state['elapsedMs'], 91000)
        self.assertEqual(json.loads(self.display.path.read_text()),
                         dict(visible=False, topmost=True, characters=True, lootDrops=True))
        other = RunDisplay(self.root, factory=self.factory)
        other.restore()
        self.assertTrue(other.state()['topmost'])
        self.assertFalse(other.visible)
        self.assertEqual(other.snapshot()['phase'], 'idle')
        self.assertEqual(self.factory.call_count, 1)
        fail('小窗出错')
        self.assertTrue(self.jobs.busy)
        self.assertFalse(self.jobs.stop.is_set())
        with self.assertRaises(ValueError):
            self.jobs.api(dict(op='widget-settings', visible='false', topmost=True))

    def test_character_settings_survive_old_clients_menu_and_restart(self):
        self.display.path.write_text('{"visible": true, "topmost": true}')
        self.display.restore()
        self.assertTrue(self.display.snapshot()['characters'])
        self.start()
        self.jobs.busy = True
        self.now += 21
        prefs = dict(op='widget-settings', visible=True, topmost=True, characters=False)
        state = self.jobs.api(prefs)
        self.assertFalse(state['characters'])
        self.assertEqual(self.display.snapshot()['elapsed'], 21)
        self.assertTrue(state['running'])
        self.assertTrue(state['topmost'])
        self.display._menu('unpin', {})
        self.display._closed()
        self.assertEqual(json.loads(self.display.path.read_text()),
                         dict(visible=False, topmost=False, characters=False, lootDrops=True))
        other = RunDisplay(self.root, factory=self.factory)
        other.restore()
        self.assertFalse(other.snapshot()['characters'])
        self.assertFalse(self.jobs.api(dict(op='widget-settings',visible=True,topmost=False))['characters'])
        for invalid in (None, 'false', 0, 1):
            with self.assertRaises(ValueError):
                self.jobs.api(dict(prefs, characters=invalid))
        self.assertFalse(self.jobs.api(dict(op='widget-settings'))['characters'])
        self.assertTrue(self.jobs.api(dict(prefs, characters=True))['characters'])

    def test_drop_preference_migrates_and_persists_through_menu_and_restart(self):
        self.display.path.write_text('{"visible": true, "topmost": false, "characters": true}')
        self.display.restore()
        self.assertTrue(self.jobs.api(dict(op='widget-settings'))['lootDrops'])
        self.start()
        self.jobs.busy = True
        prefs = dict(op='widget-settings', visible=True, topmost=False, characters=True, lootDrops=False)
        self.assertFalse(self.jobs.api(prefs)['lootDrops'])
        self.assertFalse(self.jobs.api(dict(op='state'))['widget']['lootDrops'])
        state = self.display.snapshot()
        self.assertFalse(state['lootDrops'])
        self.assertEqual((state['quartz'], state['cards']), (32, 2))
        self.display._menu('pin', {})
        self.assertTrue(self.display.state()['topmost'])
        self.assertFalse(self.jobs.api(dict(op='widget-settings', visible=True,
                                           topmost=True, characters=False))['lootDrops'])
        self.display._closed()
        self.assertEqual(json.loads(self.display.path.read_text()),
                         dict(visible=False, topmost=True, characters=False, lootDrops=False))
        other = RunDisplay(self.root, factory=self.factory)
        other.restore()
        self.assertFalse(other.snapshot()['lootDrops'])
        for bad in (None, 'false', 0, 1):
            with self.assertRaises(ValueError):
                self.jobs.api(dict(prefs, lootDrops=bad))
        self.assertFalse(self.display.state()['visible'])
        self.assertFalse(self.display.state()['lootDrops'])
        self.assertTrue(self.jobs.api(dict(prefs, lootDrops=True))['lootDrops'])
        self.assertTrue(self.display.snapshot()['lootDrops'])
        self.assertFalse(self.jobs.stop.is_set())

    def test_shared_clock_survives_scopes_and_freezes_on_finish(self):
        for pause, error, final in [(True, True, 'paused'), (False, True, 'error'), (False, False, 'done')]:
            self.start()
            self.assertEqual(self.display.snapshot()['elapsed'], 0)
            with widget_events.bind(self.display):
                with widget_events.scoped('team'):
                    self.now += 90099.25
                    worker = Thread(target=widget_events.phase, args=('ap',))
                    worker.start()
                    worker.join()
                    self.assertEqual(self.display.snapshot()['phase'], 'team')
                    self.assertEqual(self.display.state()['elapsedMs'], 90099250)
            self.display.finish(pause, error, '礼装不匹配')
            self.now += 800
            self.assertEqual(self.display.snapshot()['elapsed'], 90099)
            self.assertEqual(self.display.snapshot()['phase'], final)
            self.assertEqual(self.display.state()['elapsedMs'], 90099250)

    def test_rewards_are_bound_to_the_actual_settlement(self):
        self.start()
        self.assertEqual(self.display.snapshot()['completed'], 8)
        self.assertEqual(self.display.snapshot()['phase'], 'running')
        update = dict(op='widget-rewards', job='abc', key=self.key, completed=9, cards=4, quartz=62)
        self.assertFalse(self.jobs.api(update)['accepted'])
        self.display.advance()
        for change in [dict(job='old'), dict(key='x'), dict(cards=-1), dict(completed=8)]:
            self.assertFalse(self.jobs.api(dict(update, **change))['accepted'])
        self.assertTrue(self.jobs.api(update)['accepted'])
        self.assertEqual(self.display.snapshot()['phase'], 'cards')
        self.display.phase('recover')
        self.assertEqual(self.display.snapshot()['phase'], 'recover')
        self.display.phase('running')
        self.now += 8
        self.assertTrue(self.jobs.api(update)['accepted'])
        self.assertEqual(self.display.snapshot()['phase'], 'quartz')
        self.display.finish(False, True, '礼装识别失败')
        self.assertEqual(self.display.snapshot()['phase'], 'error')
        self.assertEqual(self.display.snapshot()['quartz'], 62)

    def test_hover_totals_follow_confirmed_rewards_and_reset_with_job(self):
        details = dict(cardsTarget=0, quartzTarget=60, lanterns=0, lanternsTarget=1)
        seed = dict(completed=2, cards=0, quartz=30, **details)
        self.display.begin('first', self.key, 20, {'intervals': [[1, 2]]}, 3, 10, seed)
        def values():
            snapshot = self.display.snapshot()
            return {k: snapshot[k] for k in details}
        self.assertEqual(values(), details)
        update = dict(seed, op='widget-rewards', job='first', key=self.key, lanterns=1)
        for change in [dict(job='old'), dict(key='other'), dict(completed=1),
                       dict(cardsTarget=True), dict(quartzTarget=-1), dict(lanternsTarget='1'),
                       dict(lanterns=10**12 + 1)]:
            self.assertFalse(self.jobs.api(dict(update, **change))['accepted'])
            self.assertEqual(values(), details)
        self.assertTrue(self.jobs.api(update)['accepted'])
        self.assertEqual(self.display.snapshot()['phase'], 'running')
        self.assertEqual(values(), dict(details, lanterns=1))
        legacy = {k: v for k, v in update.items() if k not in details}
        self.assertTrue(self.jobs.api(legacy)['accepted'])
        self.display.finish(True, False, '暂停')
        self.assertEqual(values(), dict(details, lanterns=1))
        self.display.begin('second', self.key, 20, {'intervals': [[1, 2]]}, 3, 10, None)
        self.assertFalse(self.jobs.api(update)['accepted'])
        self.assertEqual(values(), dict.fromkeys(details))
        custom = dict(update, job='second', cardsTarget=None, quartzTarget=None,
                      lanterns=0, lanternsTarget=None)
        self.assertTrue(self.jobs.api(custom)['accepted'])
        self.assertEqual(values(), dict(dict.fromkeys(details), lanterns=0))

    def test_background_watch_wakes_at_settlement_or_stop(self):
        self.start()
        self.display.configure(True, True)
        self.assertFalse(self.display.wait('abc', 8, timeout=0))
        for completed, action in [(8, self.display.advance), (9, lambda: self.display.finish(True, False, '暂停'))]:
            signal = Event()
            def listen():
                reply = self.jobs.api(dict(op='widget-wait', job='abc', completed=completed))
                if reply['changed']:
                    signal.set()
            thread = Thread(target=listen, daemon=True)
            thread.start()
            action()
            self.assertTrue(signal.wait(1))
            thread.join(1)
            self.assertFalse(thread.is_alive())

    def test_real_job_only_counts_commits_and_excludes_checks(self):
        jobs = self.jobs
        for name in ('diagnostics', 'bridge', 'dc.devices', 'engine.validate_config', 'Jobs.notify_pause'):
            self.enterContext(patch('rotation_host.' + name))
        self.enterContext(patch.object(host.pd, 'DATA', self.root))
        self.enterContext(patch.object(host.engine, 'STORE', self.root/'records'))
        self.enterContext(patch.object(host.runner, 'validate_range', return_value=([], False)))
        self.enterContext(patch.object(host.threading,'Thread',
            side_effect=lambda target, daemon: Mock(start=target)))
        def run(mode, bundle, lo, hi, serial, log, cancelled, progress, **kw):
            widget_events.phase('support')
            self.now += 12
            if mode == 'auto':
                self.assertEqual(self.display.snapshot()['phase'], 'support')
                progress(2)
                bundle['_record_extra'](1, 1, None, 8)
                self.now += 11
            return '完成'
        for mode in ('auto', 'check', 'team'):
            bundle = dict(quest=dict(name='样例', ap=40), runs=10, _own_only=True, _forms=[], _bindings=[], _fixed=None)
            jobs.ticket = ('t', float('inf'), self.key, bundle, '', mode, 1, 10, 'fake', False, None, {})
            with patch.object(host.engine, 'run', side_effect=run):
                state = jobs.start(dict(ticket='t', apStart=0, apMax=150))
            self.assertEqual(state['message'], '完成')
            self.assertFalse(state['widget']['running'])
            self.assertEqual(state['widget']['elapsedMs'], 23000)
            self.assertEqual(self.display.snapshot()['phase'], 'done')
            self.assertEqual(self.display.snapshot()['completed'], 2)
