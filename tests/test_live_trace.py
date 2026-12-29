"""使用内存帧验证诊断证据和实机任务隔离，全程不调用模拟器。"""
from contextlib import nullcontext
import json
from unittest import TestCase
from unittest.mock import Mock, patch

import cv2
import numpy as np
import diagnostics
import live_connection as con
import live_journal as journal
import live_plan
import live_tasks as tasks


class FeedbackTrace(TestCase):
    def setUp(self):
        self.messages=[]
        self.rec=Mock()
        self.ui=Mock()
        self.trace=journal.Trace(self.messages.append,self.ui,self.rec)
        self.cfg=dict(assistIdx=2,server='CH',master_equip=3,addFriend=0,secret='private')
        self.dev=con.LiveDevice(self.messages.append,lambda:False,'mock',self.cfg,False)
        self.dev.observer=self.trace
        self.link=Mock()
        self.link.connect.return_value=self.dev,self.cfg
        self.session=tasks.Session(self.messages.append,lambda:False,self.ui,Mock(),self.link,self.rec)
        self.frame=np.zeros((720,1280,3),np.uint8)
        self.png=cv2.imencode('.png',self.frame)[1].tobytes()
        self.foreground=self.enterContext(patch.object(con.dc,'focused',return_value=True))
        self.reader=self.enterContext(patch.object(con.frameio,'adb_read',return_value=self.png))
        self.classify=self.enterContext(patch.object(con.device,'classify',return_value='confirm'))
        self.enterContext(patch.object(tasks.engine,'exclusive',side_effect=nullcontext))

    def test_same_page_subsecond_saved_even_when_preview_skipped(self):
        a=(None,self.frame,'ce')
        b=(None,self.frame+2,'ce')
        with patch.object(journal.time,'monotonic',side_effect=[12,12.1]):
            self.trace.frame(a,'RAW',.03)
            self.trace.frame(b,'RAW',.04)
        self.ui.assert_not_called()
        self.assertEqual(self.rec.frame.call_count,2)
        self.assertIs(self.rec.frame.call_args.args[0],b)
        self.assertEqual(self.rec.frame.call_args.args[1:],(2,'RAW',.04))
        for cmd in [('shell','input','tap',32,34),('shell','input','swipe',12,22,600,510,455)]:
            self.trace.before_input(cmd)
            self.rec.input.assert_called_with(2,cmd)
            self.assertTrue(np.any(self.ui.call_args.args[0][1]!=2))
        self.assertFalse(self.frame.any())
        self.assertTrue(np.all(b[1]==2))

    def test_lost_focus_never_appends_other_app(self):
        self.foreground.side_effect=[True,False]
        with self.trace.during():
            self.dev.snap()
            with self.assertRaisesRegex(RuntimeError,'前台'):self.dev.snap()
        self.assertEqual(self.rec.frame.call_count,1)
        self.assertEqual(self.reader.call_count,1)
        self.assertIn('#1',self.rec.incident.call_args.args[1])

    def test_plain_preview_reuses_capture_and_encodes_only_missing_png(self):
        with patch.object(tasks,'encode',wraps=tasks.encode) as encode:
            self.session._show((self.png,self.frame,'confirm'))
            self.assertIs(self.ui.call_args.args[0],self.png)
            encode.assert_not_called()
            for raw in (None,b'raw'):
                self.session._show((raw,self.frame,'confirm'))
                self.assertTrue(self.ui.call_args.args[0].startswith(con.frameio.PNG))
            self.assertEqual(encode.call_count,2)

    def test_annotations_always_use_marked_copy_even_with_raw_png(self):
        trace=journal.Trace(self.messages.append,self.session._show,self.rec)
        original=(self.png,self.frame,'ce')
        trace.frame(original,'PNG',.03)
        self.session._show(original,(130,130))
        trace.before_input(('shell','input','tap',160,220))
        trace.before_input(('shell','input','swipe',110,100,610,400,300))
        self.assertEqual(self.ui.call_count,3)
        for call in self.ui.call_args_list:
            image=cv2.imdecode(np.frombuffer(call.args[0],np.uint8),cv2.IMREAD_COLOR)
            self.assertTrue(image.any())
        self.assertFalse(self.frame.any())
        self.assertIs(self.rec.frame.call_args.args[0],original)
        self.assertIs(trace.last,original)

    def test_capture_failure_no_fabricated_image(self):
        self.reader.return_value=b''
        with patch.object(con.frameio.time,'sleep'),self.assertRaises(con.frameio.CaptureError):
            self.dev.snap()
        self.rec.frame.assert_not_called()
        self.assertEqual(self.rec.incident.call_args.args[0],'取帧中断')
        self.assertIn('尚未取得',self.rec.incident.call_args.args[1])
        attempts=self.rec.detail.call_args.args[0]['attempts']
        self.assertEqual(len(attempts),4)
        self.assertIn('RAW 0 字节',attempts[2])

    def test_classification_error_still_has_original_page(self):
        self.classify.side_effect=RuntimeError('分类失败')
        with self.assertRaisesRegex(RuntimeError,'分类失败'):self.dev.snap()
        frame,i,mode,time=self.rec.frame.call_args.args
        self.assertEqual((frame[0],frame[2],i,mode),(self.png,None,1,'PNG'))
        self.assertEqual(self.rec.incident.call_args.args[0],'识别异常')

    def test_read_only_failure_retains_frame_without_click_or_retry(self):
        with self.assertRaisesRegex(RuntimeError,'从者或礼装'):
            self.session.run(tasks.Request('size_view'))
        self.rec.frame.assert_called_once()
        self.rec.input.assert_not_called()
        self.reader.assert_called_once()

    def test_active_failure_marked_before_followup(self):
        self.dev.active=True
        self.reader.side_effect=[self.png,cv2.imencode('.png',self.frame+1)[1].tobytes()]
        with self.assertRaisesRegex(RuntimeError,'请先打开'):
            self.session.run(tasks.Request('locate',target='800100'))
        related=[c[0] for c in self.rec.method_calls if c[0] in ('incident','frame')]
        self.assertEqual(related,['frame','incident','frame'])
        self.assertEqual(self.rec.frame.call_args_list[0].args[0][0],self.png)
        self.assertTrue(np.all(self.rec.frame.call_args_list[1].args[0][1]==1))
        self.rec.input.assert_not_called()

    def test_context_uses_catalog_only(self):
        people,ces,_=live_plan._tables()
        person=next(iter(people.ids.values()))
        card=next(iter(ces.ids.values()))['name']
        step=dict(start=22,end=31,slots=[dict(id=str(person['id']),name='secret',ce=card+tasks.runner.MLB,
                                             grand='C:\\secret\\key.txt',token='secret')])
        self.session._test_context(tasks.Request('compare',step=step,quest='sk-secret',serial='secret'))
        data=self.rec.detail.call_args.args[0]
        self.assertEqual(data['team'][0]['name'],person['name'])
        self.assertEqual(data['team'][0]['ce'],card+tasks.runner.MLB)
        self.assertEqual(data['end'],31)
        self.assertNotIn('secret',str(data))
        self.session._test_context(tasks.Request('ce_view',target='sk-secret'))
        self.assertNotIn('targetCE',self.rec.detail.call_args.args[0])

    def test_bbc_status_and_stall_correspond_to_same_frame(self):
        with self.trace.during():
            diagnostics.bbc_status('get_status',dict(device_running=False,ready=True,secret='secret',
                                                    battle_settings=dict(run_times=3,apiKey='secret')))
            self.dev.snap()
            diagnostics.stall('画面长时间未变',31)
        self.assertEqual(self.rec.detail.call_args.args[0],dict(bbcReady=True,bbcRunning=False,runTimes=3))
        self.assertEqual(self.rec.incident.call_args.args[0],'卡顿')
        self.assertEqual([c[0] for c in self.rec.method_calls],['detail','frame','incident'])
        self.assertNotIn('secret',str(self.messages))

    def test_preflight_records_verified_frame_zero_and_redacted_settings(self):
        bbc=dict(ready=True,device_available=True,device_running=False,private='secret')
        items={k:dict(ok=True) for k in ('adb','bbc','resources')}
        state=dict(items=items,bbcVersion='3.96',ocr=True,comm='yes',key='secret')
        devices=Mock()
        devices.transport.return_value='mock'
        for obj,key,v in [(con.dc,'status',state),(con.dc,'path','adb.exe'),(con.dc,'layout',None),
                          (con.dc,'devices',devices),(con.dc,'configure',None),
                          (con.bridge,'_request',bbc),(con.bridge,'assist_ready',None),
                          (con.bridge,'bbc_idle',self.cfg),(con.bbc_assist,'compatible',True)]:
            self.enterContext(patch.object(obj,key,return_value=v))
        link=con.LiveConnection(self.messages.append,lambda:False,evidence=self.rec)
        self.assertTrue(link.probe()['ready'])
        self.assertEqual(self.rec.frame.call_args.args[1:3],(0,'PNG'))
        merged={k:v for c in self.rec.detail.call_args_list for k,v in c.args[0].items()}
        self.assertNotIn('secret',json.dumps(merged))
        self.assertEqual(merged['support'],3)
        self.assertEqual(merged['bbcVersion'],'3.96')
        self.foreground.return_value=False
        self.assertFalse(link.probe()['ready'])
        self.rec.frame.assert_called_once()

    def test_write_error_does_not_change_test_outcome(self):
        self.rec.frame.side_effect=OSError('private-path')
        with self.trace.during():frame=self.dev.snap()
        self.assertEqual(frame[2],'confirm')
        self.assertIn('未能完整保存',''.join(self.messages))
        self.assertNotIn('private-path',''.join(self.messages))
