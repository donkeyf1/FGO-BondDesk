"""Offline only. Neither a real controller nor an adb server is used."""
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import cv2
import numpy as np

import bbc_assist
import bridge
import components
import deskcfg as dc
import device
import emulators as em
import engine
import frameio as io
import navigation

IP='127.0.0.1:16384'
ALIAS='localhost:16384'
TWO='127.0.0.1:16416'
IMAGE=np.full((720,1280,3),[8,22,211],np.uint8)
IMAGE[10,10]=[0,10,13]
PNG=cv2.imencode('.png',IMAGE)[1].tobytes()
RAW=struct.pack('<4I',1280,720,1,0)+cv2.cvtColor(IMAGE,cv2.COLOR_BGR2RGBA).tobytes()
STATUS=dict(ready=True,device_available=True,device_running=False,popup_queue_size=0)
LIVE=dict(snapshot=dict(kind='Android',serial=IP),operate=dict(kind='ADB',serial=ALIAS))

class LocalReads(TestCase):
    def setUp(self):
        self.reader=io.LocalReader()
        # 打包后的用例在 PYZ 内，__file__ 无实体。使用临时占位文件，命令均由 Mock 接管。
        self.adb=Path(self.enterContext(TemporaryDirectory())).resolve()/'adb.exe'
        self.adb.touch()
        self.boot=b'842eb5a1-ffff-ffff-ffff-ffffffffffff\n'
        self.exe=self.enterContext(patch.object(io,'adb_read',return_value=self.boot))
        self.local=self.enterContext(patch.object(io,'_local_read',side_effect=[self.boot,RAW,PNG]))
        self.enterContext(patch.dict(io.os.environ,{},clear=True))

    def test_same_instance_and_read_only_commands(self):
        self.assertIsNone(self.reader.read(self.adb,IP,('shell','input','tap',1,2)))
        self.local.assert_not_called()
        self.assertIs(self.reader.read(self.adb,IP,io.COMMANDS['RAW']),RAW)
        self.assertIsNone(self.reader.read(self.adb,TWO,io.COMMANDS['PNG']))
        self.assertIs(self.reader.read(self.adb,IP,io.COMMANDS['PNG']),PNG)
        self.assertEqual(self.local.call_count,3)
        self.exe.assert_called_once()

    def test_mismatch_or_custom_service_never_uses_direct_frames(self):
        self.exe.return_value=b'642eb5a1-ffff-ffff-ffff-ffffffffffff'
        self.assertIsNone(self.reader.read(self.adb,IP,io.FOCUS))
        self.assertIsNone(self.reader.read(self.adb,IP,io.COMMANDS['RAW']))
        self.local.assert_called_once()
        with patch.dict(io.os.environ,{'ANDROID_ADB_SERVER_PORT':'5038'}):
            self.assertIsNone(io.LocalReader().read(self.adb,IP,io.FOCUS))
        self.assertIsNone(io.LocalReader().read(self.adb,'10.0.0.1:5555',io.FOCUS))
        self.local.assert_called_once()

    def test_read_interruption_falls_back_and_does_not_retry_direct(self):
        d=device.Device(Mock(),lambda:False)
        self.local.side_effect=[self.boot,TimeoutError()]
        self.exe.side_effect=[PNG,self.boot,PNG,PNG]
        self.assertIs(d._screen_data(self.adb,IP,io.COMMANDS['PNG']),PNG)
        self.local.assert_not_called()
        d.batch_formation=True
        for _ in range(2):
            self.assertIs(d._screen_data(self.adb,IP,io.COMMANDS['PNG']),PNG)
        self.assertEqual(self.local.call_count,2)
        self.assertEqual(self.exe.call_count,4)


