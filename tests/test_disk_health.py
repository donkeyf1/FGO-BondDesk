"""本地卷与诊断图留存。只读取合成空间统计，在独立临时目录内检查清理名单。"""
import base64
import io
import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch
import zipfile

import numpy as np

import disk_health
import diagnostics as dg


@skipUnless(os.name=='nt','Windows 本地盘符')
class Volumes(TestCase):
    def setUp(self):
        self.enterContext(patch.object(dg.dc,'ROOT',Path('D:/workspace')))
        self.enterContext(patch.object(dg.dc,'USER',Path('C:/private')))
        self.paths=self.enterContext(patch.object(dg.dc,'path',side_effect=lambda k:
            Path('d:/tools/BBC' if k=='bbc' else 'E:/emulator/adb.exe')))
        self.type=self.enterContext(patch('ctypes.windll.kernel32.GetDriveTypeW',return_value=3))
        self.usage=self.enterContext(patch('disk_health.shutil.disk_usage'))

    def test_warning_once_per_local_volume(self):
        self.usage.side_effect=lambda root:SimpleNamespace(free=(2047 if root[0]=='D' else 2048)*1024**2)
        notes=disk_health.warnings()
        self.assertEqual(len(notes),1)
        self.assertEqual(self.usage.call_count,3)
        for token in ('D:', '手帐', 'BBC', '2 GiB'):
            self.assertIn(token,notes[0])
        self.assertNotIn('workspace',notes[0])

    def test_unavailable_disk_or_network_cannot_block_running(self):
        self.type.side_effect=lambda root:4 if root[0]=='C' else 3
        self.paths.side_effect=[Path('//server/share/secret'),ValueError('bad path')]
        self.usage.side_effect=PermissionError()
        self.assertEqual(disk_health.warnings(),[])
        self.usage.assert_called_once_with('D:\\')


class ImageQuota(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(dg.dc,'USER',self.root))
        self.enterContext(patch.object(dg,'_environment',return_value={}))
        self.addCleanup(dg.finish,False)
        self.img=np.zeros((720,1280,3),np.uint8)
        self.plan={'steps':[{'start':1,'end':6}]}
        dg.start('auto',self.plan,1,6)

    def test_same_pixels_share_file_but_records_keep_order_and_marks(self):
        dg.ds_begin('结算回关')
        dg.recognition(self.img,'confirm','PNG')
        first=dg.incident('操作前',self.img)
        dg.operation(('shell','input','tap',420,631),True,.1)
        dg.recognition(self.img.copy(),'confirm','PNG')
        second=dg.incident('仍未变化',self.img)
        self.assertTrue(first)
        self.assertEqual(first,second)
        self.assertEqual(len(dg._photos()),1)
        dg.finish(True)
        meta=dg.api('diag-info',{})
        archive=dg.api('diag-export',dict(attach=True,image=meta['image'],revision=meta['revision']))
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(archive['content']))) as z:
            self.assertEqual(z.namelist().count(first),1)
            case=json.loads(z.read('ds-recoveries.json'))[0]
            op=next(e for e in case['events'] if e['event']=='手帐操作')
            self.assertEqual((op['beforeImage'],op['afterImage']),(first,first))
            self.assertEqual(case['outcome'],'paused')

    def test_removed_file_is_not_reused_after_cleanup(self):
        first=dg.incident('第一帧',self.img)
        dg.api('diag-set',dict(enabled=False))
        self.assertFalse((dg._dir()/first).exists())
        self.assertIsNone(dg.incident('已关闭',self.img))
        dg.api('diag-set',dict(enabled=True))
        new=dg.incident('复查',self.img)
        self.assertNotEqual(first,new)
        self.assertTrue((dg._dir()/new).exists())

    def test_count_trim_keeps_error_and_recovery_before_unmarked_stall(self):
        dg.recognition(self.img,'confirm','PNG')
        dg.error('run',RuntimeError('模拟编队异常'))
        error=dg._files(dg._PHOTO)[0]
        dg.recognition(self.img+40,'confirm','PNG')
        dg.stall('停顿',15)
        self.assertEqual(len(dg._files(dg._PHOTO)),2)
        with patch.object(dg,'_PICTURE_COUNT',2):
            latest=dg.incident('模型恢复',self.img+50)
            state=dg.api('diag-info',{})
            self.assertEqual(state['photos'],2)
            self.assertEqual(state['maxPictures'],2)
            self.assertTrue(error.is_file())
            self.assertTrue((dg._dir()/latest).is_file())

    def test_size_trim_never_touches_external_or_linked_files(self):
        folder=dg._dir()
        fn=time.strftime('game-%Y%m%d-090000-')
        extra=folder/'account.png'
        extra.write_bytes(b'outside')
        linked=folder/(fn+'ffffaaaa.png')
        try:
            linked.hardlink_to(extra)
        except PermissionError:
            # MSIX 隔离运行器不允许创建硬链接。只模拟该文件的链接数。
            linked.write_bytes(b'outside')
            stat=Path.stat
            def metadata(path,*args,**kwargs):
                result=stat(path,*args,**kwargs)
                return os.stat_result((*result[:3],2,*result[4:])) if path==linked else result
            self.enterContext(patch.object(Path,'stat',metadata))
        other=self.root/(fn+'ffffffff.png')
        other.write_bytes(b'outside')
        dg._write('报错',frames=[dict(file='../'+other.name)])
        for i in range(3):
            (folder/(fn+str(i)*8+'.png')).write_bytes(b'0'*512)
        with patch.object(dg,'_PICTURE_BYTES',1024):
            dg.cleanup()
            state=dg.api('diag-info',{})
            self.assertLessEqual(state['pictureBytes'],1024)
            self.assertGreater(state['pictureBytes'],0)
        self.assertTrue(linked.is_file())
        self.assertTrue(extra.is_file())
        self.assertTrue(other.is_file())
