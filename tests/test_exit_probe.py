"""观察中的 ADB 前台探测与战果记账，不访问设备、BBC 或在线服务。"""
import subprocess
from unittest import TestCase
from unittest.mock import Mock, patch

import bridge
import device
import ds_recovery as ds
import relaunch
import watch


def timeout():
    return subprocess.TimeoutExpired(['adb', 'shell', 'dumpsys', 'window'], 8)


DESKTOP = [b'mCurrentFocus=Window{a u0 app.lawnchair/a}', b'app.lawnchair/.Home',
           b'PID CMD\n1 a\n2 b\n3 c\n4 d']
FOCUS = b'mCurrentFocus=Window{a u0 com.bilibili.fatego/.Main}'


class ExitProbe(TestCase):
    def setUp(self):
        self.dev = device.Device(Mock(), Mock(return_value=False))
        self.dev.ds_batch = True
        self.enabled = self.enterContext(patch.object(ds, 'enabled', return_value=True))
        self.cmd = self.enterContext(patch.object(subprocess, 'check_output'))
        self.sleep = self.enterContext(patch('time.sleep'))
        self.clock = self.enterContext(patch.object(relaunch, 'time'))
        self.clock.monotonic.return_value = 100

    def test_query_failure_on_any_read_requires_fresh_pair_of_exit_checks(self):
        for index in range(6):
            with self.subTest(index=index):
                self.cmd.reset_mock()
                self.cmd.side_effect = (DESKTOP * 2)[:index] + [timeout()] + DESKTOP * 2
                self.assertFalse(relaunch.observe_missing(self.dev))
                self.assertFalse(relaunch.observe_missing(self.dev))
                self.assertEqual(self.cmd.call_count, index+1)
                self.clock.monotonic.return_value += 5
                self.assertTrue(relaunch.observe_missing(self.dev))
                self.assertEqual(self.cmd.call_count, index+7)
                self.assertIsNone(self.dev._exit_probe_retry)

    def test_capped_backoff_keeps_order_and_resets_on_success(self):
        delays = [5, 10, 20, 30, 30]
        self.cmd.side_effect = [timeout(), subprocess.CalledProcessError(1, 'adb'),
                                OSError('offline'), timeout(), timeout(), FOCUS, timeout()]
        for n, delay in enumerate(delays, 1):
            self.assertFalse(relaunch.observe_missing(self.dev))
            self.clock.monotonic.return_value += delay-1
            self.assertFalse(relaunch.observe_missing(self.dev))
            self.assertEqual(self.cmd.call_count, n)
            self.clock.monotonic.return_value += 1
        self.assertFalse(relaunch.observe_missing(self.dev))
        self.assertIsNone(self.dev._exit_probe_retry)
        self.assertFalse(relaunch.observe_missing(self.dev))
        self.assertEqual(self.dev._exit_probe_retry, (1, self.clock.monotonic.return_value+5))
        self.clock.sleep.assert_not_called()

    def test_cancellation_logic_errors_and_preflight_never_suppressed(self):
        self.cmd.side_effect = timeout()
        with self.assertRaises(RuntimeError):
            relaunch.missing(self.dev)
        with patch.object(relaunch, 'on_launcher', side_effect=RuntimeError('logic failure')):
            with self.assertRaisesRegex(RuntimeError, 'logic failure'):
                relaunch.observe_missing(self.dev)
        self.dev.cancelled.side_effect = [False, True]
        with self.assertRaises(RuntimeError):
            relaunch.observe_missing(self.dev)

    def test_false_when_disabled_and_no_probe(self):
        self.enabled.return_value = False
        self.assertFalse(relaunch.observe_missing(self.dev))
        self.cmd.assert_not_called()

    def test_timeout_mid_batch_keeps_observing_settlements(self):
        self.cmd.side_effect = timeout()
        trace = [(2,'battle'), (1,'loot'), (1,'battle'), (1,'unknown'), (0,'loot')]
        states = [dict(device_running=bool(left),
                       battle_settings=dict(run_times=left, battle_type_index=0))
                  for left,_ in trace]
        self.dev.snap = Mock(side_effect=[(None,k,None) for _,k in trace])
        wins = []
        def result(k):
            return dict(kind=k, evidence=k, proof=k=='loot')
        with patch.object(bridge,'start_batch',side_effect=lambda n,c,send:send()) as start, \
             patch.object(bridge,'state',side_effect=states), patch.object(bridge,'stop') as stop, \
             patch.object(ds,'request') as request, patch.object(watch.rv,'detect_frame',side_effect=result):
            out = watch.launch(self.dev,2,self.dev.log,lambda n,msg:wins.append(n),self.dev.cancelled)
        self.assertEqual(out.won,2)
        self.assertEqual(wins,[1,2])
        self.cmd.assert_called_once()
        self.assertEqual(self.cmd.call_args.args[0][-3:],['shell','dumpsys','window'])
        start.assert_called_once()
        stop.assert_not_called()
        request.assert_not_called()