class Frames(TestCase):
    def setUp(self):
        stub=patch.object(io.time,'sleep')
        stub.start()
        self.addCleanup(stub.stop)

    def test_picks_measured_fast_route_without_extra_reads(self):
        read=Mock(side_effect=[PNG,RAW,RAW])
        grab=io.Capture(read)
        with patch.object(io.time,'perf_counter',side_effect=[0,.65,1,1.35,2,2.38]):
            grab.get()
            grab.get(peek=True)
            encoded,image=grab.get()
        self.assertEqual([c.args for c in read.call_args_list],[io.COMMANDS[k] for k in ('PNG','RAW','RAW')])
        self.assertTrue(np.array_equal(io.decode(encoded),IMAGE))
        self.assertTrue(np.array_equal(image,IMAGE))

    def test_raw_latency_and_failure_do_not_force_fast_path(self):
        read=Mock(side_effect=[PNG,RAW,PNG,b'',PNG,PNG])
        grab=io.Capture(read)
        with patch.object(io.time,'perf_counter',side_effect=[0,.2,1,1.4,2,2.24]):
            grab.get()
            grab.get(peek=True)
            self.assertEqual(grab.get()[0],PNG)
        self.assertEqual(grab.get(peek=True)[0],PNG)
        self.assertFalse(grab.fast)
        self.assertEqual(grab.get()[0],PNG)
        self.assertEqual(grab.preferred,'PNG')

    def test_empty_then_png(self):
        read=Mock(side_effect=[b'',PNG])
        grab=io.Capture(read)
        self.assertEqual(grab.get()[0],PNG)
        self.assertEqual(grab.attempts[0].count,0)
        self.assertEqual([x.args for x in read.call_args_list],[io.COMMANDS['PNG']]*2)

    def test_empty_then_raw_roundtrip_and_sticky(self):
        read=Mock(side_effect=[b'',b'',RAW,RAW])
        grab=io.Capture(read)
        encoded,frame=grab.get()
        self.assertTrue(np.array_equal(frame,IMAGE))
        self.assertTrue(np.array_equal(io.decode(encoded),IMAGE))
        self.assertEqual(grab.preferred,'RAW')
        self.assertIsNone(grab.get(peek=True)[0])
        self.assertEqual(read.call_count,4)

    def test_raw_12_header_and_bgra(self):
        for fmt,order in [(1,cv2.COLOR_BGR2RGBA),(2,cv2.COLOR_BGR2RGBA),(5,cv2.COLOR_BGR2BGRA)]:
            raw=struct.pack('<III',1280,720,fmt)+cv2.cvtColor(IMAGE,order).tobytes()
            self.assertTrue(np.array_equal(io.parse('RAW',raw)[1],IMAGE))

    def test_timeout_invalid_and_shell_crlf(self):
        shell=PNG.replace(b'\n',b'\r\n')
        read=Mock(side_effect=[subprocess.TimeoutExpired('private',4),PNG[:-8],RAW[:-1],shell,shell])
        grab=io.Capture(read)
        self.assertEqual(grab.get()[0],PNG)
        self.assertEqual(grab.preferred,'Shell PNG')
        self.assertEqual(grab.get()[0],PNG)
        self.assertEqual(read.call_args.args,('shell','screencap','-p'))

    def test_disconnected_chinese_and_no_raw_error(self):
        grab=io.Capture(Mock(side_effect=subprocess.CalledProcessError(1,'private')))
        with self.assertRaises(io.CaptureError) as err:grab.get()
        self.assertEqual(len(err.exception.attempts),4)
        self.assertIn('ADB 调用失败',str(err.exception))
        self.assertNotIn('private',str(err.exception))

    def test_no_decoder_on_empty_and_no_taps(self):
        with patch.object(io,'adb_read',return_value=b'') as adb,patch.object(cv2,'imdecode') as decode:
            dev=device.Device(Mock(),lambda:False)
            with self.assertRaisesRegex(io.CaptureError,'0 字节 返回为空'):dev.snap()
            decode.assert_not_called()
            self.assertEqual(adb.call_count,4)
            self.assertTrue(all(c.args[2:] in io.COMMANDS.values() for c in adb.call_args_list))

    def test_wrong_orientation_stops_immediately(self):
        read=Mock(return_value=cv2.imencode('.png',IMAGE.transpose(1,0,2))[1].tobytes())
        with self.assertRaisesRegex(io.CaptureError,'720×1280'):io.Capture(read).get()
        read.assert_called_once()

    def test_cancellation_during_read(self):
        read=Mock(return_value=b'')
        grab=io.Capture(read,lambda:bool(read.call_count))
        with self.assertRaisesRegex(RuntimeError,'停止截图'):grab.get()
        read.assert_called_once()

    def test_recovery_still_classifies_and_logs_once(self):
        log=Mock()
        with patch.object(io,'adb_read',side_effect=[b'',PNG,b'',PNG]),patch.object(device,'classify',return_value='confirm'):
            dev=device.Device(log,lambda:False)
            self.assertEqual(dev.snap()[2],'confirm')
            self.assertEqual(dev.snap()[2],'confirm')
        log.assert_called_once()

    def test_broken_image_explains_problem_without_path(self):
        with TemporaryDirectory() as folder:
            p=Path(folder)/'助战选择界面标记.png'
            for data,reason in [(b'','为空'),(b'private','损坏')]:
                p.write_bytes(data)
                with self.assertRaisesRegex(io.TemplateError,reason) as result:navigation.image(p)
                self.assertNotIn(folder,str(result.exception))
            p.write_bytes(PNG)
            self.assertTrue(np.array_equal(navigation.image(p),IMAGE))

