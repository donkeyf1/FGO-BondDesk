"""测试时间线和日志跟踪，不访问实际手帐与游戏。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
import zipfile
import numpy as np

import diagnostics as dg
import live_journal as j
import live_tasks as t
import live_suite
import live_connection
import device
import bridge

class Journal(TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(dg.dc,'USER',self.home))
        self.path=self.home/'diagnostics'/'events-20261227.jsonl'
        self.path.parent.mkdir()
        self.logs=[]
        self.show=Mock()
        self.a=np.zeros((720,1280,3),np.uint8)
        self.frame=(None,self.a,'sv')
        self.trace=j.Trace(self.logs.append,self.show)

    def test_all_groups_unique(self):
        keys=[k for label,items in t.GROUPS for k in items]
        self.assertEqual(len(set(keys)),len(keys))
        self.assertEqual(set(keys),set(t.ACTIONS))
        self.assertTrue(all(not t.ACTIONS[k][2] for k in j.LOCAL|set(live_suite.ACTIONS)))

    def test_trace_is_separate_and_restored(self):
        before=vars(dg._THREAD).copy()
        with self.trace.during():
            dg.phase('调位与换人')
            dg.bbc_status('get_status',{'ready':True,'device_running':False,'secret':'secret-xyz'})
            dg.detail('filter',rare=4,role=2,secret='secret-xyz')
            dg.operation(('shell','input','swipe',123,456,778,89,560),True,.041)
        self.assertEqual(vars(dg._THREAD),before)
        self.assertFalse(any(self.path.parent.iterdir()))
        combined=' '.join(self.logs)
        for item in ('调位与换人','BBC','稀有度','滑动','41 ms'):self.assertIn(item,combined)
        self.assertNotIn('secret-xyz',combined)

    def test_before_input_arrows_without_altering_raw(self):
        self.trace.frame(self.frame,'PNG',.12)
        self.trace.before_input(('shell','input','swipe',41,55,602,300,240))
        self.assertEqual(self.a.sum(),0)
        self.assertGreater(self.show.call_args.args[0][1].sum(),0)
        self.assertIn('120 ms',self.logs[0])

    def test_monitor_exits_on_stop(self):
        stop=Mock(return_value=True)
        dev=Mock()
        j.monitor(dev,{},self.frame,self.logs.append,stop,self.show)
        dev.snap.assert_not_called()
        dev.run.assert_not_called()

    def test_tailing_partial_and_rotated(self):
        tail=j.Tail()
        self.path.write_bytes(b'{"event":"x"}\n{"event":"y"')
        self.assertEqual(list(tail.update()),[dict(event='x')])
        with self.path.open('ab') as f:f.write(b'}\n')
        self.assertEqual(list(tail.update()),[dict(event='y')])
        self.path.rename(self.path.with_name('events-20261227-previous.jsonl'))
        self.path.write_bytes(b'{"event":"z"}\n')
        self.assertEqual(list(tail.update()),[dict(event='z')])

    def test_recent_only_last_task(self):
        self.assertEqual(j.recent([{'task':1},{'task':2},{'task':2,'run':6}],1),[{'task':2,'run':6}])
        self.path.write_text(json.dumps(dict(task='abc',event='步骤',time='2026-12-27T10:11:12',stage=2,
                                            run=15,module='战斗与结算',message='前往下一步'))+'\n',encoding='utf-8')
        with patch.object(t.engine,'exclusive',side_effect=AssertionError('不可占用锁')):
            t.Session(self.logs.append,lambda:False,self.show,Mock()).run(t.Request('recent'))
        self.assertIn('第15局',' '.join(self.logs))
        self.show.assert_not_called()

    def test_follow_while_bbc_running_is_status_only(self):
        with patch.object(bridge,'_request',return_value={'device_running':True,'battle_settings':{'run_times':4}}) as api, \
                patch.object(j,'_sleep'),patch.object(t.engine,'exclusive',side_effect=AssertionError('不可占用锁')):
            t.Session(self.logs.append,Mock(side_effect=[False,True]),self.show,Mock()).run(t.Request('watch'))
        api.assert_called_once_with('get_status')
        self.assertIn('剩余 4 局',' '.join(self.logs))
        self.show.assert_not_called()

    def test_error_does_not_leak_trace(self):
        with self.assertRaises(ValueError),self.trace.during():
            raise ValueError('test')
        self.assertIsNone(getattr(dg._THREAD,'listener',None))

    def test_no_device_input_before_consent(self):
        dev=live_connection.LiveDevice(self.logs.append,lambda:False,device.SERIAL,dict(assistIdx=1),True)
        dev.observer=self.trace
        with self.assertRaisesRegex(RuntimeError,'尚未确认'):
            dev.run('shell','input','tap',20,20)

    def test_export_has_machine_readable_timeline(self):
        path=self.home/'out.zip'
        t.export_report(path,['记录'],[b'png'],False,[dict(task=1,message='内容')])
        with zipfile.ZipFile(path) as z:
            self.assertEqual(json.loads(z.read('操作时间线.jsonl'))['message'],'内容')
            self.assertFalse(any(n.endswith('.png') for n in z.namelist()))

    def test_worker_does_not_allow_unlisted_group(self):
        with self.assertRaises(RuntimeError):live_suite.worker('not_a_test')

    def test_image_mapping_and_escaped_html(self):
        rows=[dict(task=1,image=24),dict(task=2,image=1),dict(task=2,image=2),
              dict(task=2,image=25,message='<script>bad</script>')]
        report=j.evidence(rows,2,25,24)
        self.assertNotIn('file',report[0])
        self.assertNotIn('file',report[1])
        self.assertEqual(report[2]['file'],'游戏画面-01.png')
        self.assertEqual(report[3]['file'],'游戏画面-24.png')
        self.assertNotIn('<script>',j.html_report(report,True))
        self.assertIn('&lt;script&gt;',j.html_report(report,True))
        self.assertNotIn('<img',j.html_report(report,False))
        self.assertNotIn('file',rows[3])
