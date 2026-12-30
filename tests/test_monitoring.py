"""Offline run timing, DS feedback and saved checkpoint coverage."""
import base64
import io
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import Mock, patch
import zipfile
import numpy as np

import diagnostics as dg
import ds_recovery as ds
import widget_events
from widget_status import RunDisplay


class RunMonitor(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(dg.dc,'USER',self.root))
        self.enterContext(patch.object(dg,'_environment',return_value={}))
        self.t = 0
        self.d = RunDisplay(self.root, lambda: self.t)
        self.d.begin('start','a',100,{'intervals':[[1,10]]},11,20,None)
        self.enterContext(widget_events.bind(self.d))

    def test_target_and_actual_are_independent(self):
        self.t = 100
        self.d.advance(number=11)
        self.assertEqual(self.d.state()['eta'],900)
        self.d.cut(11,15)
        self.t = 160
        self.d.advance(extra=True)
        self.t = 170
        s = self.d.snapshot()
        self.assertEqual((s['completed'],s['planned'],s['extra'],s['skipped']),(12,15,1,4))
        self.assertEqual((s['average'],s['eta'],s['roundSeconds']),(80,390,10))
        self.assertFalse(self.d.update_rewards(dict(job='start',key='a',completed=15,cards=1,quartz=3)))
        self.assertTrue(self.d.update_rewards(dict(job='start',key='a',completed=12,cards=1,quartz=3)))
        self.d.finish(True,False,'')
        self.assertNotIn('eta', self.d.snapshot())

    def test_restored_finish_counts(self):
        for n,extra,skipped in ((95,0,5),(100,2,0),(98,3,2)):
            history=dict(intervals=[[1,n]],extras={str(n):[{}]*extra},
                         cuts=[dict(after=n,end=n+skipped)] if skipped else [])
            self.d.begin('start','a',100,history,1,100,None)
            self.d.finish(False,False,'')
            s=self.d.snapshot()
            self.assertEqual((s['completed'],s['planned']),(n+extra,100))

    def test_stall_without_a_device_and_index(self):
        self.addCleanup(dg.finish,False)
        dg.start('auto',dict(steps=[dict(start=1,end=100)]),11,20)
        dg.phase('出击准备')
        dg.phase('战斗与结算')
        dg.progress(11,12,'settled')
        w=dg.BBCStallWatch()
        frame=np.zeros((720,1280,3),np.uint8)
        with patch.object(ds,'advise') as ai:
            w.observe(frame,1,10,'BBC 运行停滞',25)
            self.t=26
            w.observe(frame,1,36,'BBC 运行停滞',25)
            self.assertIn('BBC',self.d.snapshot()['warning'])
            self.assertEqual(self.d.snapshot()['sinceMove'],26)
            w.observe(frame+60,1,40,'BBC 运行停滞',25)
            self.assertFalse(self.d.snapshot()['warning'])
            ai.assert_not_called()
        dg.finish(False)
        payload=dg.api('diag-export',dict(attach=False))
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(payload['content']))) as z:
            case=json.loads(z.read('incidents.json'))[0]
            page=z.read('故障索引.html').decode()
            self.assertEqual(case['checkpoint']['following'],12)
            self.assertEqual(case['build'],dg.dc.BUILD)
            self.assertRegex(case['build'],'^[a-f0-9]{12}$')
            self.assertIn('出击准备 用时',page)
            self.assertIn('最近已保存第 11 局',page)
            self.assertIn(dg.dc.BUILD,page)

    def test_recovery_delayed_frame_duplicate_and_bbc_guard(self):
        a=np.zeros((720,1280,3),np.uint8)
        dev=Mock(bbc_active=False)
        dev.cancelled.return_value=False
        with patch.object(ds,'enabled',return_value=True),patch('time.sleep'):
            def attempt():
                return ds._checked_tap(dev,'网络重连','retry',800,600,a)
            dev.snap.return_value=(None,a,None)
            self.assertTrue(attempt())
            self.assertFalse(attempt())
            self.assertEqual(dev.run.call_count,1)
            dev.bbc_active=True
            self.assertFalse(attempt())
            self.assertEqual(dev.run.call_count,1)
            dev.bbc_active=False
            dev._recovery_still=None
            dev.snap.side_effect=[(None,a,None),(None,a+80,None)]
            self.assertTrue(attempt())
            self.assertIsNone(dev._recovery_still)
            self.assertEqual(dev.run.call_count,2)
