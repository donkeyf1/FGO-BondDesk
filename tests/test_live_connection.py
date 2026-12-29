"""实机测试器连接回归。所有外部服务、设备及截图均为模拟数据。"""
from unittest import TestCase
from unittest.mock import Mock, patch
from pathlib import Path
import cv2
import numpy as np

import bbc_assist
import bridge
import deskcfg as dc
import device
import emulators as em
import frameio
import live_connection as live


ONE = '127.0.0.1:16384'
TWO = '127.0.0.1:16416'


class LiveTest(TestCase):
    def setUp(self):
        def stub(obj, name, **kw):
            return self.enterContext(patch.object(obj, name, **kw))
        self.info = dict(comm='新版接口', bbcVersion='3.96', ocr=True,
                         items={k:dict(ok=True) for k in ('resources','adb','bbc')})
        self.state = dict(ready=True, device_running=False, device_available=True, popup_queue_size=0)
        self.config = dict(server='CH', assistIdx=2, servant_0_name='private-data')
        self.endpoints = dict(snapshot=dict(kind='Android', serial=ONE),
                              operate=dict(kind='Android', serial=ONE))
        self.assist = dict(version=1, state='idle')
        table = dict(get_status=self.state, get_config=dict(config=self.config),
                     bond_compat={}, bond_assist_status=self.assist, bond_devices=self.endpoints)
        self.commands = stub(bridge, '_request', side_effect=lambda cmd:table[cmd])
        self.launch = stub(bbc_assist, 'launch', return_value={'ready':True})
        self.compatible = stub(bbc_assist, 'compatible', return_value=True)
        self.focused = stub(dc, 'focused', return_value=True)
        stub(dc, 'status', return_value=self.info)
        stub(dc, 'layout', return_value=None)
        stub(dc, 'configure')
        stub(dc, 'path', return_value=Path('adb.exe'))
        stub(device, 'SERIAL', new='')
        stub(device, 'ADB', new=Path('adb.exe'))
        stub(bridge, '_SERIAL', new='')
        self.adb = stub(device.subprocess, 'check_output',
                        return_value=b'mCurrentFocus=Window com.bilibili.fatego/Activity')
        self.png = cv2.imencode('.png', np.zeros((720,1280,3), np.uint8))[1].tobytes()
        self.grab = stub(frameio, 'adb_read', return_value=self.png)
        def run(args, *rest):
            if args[1] == 'devices':
                return ONE+'\tdevice\n'+TWO+'\tdevice\n'
            if args[1] == '-s':
                return ''  # 两台设备身份各自独立
            raise AssertionError(args)
        devs = em.Devices('adb', run, lambda:[], lambda _: {})
        stub(dc, 'devices', return_value=devs)
        self.cancelled = Mock(return_value=False)
        self.connection = live.LiveConnection(Mock(), self.cancelled)

    def test_probe_verified_with_no_implicit_start_or_global_binding(self):
        report = self.connection.probe()
        self.assertTrue(report['ready'])
        self.assertEqual(report['serial'], ONE)
        self.assertNotIn('private-data', str(report))
        self.assertIn('1280×720', str(report['fields']))
        self.assertFalse(device.SERIAL or bridge._SERIAL)
        self.adb.assert_not_called()
        self.launch.assert_not_called()

    def test_probe_offline_does_not_start_bbc(self):
        self.commands.side_effect = RuntimeError('未连接')
        self.assertFalse(self.connection.probe()['ready'])
        self.launch.assert_not_called()
        self.assertTrue(self.connection.start_bbc()['ready'])
        self.launch.assert_called_once_with(for_rotation=False)

    def test_unavailable_busy_or_selecting_assist_blocks_probe(self):
        for name, flag in (('device_running', True), ('ready', False), ('device_available', False)):
            with patch.dict(self.state, {name:flag}):
                self.assertFalse(self.connection.probe()['ready'])
        self.assist['state'] = 'working'
        self.assertFalse(self.connection.probe()['ready'])
        self.grab.assert_not_called()

    def test_mismatched_device_or_adapter_not_allowed(self):
        self.assertFalse(self.connection.probe('10.0.0.1:5555')['ready'])
        self.commands.assert_not_called()
        self.assertFalse(self.connection.probe(TWO)['ready'])
        self.endpoints['operate']['serial'] = TWO
        self.assertFalse(self.connection.probe()['ready'])
        self.compatible.return_value = False
        with self.assertRaisesRegex(RuntimeError,'不匹配'):
            self.connection.connect(active=True)
        self.grab.assert_not_called()

    def test_only_foreground_game_can_be_read_even_on_retry(self):
        self.focused.return_value = False
        self.assertFalse(self.connection.probe()['ready'])
        self.grab.assert_not_called()
        self.focused.side_effect = [True, False]
        self.grab.return_value = b''
        self.assertFalse(self.connection.probe()['ready'])
        self.grab.assert_called_once()

    def test_bad_resolution_and_cancellation_block_input(self):
        self.grab.return_value = cv2.imencode('.png', np.zeros((120,160,3), np.uint8))[1].tobytes()
        self.assertIn('160×120', self.connection.probe()['advice'])
        self.cancelled.return_value = True
        with self.assertRaisesRegex(RuntimeError,'已取消'):
            self.connection.connect(active=True)
        self.adb.assert_not_called()

    def test_default_read_only_and_no_ai_fallback(self):
        dev, cfg = self.connection.connect('localhost:16384')
        self.assertEqual((dev.expected, dev.support, dev.ds_quest), (cfg, 3, None))
        self.assertEqual((device.SERIAL, bridge._SERIAL), (ONE, ONE))
        with self.assertRaisesRegex(RuntimeError,'只读'):
            dev.run('shell','input','tap',123,456)
        self.adb.assert_not_called()
        self.assertEqual(dev.snap()[1].shape, (720,1280,3))

    def test_batch_read_only_checks_foreground_before_each_fast_frame(self):
        dev,_=self.connection.connect(active=True)
        dev.batch_formation=True
        good=b'mCurrentFocus=Window com.bilibili.fatego/Activity'
        dev._quick_read=Mock(side_effect=[good,self.png,b'mCurrentFocus=Window other'])
        self.assertEqual(dev.snap()[1].shape,(720,1280,3))
        with self.assertRaisesRegex(RuntimeError,'前台'):dev.peek()
        self.assertEqual(dev._quick_read.call_count,3)
        device.SERIAL=TWO
        with self.assertRaisesRegex(RuntimeError,'变更'):dev.peek()
        self.assertEqual(dev._quick_read.call_count,3)

    def test_active_tests_recheck_device_and_bbc_before_each_input(self):
        dev, _ = self.connection.connect(active=True)
        dev.run('shell','input','tap',123,456)
        self.assertEqual(self.adb.call_args.args[0][-5:], ['shell','input','tap','123','456'])
        self.adb.reset_mock()
        self.state['device_running'] = True
        with self.assertRaisesRegex(RuntimeError,'执行任务'):
            dev.run('shell','input','tap',123,456)
        device.SERIAL = TWO
        with self.assertRaisesRegex(RuntimeError,'设备已变更'):
            dev.run('shell','input','tap',123,456)
        self.adb.assert_not_called()
