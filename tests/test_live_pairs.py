"""双按钮采用独立执行路径。BBC 临时写入只在内存验证。"""
from contextlib import contextmanager
from unittest import TestCase
from unittest.mock import Mock,patch
import live_tasks as tasks
import live_pairs as paired


class Pairs(TestCase):
    def setUp(self):
        self.cfg=dict(server='CH',assistIdx=0)
        self.alt=dict(self.cfg,master_equip=2)
        self.step=dict(start=3,end=7)
        self.rows=[dict(start=1,end=2),self.step,dict(start=8,end=10)]
        self.dev=Mock(active=True)
        self.dev.cancelled.return_value=False
        self.req=tasks.Request('bind_many',step=self.step,steps=tuple(self.rows))
        self.confirm=Mock()
        self.logs=[]
        self.events=[]

    def test_every_action_reachable_as_a_pair(self):
        keys=[k for _,group in tasks.MENU for k in group]
        self.assertEqual(len(keys),len(set(keys)))
        self.assertEqual(set(keys),{k for k,v in tasks.ACTIONS.items() if not v[2]})
        self.assertTrue(set(tasks.PAIRS).issubset(keys))
        self.assertEqual(set(tasks.PAIRS.values()),{k for k,v in tasks.ACTIONS.items() if v[2]})
        for view,op in tasks.PAIRS.items():
            self.assertIn(view,keys)
            self.assertNotIn(op,keys)
        self.assertEqual(tasks.PAIRS['ai_preview'],'ai_step')
        self.assertNotIn('stone_view',tasks.PAIRS)

    def test_screen_only_marks_target(self):
        self.dev.active=False
        show=Mock()
        frame=(None,None,'ce')
        req=tasks.Request('ce_view',target='午餐')
        with patch.object(paired.cardlayout,'size',return_value='中'),patch.object(
                paired.cevision,'find_ce',return_value=[{'x':27,'y':8}]):
            paired.run(self.dev,self.cfg,frame,req,self.logs.append,show,self.confirm)
        show.assert_called_once_with(frame,(27,8))
        self.dev.run.assert_not_called()
        self.confirm.assert_not_called()

    def test_no_writes_in_read_mode(self):
        self.dev.active=False
        with patch.object(paired,'_build') as build,self.assertRaises(RuntimeError):self.run_stages()
        build.assert_not_called()
        self.confirm.assert_not_called()

    def run_stages(self):
        paired.run(self.dev,self.cfg,None,self.req,self.logs.append,Mock(),self.confirm)

    def test_ambiguous_match_on_last_segment_blocks_all_writes(self):
        candidates=[[],[('A',self.cfg),('B',self.alt)]]
        with patch.object(paired.live_flow,'_catalog',return_value=candidates[1]),patch.object(
                paired.runner,'_names',return_value={}),patch.object(paired.live_flow,'_candidates',
                side_effect=candidates) as select,patch.object(paired.live_flow,'_project',
                return_value=({},[],[],1)),patch.object(paired.runner,'sync_names',return_value={}),patch.object(
                paired.bridge,'temporary_script') as write,self.assertRaisesRegex(RuntimeError,'第 8 局匹配多个'):
            self.run_stages()
        self.assertEqual([c.args[0]['start'] for c in select.call_args_list],[3,8])
        self.confirm.assert_not_called()
        write.assert_not_called()

    def test_goal_columns_passed_through(self):
        req=tasks.Request('bind_caps',step=self.step)
        with patch.object(paired.live_flow,'_project',return_value=({},[],[],1)),patch.object(
                paired.live_flow,'_goals',return_value=[1,3]):
            result=paired._build(self.dev,self.cfg,req,self.logs.append)
        self.assertEqual(result[0][-1],[1,3])

    def simulate(self,readback):
        @contextmanager
        def script(dev,old,new):
            self.assertTrue(self.confirm.called)
            self.events.append('script')
            try:yield new
            finally:self.events.append('reset script')
        @contextmanager
        def team(dev,live,changes,cap_column):
            self.events.append(('slots',cap_column))
            try:yield {**live,**changes}
            finally:self.events.append('reset slots')
        self.enterContext(patch.object(paired,'_build',return_value=[(3,'A',self.alt,{'name':'A'},[2])]))
        self.enterContext(patch.object(paired.bridge,'temporary_script',script))
        self.enterContext(patch.object(paired.bridge,'temporary_team',team))
        self.enterContext(patch.object(paired.bridge,'bbc_idle',side_effect=readback))

    def test_restores_on_success(self):
        self.simulate([dict(self.alt,name='A'),self.cfg])
        self.run_stages()
        self.assertEqual(self.events,['script',('slots',[2]),'reset slots','reset script'])
        self.dev.run.assert_not_called()
        self.assertIn('初始配置一致',self.logs[-1])

    def test_restores_on_bad_readback(self):
        self.simulate([self.cfg])
        with self.assertRaisesRegex(RuntimeError,'与预期不符'):self.run_stages()
        self.assertEqual(self.events[-2:],['reset slots','reset script'])

    def test_cancel_prevents_change(self):
        self.simulate([])
        self.dev.cancelled.return_value=True
        with self.assertRaisesRegex(RuntimeError,'已停止'):self.run_stages()
        self.assertFalse(self.events)

    def test_unchanged_plan_no_writes(self):
        with patch.object(paired,'_build',return_value=[(3,'A',self.cfg,{},None)]),patch.object(
                paired.bridge,'temporary_script') as write:self.run_stages()
        self.confirm.assert_not_called()
        write.assert_not_called()
