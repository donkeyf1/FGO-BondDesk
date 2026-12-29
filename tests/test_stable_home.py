"""编制卡框动画、卡面变化及暂停保护。"""
from unittest import TestCase
from unittest.mock import Mock,patch
import numpy as np
import device


class PortraitGuard(TestCase):
    def setUp(self):
        self.a=np.zeros((720,1280,3),np.uint8)
        self.b=self.a.copy()
        self.b[230:355,460:600]=220
        self.dev=device.Device(Mock(),Mock(return_value=False))
        self.dev.guard=Mock()
        self.dev.peek=Mock()
        self.dev.run=Mock()
        self.dev.wait=Mock()
        timer=patch.object(device.time,'sleep')
        timer.start()
        self.addCleanup(timer.stop)

    def act(self,where=(134,475),page='edit',**kwargs):
        return self.dev.act((None,self.a,page),where,('dialog',),**kwargs)

    def test_cross_page_earlier_first_sample_and_same_page_wait(self):
        self.dev.peek.return_value=(None,self.a,'edit')
        with patch.object(device.time,'sleep') as wait:
            self.act(delay=1.3)
            self.assertLess(wait.call_args.args[0],.5)
            self.dev.wait.assert_called_once_with(('dialog',))
            self.dev.peek.return_value=(None,self.a,'ce')
            with patch('cardlayout.size',return_value='中'),patch('cevision.first_choice',return_value=dict(x=486,y=599)):
                self.dev.act((None,self.a,'ce'),(480,599),('transfer','ce'),card=('目标','transfer'),delay=1.12)
            wait.assert_called_with(1.12)
            self.dev.wait.assert_called_with(('transfer','ce'))

    def test_border_highlight_only(self):
        b=self.a.copy()
        for x in device.CENTERS:
            b[223:365,x-98:x-89]=224
            b[223:365,x+89:x+98]=224
        self.assertGreater((b[223:365,36:1246]>40).mean(),.036)
        for page in device.HOME:
            self.dev.peek.return_value=(None,b,page)
            self.act(page=page)
        self.assertEqual(self.dev.run.call_count,2)

    def test_single_slot_change_hidden_by_page_average(self):
        for pos,x in enumerate(device.CENTERS,1):
            b=self.a.copy()
            b[255:290,x-30:x+30]=222
            self.assertLess((b[223:365,36:1246]>40).mean(),.036)
            self.assertEqual(device.moving_portrait(self.a,b)[0],pos)

    def test_temporary_effect_only_one_tap(self):
        self.dev.peek.side_effect=[(None,self.b,'edit'),(None,self.a,'edit')]
        self.act()
        self.assertEqual(self.dev.guard.call_count,2)
        self.dev.run.assert_called_once_with('shell','input','tap',134,475)

    def test_stays_on_changed_party(self):
        self.dev.peek.return_value=(None,self.b,'edit')
        with self.assertRaisesRegex(RuntimeError,'第 3 位'):self.act()
        self.assertEqual(self.dev.peek.call_count,4)
        self.dev.run.assert_not_called()

    def test_equipment_flash_only_when_lineup_and_equipment_unchanged(self):
        first=self.a.copy()
        first[253:285,1138:1168]=154
        first[464,4]=127  # 页面边缘的粒子不属于礼装栏。
        self.dev._after_ce=first
        self.dev.peek.return_value=(None,self.a,'edit')
        with patch('device.roster',return_value=list('123456')) as ids:
            self.assertIs(self.dev.stable_home(first,self.a,'edit'),self.a)
        self.assertEqual(ids.call_count,3)
        self.assertIsNone(self.dev._after_ce)
        for changed in (True,False):
            self.dev._after_ce=first
            current=self.a.copy()
            if changed:current[462:490,1100:1140]=123
            self.dev.peek.return_value=(None,current,'edit')
            with patch('device.roster',side_effect=[list('123456'),list('123457')]*3),self.assertRaisesRegex(RuntimeError,'持续变化'):
                self.dev.stable_home(first,current,'edit')
        self.dev.run.assert_not_called()

    def test_page_switch(self):
        self.dev.peek.side_effect=[(None,self.b,'edit'),(None,self.a,'confirm')]
        with self.assertRaisesRegex(RuntimeError,'页面发生变化'):self.act()
        self.dev.run.assert_not_called()

    def test_cancelled(self):
        self.dev.peek.return_value=(None,self.b,'edit')
        self.dev.cancelled.return_value=True
        with self.assertRaisesRegex(RuntimeError,'暂停'):self.act()
        self.dev.run.assert_not_called()

    def test_save_checks_latest_button(self):
        bad=self.a.copy()
        bad[648:699,1101:1237]=180
        self.dev.peek.side_effect=[(None,self.b,'edit'),(None,bad,'edit')]
        with patch.object(device,'matches',return_value=False),self.assertRaisesRegex(RuntimeError,'保存按钮'):
            self.act((1159,668),save=True)
        self.dev.run.assert_not_called()

    def test_relocate_after_inertial_scroll(self):
        b=self.a.copy()
        b[406:605,170:600]=230
        self.dev.peek.side_effect=[(None,b,'ce'),(None,b,'ce')]
        with patch('cardlayout.size',return_value='中'),patch('cevision.first_choice',return_value=dict(x=486,y=599)):
            self.act((486,507),'ce',card=('目标','available'))
        self.dev.run.assert_called_once_with('shell','input','tap',486,599)

    def test_ce_scroll_guard_unchanged(self):
        self.dev.peek.return_value=(None,self.b,'ce')
        with self.assertRaisesRegex(RuntimeError,'仍在移动'):self.act((598,433),'ce',drag=True)
        self.dev.run.assert_not_called()
