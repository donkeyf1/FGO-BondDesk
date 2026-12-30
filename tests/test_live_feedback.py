"""反馈从实测入口到历史压缩包，全用合成帧、临时目录和模拟时钟。"""
from pathlib import Path
import json
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import zipfile
import cv2
import numpy as np

import live_feedback as fb
import live_journal as journal
import live_tasks


def pixel(i):
    return np.full((72,128,3),i%256,np.uint8)


def png(i):
    return cv2.imencode('.png',pixel(i))[1].tobytes()


class Feedback(TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(fb.deskcfg,'USER',self.home))
        self.enterContext(patch.object(fb,'_build',return_value='fixture'))
        self.enterContext(patch.object(fb,'_NO_SPACE',0))
        self.notices=[]
        self.a=fb.Archive(self.notices.append)
        self.a.begin(1,'检查 · 测试','compare')
        self.dest=self.home/'测试反馈.zip'

    def read(self,archive=None,attach=True):
        (archive or self.a).export(self.dest,self.a.session,attach)
        with zipfile.ZipFile(self.dest) as z:
            self.assertIsNone(z.testzip())
            self.files=set(z.namelist())
            self.rows=[json.loads(s) for s in z.read('操作时间线.jsonl').splitlines()]
            self.issues=[json.loads(s) for s in z.read('异常索引.jsonl').splitlines()]
            self.html=z.read('打开测试报告.html').decode()
            self.text=z.read('实机测试记录.txt').decode('utf-8-sig')
            self.pics={f:z.read(f) for f in self.files if f.endswith('.png')}
            for item in self.rows:
                if item.get('file'):self.assertIn(item['file'],self.pics)

    def push(self,i):
        self.a.frame((png(i),pixel(i),'sv'),i,'PNG',.1)

    def test_no_24_limit_restart_switch_recovery(self):
        for i in range(1,54):
            self.push(i)
            if i==2:self.a.incident('操作异常','转移取消')
        self.a.finish('换装失败',True)
        self.a.begin(2,'下一项','page')
        self.push(80)
        self.a.finish('通过')
        other=fb.Archive()
        self.assertIn(self.a.session,fb.sessions())
        self.assertEqual('下一项',fb.last_module(self.a.session))
        self.read(other)
        self.assertEqual(len(self.pics),54)
        self.assertEqual([self.pics[i['file']] for i in self.issues],[png(2),png(53)])
        self.assertIn('转移取消',self.html)
        self.assertIn('查看现场',self.html)
        self.assertTrue(all(e['task']==1 for e in self.issues))

    def test_only_text_without_attachments(self):
        self.push(20)
        self.a.preview(png(22))
        self.a.finish('触发',True)
        self.read(attach=False)
        self.assertFalse(self.pics)
        self.assertFalse(any('preview' in e or 'file' in e for e in self.rows))
        self.assertNotIn('frames/',self.html)
        self.assertIn('触发',self.text)

    def test_indicator_and_no_picture_do_not_borrow_old_job(self):
        self.push(15)
        self.a.finish('完成')
        self.a.begin(2,'取图','page',False)
        self.push(32)
        self.a.preview(png(33))
        self.a.finish('未识别',True)
        self.read()
        self.assertEqual(list(self.pics.values()),[png(15)])
        self.assertNotIn('file',self.issues[-1])
        self.assertIn('关闭画面',self.issues[-1]['message'])

    def test_trace_marks_and_original_both_survive(self):
        trace=journal.Trace(self.a.log,lambda frame:self.a.preview(live_tasks.encode(frame[1])),self.a)
        trace.frame((None,pixel(42),'sv'),'RAW',.2)
        trace.before_input(('shell','input','swipe',12,65,110,5,400))
        self.a.finish('滑动失败',True)
        self.read()
        self.assertEqual(2,len(self.pics))
        action=next(x for x in self.rows if x.get('coordinates'))
        self.assertEqual(action['coordinates'],[12,65,110,5,400])
        self.assertEqual(action['file'],self.issues[-1]['file'])
        self.assertNotEqual(action['file'],self.issues[-1]['preview'])
        self.assertTrue((cv2.imdecode(np.frombuffer(self.pics[action['file']],np.uint8),1)==42).all())

    def test_latest_fault_if_killed_and_incomplete_log(self):
        self.push(18)
        with (self.a.folder/'events.jsonl').open('ab') as f:f.write(b'{"part')
        other=fb.Archive()
        self.read(other)
        self.assertEqual(self.pics[self.issues[-1]['file']],png(18))
        self.assertEqual(self.issues[-1]['incident'],'缺少结束记录')
        self.assertIn('日志不完整',self.html)

    def test_stalls_waits_and_dedup(self):
        now=self.a.started
        self.push(1)
        with patch.object(fb.time,'monotonic',return_value=now+19):
            self.a.tick()
            self.a.tick()
            self.push(1)
            self.a.pause(True)
        with patch.object(fb.time,'monotonic',return_value=now+60):self.a.tick()
        self.a.pause(False)
        self.a.finish('完成')
        self.a.incident('手动标记','留存')
        self.read()
        self.assertEqual([i['incident'] for i in self.issues],['等待超时','页面停留','手动标记'])
        self.assertEqual(len(self.pics),1)

    def test_missing_png_never_falls_back_to_different_frame(self):
        self.push(3)
        self.a.preview(png(111))
        with patch.object(fb,'_NO_SPACE',10**25):
            self.a.storage_check=0
            self.push(4)
        self.a.finish('写图失败',True)
        self.read()
        self.assertTrue(self.notices)
        self.assertNotIn('file',self.issues[-1])
        self.assertNotIn('preview',self.issues[-1])
        self.assertTrue(any(e.get('missing') for e in self.rows))

    def test_tampered_attachment_and_path(self):
        self.push(37)
        (self.a.folder/self.a.last_file).write_bytes(png(88))
        self.a.finish('截图失败',True)
        with (self.a.folder/'events.jsonl').open('a',encoding='utf-8') as f:
            f.write(json.dumps(dict(task=1,seq=66,file='../elsewhere.png',API_KEY='dummy'))+'\n')
        self.read()
        self.assertFalse(self.pics)
        self.assertNotIn('elsewhere',self.html)
        self.assertNotIn('API_KEY',str(self.rows))
        self.assertIn('缺失',self.html)
        with self.assertRaises(ValueError):self.a.export(self.dest,'../secrets',True)

    def test_earlier_watch_incident_attached_before_replay_limit(self):
        events=[dict(task='unrelated',event='卡顿'),dict(task='recent',event='报错',message='识别失败')]
        events.extend([dict(task='recent',event='步骤',message='读取') for _ in range(510)])
        import live_watch
        with patch.object(journal.Tail,'update',return_value=events),patch.object(
                live_watch,'collect',return_value=([('主程序 · 原图',png(12))],0)) as collect:
            journal.local('recent',self.a.log,lambda:False,evidence=self.a)
        collect.assert_called_once_with(events[1])
        self.a.finish('结束')
        self.read()
        self.assertEqual(self.pics[self.issues[0]['file']],png(12))

    def test_private_data_suppression(self):
        self.a.detail(dict(mode='compare',key='rawPassword',bbcReady=True,token='rawSecret',team=[
            dict(ce='晚餐',id=51,login='hostprivate')]))
        self.a.log(r'异常位置 · C:\Users\anonymous\folder\app.py · sk-012345abcdef')
        self.a.log('Bearer myprivatevalue')
        self.a.finish('测试失败',True)
        self.read()
        for text in ('anonymous','rawPassword','hostprivate','rawSecret','sk-012345','myprivatevalue'):
            self.assertNotIn(text,self.html+str(self.rows)+self.text)
        self.assertIn('bbcReady',self.text)
        self.assertIn('晚餐',self.text)

    def test_selected_preview_stays_linked_after_newer_frames(self):
        self.push(1)
        raw=self.a.preview(png(1))
        marked=self.a.preview(png(88))
        for n in range(2,31):self.push(n)
        self.a.incident('手动标记','旧原图',raw)
        self.a.incident('手动标记','旧标注',marked)
        self.a.finish('完成')
        self.read()
        self.assertEqual([i['frame'] for i in self.issues],[1,1])
        self.assertEqual([self.pics[i['file']] for i in self.issues],[png(1),png(88)])

    def test_no_stale_image_on_watch_stop(self):
        self.a.external('手帐任务中断','报错',[('手帐现场',png(5))])
        self.a.finish('结束观察',stopped=True)
        self.read()
        self.assertIn('file',self.issues[0])
        self.assertNotIn('file',self.issues[1])

    def test_stall_still_detected_without_images(self):
        self.a.finish('完成')
        self.a.begin(2,'测试','monitor',False)
        self.push(4)
        self.a.stationary-=15
        self.push(5)
        self.a.finish('完成')
        self.read()
        self.assertEqual(self.issues[0]['incident'],'页面停留')
        self.assertEqual(self.issues[0]['frame'],5)
        self.assertFalse(self.pics)
        self.assertFalse(any(e.get('missing') for e in self.rows))

    def test_identical_failure_on_new_frame_not_suppressed(self):
        for n in (1,2):
            self.a.frame((None,pixel(1),'ce'),n,'PNG',.1)
            self.a.incident('异常','相同内容')
        self.a.finish('完成')
        self.read()
        self.assertEqual([e['frame'] for e in self.issues],[1,2])
        self.assertEqual(len(self.pics),1)

    def test_confirmation_requires_both_fixed_anchors_even_with_bright_auto_button(self):
        import device
        frame=np.zeros((720,1280,3),np.uint8)
        def draw(x,y,tpl):
            h,w=tpl.shape[:2]
            frame[y:y+h*2,x:x+w*2]=cv2.resize(tpl,(w*2,h*2),interpolation=cv2.INTER_NEAREST)
        anchors=device.anchors()['confirm']
        for a in anchors:draw(*a)
        self.assertEqual(device.classify(frame),'confirm')
        x,y,tpl=next(t for t in anchors if t[:2]==(251,655))
        bright=cv2.convertScaleAbs(tpl,alpha=2.0)
        bright[:,:6]=0
        draw(x,y,bright)
        self.assertEqual(device.classify(frame),'confirm')
        for u,v,img in anchors:
            draw(u,v,np.zeros_like(img))
            self.assertNotEqual(device.classify(frame),'confirm')
            draw(u,v,bright if (u,v)==(x,y) else img)

    def test_title_theme_retains_shape_but_cannot_replace_buttons(self):
        import device
        def draw(frame,x,y,t):
            h,w=t.shape[:2]
            frame[y:y+2*h,x:x+2*w]=cv2.resize(t,(2*w,2*h),interpolation=cv2.INTER_NEAREST)
        for page in ('confirm','reward','ce','sv'):
            with self.subTest(page=page):
                frame=np.zeros((720,1280,3),np.uint8)
                for x,y,t in device.anchors()[page]:
                    draw(frame,x,y,t)
                x,y,t=next(v for v in device.anchors()[page] if v[1]==5)
                tint=np.clip(t.astype(np.int16)-[0,18,48],0,255).astype(np.uint8)
                self.assertGreater(cv2.absdiff(tint,t).mean(),12)
                draw(frame,x,y,tint)
                self.assertTrue(device.matches(frame,page))
                draw(frame,x,y,np.flip(tint,axis=1))
                self.assertFalse(device.matches(frame,page))
                draw(frame,x,y,tint)
                frame[170:]=0
                self.assertFalse(device.matches(frame,page))
