"""Readiness only. Never launch a real application from these tests."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch, Mock
from contextlib import ExitStack
import bbc_assist as companion
import bridge, deskcfg, rotation_host


def state(**kw):
    return dict({'ready':True,'device_available':True,'device_running':False},**kw)


class StartTests(TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        def stub(module,name,**kw):
            return stack.enter_context(patch.object(module,name,**kw))
        self.jobs=rotation_host.Jobs()
        self.jobs.plans['plan']=({},'')
        self.request=stub(bridge,'_request',return_value=dict(success=True))
        self.running=stub(deskcfg,'bbc_open',return_value=False)
        stub(companion,'resolve',return_value=('exe','3.96','path','id'))
        self.verify=stub(companion,'compatible',return_value=True)
        self.prepare=stub(companion,'prepare',return_value=(Path('fake.exe'),Path('fake')))
        self.spawn=stub(companion.subprocess,'Popen')
        self.spawn.return_value.poll.return_value=None
        self.clock=stub(companion,'time')
        self.clock.monotonic.return_value=0

    def ensure(self):
        return self.jobs.api(dict(op='ensure-bbc',key='plan'))

    def test_cold_start_then_reuse(self):
        with patch.object(companion,'_status',side_effect=[None,None,None,state(ready=False),
                            state(device_available=False),state(),state()]):
            self.assertTrue(self.ensure()['started'])
            self.assertFalse(self.ensure()['started'])
        self.spawn.assert_called_once()
        self.prepare.assert_called_once()
        self.assertFalse(self.jobs.busy or self.jobs.launching)
        self.assertIsNone(self.jobs.ticket)
        self.assertTrue(all(x.args[0] in ('bond_compat','get_settings') for x in self.request.call_args_list))

    def test_tray_or_slow_start(self):
        self.running.return_value=True
        with patch.object(companion,'_status',side_effect=[None,None,state()]):
            self.assertTrue(self.ensure()['ready'])
        self.spawn.assert_not_called()
        self.prepare.assert_not_called()

    def test_user_starts_bbc_during_copy(self):
        self.running.side_effect=[False,True]
        with patch.object(companion,'_status',side_effect=[None,state()]):
            self.assertFalse(self.ensure()['started'])
        self.spawn.assert_not_called()

    def test_port_conflict_busy_and_incompatible_are_preserved(self):
        self.request.side_effect=RuntimeError('occupied')
        with self.assertRaisesRegex(RuntimeError,'occupied'):self.ensure()
        self.request.side_effect=None
        self.verify.return_value=False
        with patch.object(companion,'_status',return_value=state()):
            with self.assertRaisesRegex(ValueError,'不匹配'):self.ensure()
        with patch.object(companion,'_status',return_value=state(device_running=True)):
            with self.assertRaisesRegex(ValueError,'正在执行'):self.ensure()
        self.spawn.assert_not_called()
        self.assertFalse(self.jobs.launching)

    def test_refused_port_only(self):
        for problem in (TimeoutError(),PermissionError(),ConnectionRefusedError()):
            error=RuntimeError('unavailable')
            error.__cause__=problem
            self.request.side_effect=error
            if isinstance(problem,ConnectionRefusedError):
                self.assertIsNone(companion._status())
            else:
                with self.assertRaises(RuntimeError):companion._status()
        self.spawn.assert_not_called()

    def test_timeout_does_not_relaunch(self):
        self.clock.monotonic.side_effect=[0,31,32,63]
        self.running.side_effect=[False,False,True]
        with patch.object(companion,'_status',return_value=None):
            for _ in range(2):
                with self.assertRaisesRegex(ValueError,'超时'):self.ensure()
        self.spawn.assert_called_once()
        self.assertFalse(self.jobs.launching or self.jobs.busy)

    def test_device_still_offline(self):
        self.clock.monotonic.side_effect=[0,31]
        with patch.object(companion,'_status',return_value=state(device_available=False)):
            self.assertFalse(self.ensure()['ready'])
        self.spawn.assert_not_called()

    def test_can_reuse_ordinary_bbc_with_valid_legacy_api(self):
        self.request.side_effect=[state(),RuntimeError('BBC 未能完成 bond_compat'),dict(config=dict(server='CH',assistIdx=2))]
        self.assertTrue(self.ensure()['ready'])
        self.spawn.assert_not_called()

    def test_no_plan_or_active_job(self):
        with self.assertRaises(RuntimeError):self.jobs.api(dict(op='ensure-bbc',key='expired'))
        self.jobs.busy=True
        with self.assertRaises(RuntimeError):self.ensure()
        self.request.assert_not_called()

    def test_no_double_start_or_concurrent_launch_from_settings(self):
        def check():
            with self.assertRaisesRegex(RuntimeError,'正在连接'):self.ensure()
            with self.assertRaisesRegex(RuntimeError,'正在连接'):self.jobs.api(dict(op='launch-bbc'))
            self.assertFalse(self.jobs.api(dict(op='state'))['busy'])
            return state()
        with patch.object(companion,'_status',side_effect=check):
            self.assertTrue(self.ensure()['ready'])
        self.assertFalse(self.jobs.launching)