class Endpoints(TestCase):
    def test_localhost_is_preserved_for_adb(self):
        d=em.Devices('adb',lambda _:ALIAS+' device\n',lambda:[],lambda _:{})
        self.assertEqual(d.verify(LIVE,IP),IP)
        self.assertEqual(d.transport(IP),ALIAS)
        self.assertEqual(em.online(IP+' device\n'+ALIAS+' device\n')[IP],IP)

    def test_legacy_alias_in_two_instances(self):
        cfg=dict(snapshotDevice=['normal',"{'host': 'localhost', 'port': 16384}"],operateDevice=['normal',IP])
        d=em.Devices('adb',lambda _:ALIAS+' device\n'+TWO+' device\n',lambda:[],lambda _:{})
        with patch.object(dc,'valid',return_value=True),patch.object(dc,'mumu_tools',return_value=[]), \
             patch.object(dc,'devices',return_value=d),patch.object(dc,'focused',return_value=True) as fg, \
             patch.object(bridge,'_request',side_effect=[RuntimeError('未能完成 bond_devices'),dict(config=cfg)]):
            self.assertEqual(dc.detect()['serial'],IP)
            fg.assert_called_once_with(ALIAS)

    def test_no_fallback_when_bbc_times_out(self):
        with patch.object(dc,'valid',return_value=True),patch.object(dc,'mumu_tools',return_value=[]), \
             patch.object(dc,'devices'),patch.object(bridge,'_request',side_effect=RuntimeError('超时')):
            self.assertFalse(dc.detect()['serial'])

    def test_reject_nonlocal_and_malformed(self):
        for s in ["{'host':'10.0.0.5','port':16384}",'{"host":"localhost","port":65536}',
                  "{'host':'localhost','port':None}",'{"host":"127.0.0.1:16384","port":3333}']:
            self.assertFalse(em.address(s))

    def test_disconnected_port_dropped_after_reconnect(self):
        read=Mock(side_effect=[IP+' device\n','OK',TWO+' device\n'])
        d=em.Devices('adb',read,lambda:[],lambda _:{},True)
        with self.assertRaises(RuntimeError):d.verify(dict(LIVE,operate=dict(kind='Android',serial=TWO)))

class Diagnostics(TestCase):
    def check(self,frames,live=LIVE,focused=True,broken=False):
        info=dict(items={k:dict(ok=True) for k in ('resources','bbc','adb')},bbcVersion='3.96',comm='新版接口',ocr=False)
        d=em.Devices('adb',lambda _:ALIAS+' device\n',lambda:[],lambda _:{})
        replies={'get_status':STATUS,'bond_compat':{},'bond_devices':live}
        with patch.object(dc,'status',return_value=info),patch.object(dc,'devices',return_value=d), \
             patch.object(dc,'focused',side_effect=focused if callable(focused) else lambda s:focused),patch.object(bridge,'bbc_idle',return_value={}), \
             patch.object(bridge,'_request',side_effect=lambda k:replies[k]),patch.object(bbc_assist,'compatible',return_value=True), \
             patch.object(components,'verify_images',side_effect=io.TemplateError('模板为空') if broken else None), \
             patch.object(engine,'validate'),patch.object(io.time,'sleep'),patch.object(io,'adb_read',side_effect=frames) as read:
            result=dc.diagnose()
        for key in [IP,ALIAS,TWO,'private','OpenCV','adb.exe']:
            self.assertNotIn(key,result['report'])
        return result,read

    def test_screenshot_resolution_not_adb_wm_size(self):
        wrong=cv2.imencode('.png',np.zeros((1080,1920,3),np.uint8))[1].tobytes()
        result,_=self.check([wrong])
        self.assertFalse(result['ok'])
        self.assertIn('1920×1080',result['note'])
        self.assertIn('画面尺寸',result['report'])

    def test_real_capture_is_required(self):
        result,_=self.check([b'']*4)
        self.assertFalse(result['ok'])
        self.assertIn('手帐取图失败',result['report'])
        self.assertIn('0 字节',result['report'])

    def test_recovered_report(self):
        result,read=self.check([b'private',b'',RAW])
        self.assertTrue(result['ok'])
        self.assertIn('1280×720 通过',result['report'])
        self.assertIn('RAW',result['report'])
        self.assertEqual(read.call_args.args[1],ALIAS)

    def test_no_capture_on_other_app(self):
        result,read=self.check([],focused=False)
        read.assert_not_called()
        self.assertFalse(result['ok'])

    def test_no_capture_on_wrong_instance(self):
        result,read=self.check([],live=dict(LIVE,operate=dict(kind='Android',serial=TWO)))
        read.assert_not_called()
        self.assertFalse(result['ok'])

    def test_stop_retry_if_game_left_foreground(self):
        result,read=self.check([b''],focused=Mock(side_effect=[True,False]))
        read.assert_called_once()
        self.assertFalse(result['ok'])
        self.assertIn('离开前台',result['note'])

    def test_bad_template_blocks_ready(self):
        result,_=self.check([PNG],broken=True)
        self.assertFalse(result['ok'])
        self.assertIn('模板为空',result['note'])
