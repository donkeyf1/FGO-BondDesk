"""小窗复用本次 AP 补给统计，不读历史累计、不访问游戏。"""
from unittest import TestCase
from unittest.mock import Mock, patch

import rotation_host as host
import supply


ZERO = dict(gold=0, silver=0, blue=0, copper=0)


class WidgetFruit(TestCase):
    def setUp(self):
        self.jobs = host.Jobs()
        self.display = self.jobs.display

    def check_apples(self, expected, estimated=False, unknown=0, stones=0):
        view = self.display.snapshot()
        self.assertEqual(view['apples'], dict(expected, stones=stones) if expected is not None else None)
        self.assertIs(view['applesEstimated'], estimated)
        self.assertEqual(view['applesUnknown'], unknown)

    def test_no_supply_then_observed_only_and_freeze(self):
        self.check_apples(None)
        meter = supply.Meter(None, None, 40)
        self.display.begin('a', 'key', 10, {}, 1, 10, None, supply=meter.stats())
        self.check_apples(ZERO)
        with patch('supply.read', return_value=['', '消耗4个', '']):
            meter.apple(None, 'copper', amount=True)
        self.display.update_supply(meter.stats())
        self.check_apples(ZERO)
        meter.finish()
        with patch('supply.read', return_value=['', '', '']):
            meter.apple(None, None)
        meter.finish()
        stats = meter.stats()
        self.display.update_supply(stats)
        self.display.update_supply(stats)
        stats['fruit']['copper'] = 17
        self.display.snapshot()['apples']['gold'] = 5
        self.check_apples(dict(ZERO, copper=4), unknown=1)
        self.display.finish(True, False, '暂停')
        self.display.update_supply(None)
        self.check_apples(dict(ZERO, copper=4), unknown=1)
        self.display.begin('b', 'key', 10, {}, 2, 10, None)
        self.check_apples(None)

    def test_stones_observed_only(self):
        meter = supply.Meter(dict(strategy='direct', limit=2), 2, 20)
        meter.start_estimate(147, 0)
        self.display.begin('a', 'key', 18, {}, 1, 18, None, supply=meter.stats())
        meter.reserve(147)
        self.display.update_supply(meter.stats())
        self.check_apples(ZERO, estimated=True)
        meter.finish()
        meter.finish()
        meter.settled('gold')
        self.display.update_supply(meter.stats())
        self.display.finish(False, False, '完成')
        self.check_apples(ZERO, estimated=True, stones=1)

    def test_job_matches_web_combined_estimate_resets_on_restart(self):
        jobs = self.jobs
        key = 'd' * 24
        for name in ('diagnostics', 'bridge', 'dc.devices', 'engine.validate_config',
                     'Jobs.notify_pause', 'save_supply'):
            self.enterContext(patch('rotation_host.' + name))
        self.enterContext(patch.object(host, 'info', return_value={}))
        self.enterContext(patch.object(host, 'history', return_value={
            'supply': dict(fruit=dict(ZERO, blue=11), unknown=3)}))
        self.enterContext(patch.object(host.runner, 'validate_range', return_value=([], False)))
        self.enterContext(patch.object(host.threading, 'Thread',
                                     side_effect=lambda target, daemon: Mock(start=target)))
        saved = []

        def run(mode, bundle, *args, **kwargs):
            meter = bundle['_supply']
            self.check_apples(ZERO, estimated=True)
            if saved:
                saved[0].settled('copper')
                self.check_apples(ZERO, estimated=True)
                return '完成'
            saved.append(meter)
            with patch('supply.read', return_value=['消耗1个白银果实', '', '']):
                meter.apple(None, 'silver')
            self.check_apples(ZERO, estimated=True)
            meter.finish()
            self.check_apples(dict(ZERO, silver=1), estimated=True)
            meter.settled('gold')
            meter.settled('gold')
            self.check_apples(dict(ZERO, silver=1, gold=1), estimated=True)
            return '完成'

        for expected in (dict(ZERO, gold=1, silver=1), ZERO):
            bundle = dict(quest=dict(name='测试', ap=40), runs=10, _own_only=True,
                          _forms=[], _bindings=[], _fixed=None)
            jobs.ticket = ('t', float('inf'), key, bundle, '', 'auto', 1, 10, 'fake', False, None, {})
            with patch.object(host.engine, 'run', side_effect=run):
                state = jobs.start(dict(ticket='t', apStart=0, apMax=150))
            self.assertEqual(state['message'], '完成')
            self.assertEqual(state['supply']['estimate'], expected)
            self.check_apples(expected, estimated=True)
