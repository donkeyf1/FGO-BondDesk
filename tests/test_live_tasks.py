"""单项实机任务的隔离测试。不运行 ADB 或 BBC。"""
import contextlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile
import cv2
import numpy as np

import live_tasks as t


class TaskTest(unittest.TestCase):
    def setUp(self):
        self.lock = self.enterContext(patch.object(t.engine,'exclusive',side_effect=contextlib.nullcontext))
        self.frame=(b'raw',np.zeros((720,1280,3),np.uint8),'confirm')
        self.dev=Mock(transport='localhost',support=3,active=True)
        self.dev.snap.return_value=self.frame
        self.cfg=dict(server='CH', assistIdx=2,round1_turn0_skill=[1,2,3,4])
        self.link=Mock()
        self.link.connect.return_value=(self.dev,self.cfg)
        self.log=[]
        self.pics=[]
        self.confirm=Mock(return_value=True)
        self.s=t.Session(self.log.append,lambda:False,self.pics.append,self.confirm,self.link)
        self.step=dict(start=1,end=8,slots=[dict(id=str(i),name='测试',ce='',grand='') for i in range(6)])
        self.step['slots'][2].update(id='',name='助战')

    def at(self,page):
        p=(*self.frame[:2],page)
        self.dev.snap.return_value=self.dev.wait.return_value=p
        return p

    def test_busy_does_not_connect(self):
        self.lock.side_effect=RuntimeError('测试锁')
        with self.assertRaisesRegex(RuntimeError,'测试锁'):self.s.run(t.Request('page'))
        self.link.connect.assert_not_called()

    def test_unknown_task(self):
        with self.assertRaisesRegex(RuntimeError,'不支持'):self.s.run(t.Request('battle'))
        self.link.connect.assert_not_called()

    def test_script_is_read_only(self):
        self.s.run(t.Request('script'))
        self.link.connect.assert_called_once_with('',active=False)
        self.assertEqual(len(self.pics),1)
        self.assertIn('脚本依赖',' '.join(self.log))
        self.confirm.assert_not_called()
        self.dev.run.assert_not_called()
        self.assertIsNone(self.dev.ds_quest)

    def test_sale_preview_has_separate_menu_entry_and_requires_idle_bbc(self):
        self.dev.cancelled.return_value=False
        self.assertIn('ember_preview_view',dict(t.MENU)['满仓与种火'])
        self.assertEqual(t.PAIRS['ember_preview_view'],'ember_preview')
        self.assertEqual(t.PAIRS['ember_view'],'ember_filter')
        self.at(None)
        with patch('embers.sell',return_value=True),patch('embers.empty',return_value=True), \
                patch('embers.grid',return_value=7),patch('embers.near',return_value=True),patch('bbc_embers.run',return_value=dict(state='preview')) as preview:
            self.s.run(t.Request('ember_preview_view'))
            self.link.connect.assert_called_once_with('',active=False)
            self.confirm.assert_not_called()
            self.dev.guard.side_effect=RuntimeError('BBC 正在运行')
            with self.assertRaisesRegex(RuntimeError,'BBC 正在运行'):
                self.s.run(t.Request('ember_preview'))
            preview.assert_not_called()
            self.assertFalse(self.dev.confirmed)
            self.dev.guard.side_effect=None
            self.confirm.reset_mock()
            self.s.run(t.Request('ember_preview'))
            self.link.connect.assert_called_with('',active=True)
            self.confirm.assert_called_once()
            self.assertTrue(self.dev.confirmed)
            preview.assert_called_once_with(self.dev,'sell',[4,5],preview=True)
        self.dev.run.assert_not_called()

    def test_unexpected_page_does_not_act(self):
        with self.assertRaisesRegex(RuntimeError,'先打开'):
            self.s.run(t.Request('locate',target='800100'))
        self.confirm.assert_not_called()
        self.dev.wait.assert_not_called()

    def test_cancel_never_applies_filter(self):
        self.at('sv')
        self.confirm.return_value=False
        with self.assertRaisesRegex(RuntimeError,'已取消'):
            self.s.run(t.Request('filter',target='800100'))
        self.dev.wait.assert_not_called()

    def test_location_only_marks_image(self):
        page=self.at('sv')
        self.dev.find_servant.return_value=page,(300,300)
        self.s.run(t.Request('locate',target='800100'))
        self.dev.find_servant.assert_called_once_with(page,'800100')
        self.dev.act.assert_not_called()
        self.dev.servant.assert_not_called()
        self.assertEqual(len(self.pics),2)
        self.assertGreater(cv2.imdecode(np.frombuffer(self.pics[1],np.uint8),1).sum(),0)
        self.assertEqual(page[1].sum(),0)

    def test_ce_lookup_never_equips(self):
        page=self.at('reward')
        card=t.catalog()['ces'][0]['name']
        with patch.object(t.filters,'equips',return_value=page),patch.object(t.cevision,'_list_page',return_value=True), \
                patch.object(t.cevision,'find_ce',return_value=[dict(x=100,y=200)]) as find:
            self.s.run(t.Request('ce',target=card))
        find.assert_called_once_with(b'raw',card+t.runner.MLB)
        self.dev.act.assert_not_called()

    def test_fixed_and_support_protected(self):
        for n in (1,2,3):
            with self.assertRaisesRegex(RuntimeError,'助战或战斗脚本'):
                self.s.run(t.Request('swap',src=n,dst=6))
        self.confirm.assert_not_called()
        self.dev.reorder.assert_not_called()

    def test_swaps_only_selected_slots(self):
        ids=['a','b','@support','c','d','e']
        self.dev.reorder.return_value=(self.frame,ids)
        with patch.object(t.device,'roster',return_value=ids):
            self.s.run(t.Request('swap',src=4,dst=6))
        self.dev.reorder.assert_called_once_with(self.frame,ids,[(4,6)])
        self.confirm.assert_called_once()
        self.assertEqual(self.dev.mutable,(4,5,6))

    def test_replace_single_and_filter(self):
        self.dev.servant.return_value=self.frame
        with patch.object(t.device,'roster',return_value=['a','b','@support','c','d','e']):
            self.s.run(t.Request('replace',target='800100',src=4))
        self.dev.servant.assert_called_once_with(self.frame,4,'800100')
        self.dev.reorder.assert_not_called()
        page=self.at('sv')
        with patch.object(t.filters,'servants',return_value=page) as filt:
            self.s.run(t.Request('filter',target='800100'))
            filt.assert_called_once_with(self.dev,page,'800100')

    def test_both_plan_modes_use_current_device(self):
        for mode,active in [('compare',False),('apply',True)]:
            with patch.object(t.runner,'targets',return_value=(self.step['slots'],{},3)), \
                    patch.object(t.runner,'prepare',return_value={'same':True}) as prepare:
                self.s.run(t.Request(mode,step=self.step))
            self.assertIs(prepare.call_args.kwargs['session_device'],self.dev)
            self.assertIs(prepare.call_args.kwargs['apply'],active)
            step=prepare.call_args.args[0]
            self.assertEqual(step['_fixed'],[1,2])
            self.assertTrue(step['_strict_slots'] and step['_own_only'])
            self.assertTrue(step['_switch'])
            self.assertNotIn('_switch',self.step)
            self.assertIsNone(step['_ds_quest'])
            self.assertNotIn('_fixed',self.step)
        self.confirm.assert_called_once()

    def test_team_repair_still_blocks_plan_mismatch_before_authorization(self):
        slots=self.step['slots'].copy()
        slots[0],slots[3]=slots[3],slots[0]
        with patch.object(t.runner,'targets',return_value=(slots,{0:'3'},3)), \
             patch.object(t.runner,'prepare') as prepare:
            for mode in ('apply','compare'):
                with self.assertRaisesRegex(RuntimeError,'第 1 位'):
                    self.s.run(t.Request(mode,step=self.step))
            prepare.assert_not_called()
            self.confirm.assert_not_called()

    def test_export_requires_opt_in(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'测试.zip'
            t.export_report(path,['一条记录'],[b'png'])
            with zipfile.ZipFile(path) as z:self.assertEqual(z.namelist(),['实机测试记录.txt'])
            t.export_report(path,['一条记录'],[b'png'],True)
            with zipfile.ZipFile(path) as z:self.assertEqual(z.read('游戏画面-01.png'),b'png')

    def test_launch_screen_does_not_tap(self):
        import navigation as nav
        a=self.at(None)[1]
        start=nav.REF['reboot_start']
        a[633:633+start.shape[0],490:490+start.shape[1]]=start
        self.s.run(t.Request('page'))
        self.assertIn('加载完成',' '.join(self.log))
        self.dev.run.assert_not_called()
        self.dev.act.assert_not_called()

    def test_assist_requires_correct_list_and_consent(self):
        import navigation
        with patch.object(navigation,'_select_support') as choose,patch.object(navigation,'assist_page',return_value=False) as page:
            with self.assertRaisesRegex(RuntimeError,'助战选择列表'):self.s.run(t.Request('pick_assist'))
            page.return_value=True
            self.confirm.return_value=False
            with self.assertRaisesRegex(RuntimeError,'已取消'):self.s.run(t.Request('pick_assist'))
            choose.assert_not_called()
            self.assertFalse(self.dev.confirmed)

    def test_assist_timeout_is_not_user_pause(self):
        import navigation
        original=self.dev.cancelled
        original.return_value=False
        def timeout(*_):
            clock.return_value=125
            raise RuntimeError('已请求暂停。')
        with patch.object(navigation,'assist_page',return_value=True),patch.object(navigation,'_select_support',side_effect=timeout),patch.object(t.time,'monotonic',return_value=0) as clock:
            with self.assertRaisesRegex(RuntimeError,'测试超时'):self.s.run(t.Request('pick_assist'))
        self.assertIs(self.dev.cancelled,original)
        self.assertFalse(self.dev.observe_support)

    def test_assist_only_restores_cancellation_after_request(self):
        import navigation
        original=self.dev.cancelled
        with patch.object(navigation,'assist_page',return_value=True),patch.object(navigation,'_select_support',return_value=self.frame) as choose:
            self.s.run(t.Request('pick_assist'))
        choose.assert_called_once_with(self.dev,{},self.cfg)
        self.assertIs(self.dev.cancelled,original)
        self.assertIsNone(self.dev.ds_quest)
        self.assertEqual(len(self.pics),2)
