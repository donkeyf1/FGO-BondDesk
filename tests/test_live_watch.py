"""隔离模拟主程序的诊断目录，不连接游戏或读取用户记录。"""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import numpy as np

import diagnostics as dg
import live_watch as watch


def png(h=720,w=1280):
    return cv2.imencode('.png',np.zeros((h,w,3),np.uint8))[1].tobytes()


class WatchImages(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(tempfile.TemporaryDirectory())
        base=Path(folder)
        self.enterContext(patch.object(dg.dc,'USER',base))
        self.enterContext(patch.object(dg,'_environment',return_value={}))
        self.root=base/'diagnostics'
        self.root.mkdir()
        self.png=png()
        self.path=self.root/'game-20270102-000000-0fedcba0.png'
        self.path.write_bytes(self.png)
        self.detail=self.root/'view-20270102-000000-12345678.png'
        self.detail.write_bytes(png(608,1165))
        self.event=dict(event='任务暂停',time='2027-01-02T00:00:01.001',task='12345678',
                        frames=[dict(file=self.path.name,page='ce',ageMs=320)],detailImage=self.detail.name)
        self.addCleanup(dg.finish,False)

    def test_original_and_overlay(self):
        self.event['frames'][0]['marks']=[dict(seq=42,xy=[101,200,600,300],sent=True),
                                           dict(seq=43,xy=[700,60],sent=False)]
        images,missing=watch.collect(self.event)
        self.assertEqual(0,missing)
        self.assertEqual(len(images),3)
        self.assertEqual(self.png,images[0][1])
        self.assertEqual(self.detail.read_bytes(),images[2][1])
        self.assertIn('320',images[0][0])
        self.assertIn('操作标注',images[1][0])
        marked=cv2.imdecode(np.frombuffer(images[1][1],np.uint8),1)
        self.assertTrue(marked[240:260,320:390].any())
        self.assertTrue(marked[50:70,717:738].any())
        self.assertEqual(self.path.read_bytes(),self.png)

    def test_generated_incidents_roundtrip(self):
        image=np.zeros((720,1280,3),np.uint8)
        dg.start('auto',dict(steps=[dict(start=1,end=3)]),1,3)
        dg.recognition(image,'ce','PNG')
        dg.operation(('shell','input','tap',150,175),True,.1)
        dg.stall('测试卡顿',20)
        dg.incident('恢复尝试',image)
        dg.error('run',RuntimeError('测试失败'))
        dg.finish(True)
        rows=[json.loads(line) for p in self.root.glob('events-*.jsonl') for line in p.read_bytes().splitlines()]
        events={e['event']:watch.collect(e) for e in rows}
        for name,n in [('卡顿',2),('异常恢复',3),('报错',2),('任务暂停',1)]:
            images,missing=events[name]
            self.assertEqual(0,missing,name)
            self.assertEqual(n,len(images),name)
        self.assertEqual(watch.collect(dict(event='任务暂停',screenshot=True,frames=[])),([],0))

    def test_opt_out_and_missing(self):
        (self.root/'no-frame').touch()
        pics,missing=watch.collect(self.event)
        self.assertEqual([t for t,b in pics],['主程序 · 局部图'])
        self.assertEqual(1,missing)
        (self.root/'no-detail').touch()
        self.assertEqual(([],2),watch.collect(self.event))
        (self.root/'no-frame').unlink()
        self.path.unlink()
        self.assertEqual(([],2),watch.collect(self.event))

    def test_reject_invalid_files_and_mismatched_task(self):
        self.event.pop('detailImage')
        for bad in [b'not png',self.png+b'private-data',png(320,40),b'\0'*(dg._PHOTO_MAX+1),self.png[:-7]]:
            self.path.write_bytes(bad)
            self.assertEqual(watch.collect(self.event),([],1))
        self.path.write_bytes(self.png)
        previous=dict(self.event,time='2027-01-01T12:00:00')
        self.assertEqual(watch.collect(previous),([],1))
        self.event.update(detailImage=self.detail.name,task='87654321')
        self.assertEqual(1,watch.collect(self.event)[1])
        self.assertEqual(([],0),watch.collect(dict(self.event,event='手帐操作')))

    def test_does_not_follow_links(self):
        self.event.pop('detailImage')
        # 沙盒与部分 Windows 用户没有创建链接的权限，模拟相应文件属性。
        with patch.object(Path,'is_junction',return_value=True):
            self.assertEqual(watch.collect(self.event),([],1))
        real=Path.lstat
        for count,flags in [(2,0),(1,watch.stat.FILE_ATTRIBUTE_REPARSE_POINT)]:
            linked=SimpleNamespace(st_mode=self.path.stat().st_mode,st_nlink=count,st_file_attributes=flags)
            with patch.object(Path,'lstat',lambda p:linked if p==self.path else real(p)):
                self.assertEqual(watch.collect(self.event),([],1))

    def test_untrusted_input(self):
        self.event.pop('detailImage')
        for name in ([],None,str(self.path),'../'+self.path.name,'..\\'+self.path.name,'account.json',
                     self.path.name+' ',self.path.name+':stream',self.detail.name):
            e=dict(self.event,frames=[{'file':name}])
            self.assertEqual(([],1),watch.collect(e))
        self.event['frames'][0].update(page='private-data',ageMs='private-data',
                                       marks=[dict(seq='private-data',xy=[5,5]),dict(seq=1,xy=[1280,719])])
        pics,missing=watch.collect(self.event)
        self.assertEqual((1,0),(len(pics),missing))
        self.assertNotIn('private-data',pics[0][0])
        self.assertEqual(watch.collect(dict(self.event,time=None)),([],1))
