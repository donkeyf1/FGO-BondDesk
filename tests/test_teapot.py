"""出击道具的离线交互回放。只使用程序自带的局部模板和合成画面。"""
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

import gear
import launch_check
import live_resources
import navigation
import runstate
import teapot


def screen(on, *, offset=0, other=False, fade=False):
    a = np.zeros((720, 1280, 3), np.uint8)
    if not other:
        tea = gear.REF['tea']
        # 透过图片的背景有变化，旧版按绝对色差会漏掉这帧。
        a[650:676,760+offset:796+offset] = np.clip(tea.astype(int)+15, 0, 255)
    if not fade:
        a[657:701,862:906] = gear.REF['on'] if on else navigation.REF['off']
    return None,a,'confirm'


def panel(on, x):
    a = np.zeros((720, 1280, 3), np.uint8)
    for name,u,v in [('title',485,102),('done',575,540),('pot',x,376),
                     ('on' if on else 'off', x+105,382),('on', (437 if x==687 else 687)+105,382)]:
        ref=gear.REF[name]
        a[v:v+len(ref),u:u+ref.shape[1]]=ref
    return None,a,'confirm'


class Device:
    def __init__(self, on=False, x=None, dialog=False):
        self.on=on
        self.x=x
        self.dialog=dialog
        self.inputs=[]
        self.log=Mock()
        self.guard=Mock()
        self.cancelled=Mock(return_value=False)
        self.queue=[]

    def snap(self):
        if self.queue:
            return self.queue.pop(0)
        return panel(self.on,self.x) if self.dialog else screen(self.on)

    peek=snap

    def run(self,*args):
        assert args[:3]==('shell','input','tap')
        p=args[3:]
        self.inputs.append(p)
        if self.dialog:
            if p==teapot.PANEL_DONE:
                self.dialog=False
                return
            assert p==(self.x+127,404), '禁止点其他道具'
        else:
            assert p==teapot.TEAM_BUTTON, '禁止点开始任务'
            if self.x is not None:
                self.dialog=True
                return
        self.on=not self.on


class Tea(unittest.TestCase):
    def setUp(self):
        clock=SimpleNamespace(now=0)
        def advance(s):clock.now+=s
        self.enterContext(patch.object(teapot,'time',SimpleNamespace(
            sleep=advance,monotonic=lambda:clock.now)))
        self.ocr=self.enterContext(patch('lantern.read',return_value=[('30',1),('30',.98)]))
        self.roster=self.enterContext(patch('device.roster',return_value=[1,2,3,4,5,6]))

    def prepare(self, dev, wanted=True, runs=2, extra=False):
        team=dict(support=2,target_ids=[1,2,3,4,5,6],
                  **teapot.directive({'tea':wanted},runs,extra=extra,allowed=True))
        launch_check.verify_launch(dev,team,clock=time)

    def test_same_team_on_then_off_including_noop(self):
        dev=Device()
        for demand in (False,True,True,False,False):
            self.prepare(dev,demand)
            self.assertIs(dev.on,demand)
        self.assertEqual(dev.inputs,[teapot.TEAM_BUTTON]*2)
        self.assertEqual(self.roster.call_count,5)
        self.assertEqual(self.ocr.call_count,2)

    def test_multicolumn_dialog_does_not_change_another_item(self):
        for x in (437,687):
            dev=Device(x=x)
            self.prepare(dev)
            self.assertTrue(dev.on)
            self.assertFalse(dev.dialog)
            self.prepare(dev,extra=True)
            self.assertFalse(dev.on)
            self.assertEqual(dev.inputs,[teapot.TEAM_BUTTON,(x+127,404),teapot.PANEL_DONE]*2)

    def test_panel_already_open(self):
        for on in (True,False):
            dev=Device(on,687,True)
            self.prepare(dev)
            self.assertTrue(dev.on)
            self.assertFalse(dev.dialog)
            self.assertEqual(dev.inputs,([ (814,404) ] if not on else [])+[teapot.PANEL_DONE])
            self.assertEqual(self.ocr.call_args.args[1][0], (740,398,781,419))

    def test_busy_transition_and_other_item(self):
        dev=Device()
        dev.queue=[screen(True,other=True),screen(False,fade=True),screen(False,offset=-2),
                   screen(False,offset=2),screen(True,other=True),screen(False),screen(False),
                   (None,screen(False)[1],'loading'),screen(False),screen(True,other=True)]
        self.prepare(dev)
        self.assertEqual(dev.inputs,[teapot.TEAM_BUTTON])
        self.assertTrue(dev.on)

    def test_precheck_refuses_ambiguous_or_insufficient_stock_even_when_already_on(self):
        for on in (True,False):
            for values in ([('30',1),('3',1)],[('1',1)],[],[('x',1)],[('30',.7)]):
                dev=Device(on)
                self.ocr.return_value=values
                with self.assertRaisesRegex(RuntimeError,'茶壶'):
                    self.prepare(dev)
                self.assertEqual(dev.inputs,[])
        self.roster.assert_not_called()

    def test_no_ocr_for_off_and_zero(self):
        dev=Device(True)
        self.prepare(dev,False)
        self.assertFalse(dev.on)
        with patch('launch_check.empty_item',return_value=True),self.assertRaisesRegex(RuntimeError,'0 个'):
            self.prepare(dev,True)
        self.ocr.assert_not_called()
        self.assertEqual(dev.inputs,[teapot.TEAM_BUTTON])

    def test_unclear_stock_retries_observation_once_before_any_click(self):
        dev=Device()
        def read(*_):
            self.assertEqual(dev.inputs,[])
            return [('59',.97),('5',.96)] if self.ocr.call_count==1 else [('59',.96)]
        self.ocr.side_effect=read
        self.prepare(dev)
        self.assertTrue(dev.on)
        self.assertEqual(self.ocr.call_count,2)
        self.assertEqual(dev.inputs,[teapot.TEAM_BUTTON])
        self.ocr.reset_mock(side_effect=True)
        self.ocr.return_value=[('1',.97)]
        with self.assertRaisesRegex(RuntimeError,'当前持有 1 个'):
            self.prepare(dev)
        self.assertEqual(self.ocr.call_count,1)

    def test_prelaunch_frame_catches_reversed_state_without_second_click(self):
        for expected in (True,False):
            dev=Device(not expected)
            with patch('teapot.set_tea'),self.assertRaisesRegex(RuntimeError,'开关已变化'):
                self.prepare(dev,expected)
            self.assertEqual(dev.inputs,[])
            dev.snap=lambda:screen(not expected,other=True)
            with patch('teapot.set_tea'):
                self.prepare(dev,expected)
            self.assertEqual(dev.inputs,[])

    def test_nine_runs_with_shared_team_and_alternating_use(self):
        dev=Device()
        inventory=60
        steps=[dict(start=i,end=i,tea=bool(i%2),slots=[]) for i in range(1,10)]
        for i in range(1,10):
            step,end=runstate.segment(dict(steps=steps,feeds=[]),i,9)
            self.ocr.return_value=[(str(inventory),.99)]
            self.prepare(dev,step['tea'],end-i+1)
            self.assertEqual(end,i)
            self.assertEqual(dev.on,bool(i%2))
            inventory-=int(dev.on)
        self.assertEqual((inventory,self.ocr.call_count),(55,5))
        self.assertEqual(dev.inputs,[teapot.TEAM_BUTTON]*9)

    def test_unavailable_on_map_versus_unclear_switch(self):
        with patch.object(teapot,'SCAN_SECONDS',.3):
            dev=Device()
            dev.peek=lambda:screen(True,other=True)
            self.prepare(dev,False)
            with self.assertRaisesRegex(RuntimeError,'茶壶'):
                self.prepare(dev,True)
            dev.peek=lambda:screen(False,fade=True)
            with self.assertRaisesRegex(RuntimeError,'茶壶'):
                self.prepare(dev,False)
            self.assertFalse(dev.inputs)

    def test_cancel_and_bbc_busy_block_taps(self):
        for cancelled in (False,True):
            dev=Device()
            dev.cancelled.return_value=cancelled
            dev.guard.side_effect=RuntimeError('BBC 忙')
            with self.assertRaisesRegex(RuntimeError,'取消|BBC'):
                self.prepare(dev)
            self.assertEqual(dev.inputs,[])

    def test_lost_response_never_sends_a_second_toggle(self):
        dev=Device()
        dev.run=Mock()
        with patch.object(teapot,'SCAN_SECONDS',.5), self.assertRaisesRegex(RuntimeError,'未重复'):
            self.prepare(dev)
        dev.run.assert_called_once_with('shell','input','tap',*teapot.TEAM_BUTTON)
        self.roster.assert_not_called()

    def test_intent_requires_permission_and_real_booleans(self):
        for val in (1,'true',None,True):
            with self.assertRaisesRegex(RuntimeError,'茶壶'):
                teapot.directive({'tea':val},1,allowed=False,extra=False)
        self.assertFalse(teapot.directive({'tea':True},1,allowed=True,extra=True)['tea'])

    def test_range_resume_break_at_tea_boundary_even_when_slots_match(self):
        steps=[dict(start=a,end=z,tea=tea,slots=[1,2,3]) for a,z,tea in
               [(1,7,True),(8,19,False),(20,21,True)]]
        bundle=dict(steps=steps,feeds=[])
        dev=Device()
        first=6
        self.ocr.return_value=[('2',1)]
        batches=[]
        while first<=20:
            step,end=runstate.segment(bundle,first,20)
            self.prepare(dev,step['tea'],end-first+1)
            batches.append((first,end,dev.on))
            first=end+1
        self.assertEqual(batches,[(6,7,True),(8,19,False),(20,20,True)])
        self.assertEqual(len(dev.inputs),3)

    def test_tester_switch_explicit_consent_then_restore(self):
        for dialog in (False,True):
            dev=Device(False,687,dialog)
            authorize=Mock()
            for mode in ('tea_view','tea_toggle','tea_toggle'):
                live_resources.run(dev,{},dev.snap(),SimpleNamespace(mode=mode),dev.log,Mock(),authorize)
                if mode=='tea_view':
                    authorize.assert_not_called()
                    self.assertEqual(dev.inputs,[])
            self.assertFalse(dev.on)
            self.assertEqual(dev.dialog,dialog)
            self.assertEqual(authorize.call_count,2)
            self.assertIn('切到「开」',authorize.call_args_list[0].args[0])
            self.assertIn('切到「关」',authorize.call_args_list[1].args[0])

    def test_tester_decline_and_stale_confirmation(self):
        for refuse in (True,False):
            dev=Device()
            def authorize(_):
                if refuse:
                    raise RuntimeError('取消')
                dev.on=True
            with self.assertRaisesRegex(RuntimeError,'取消|变化'):
                live_resources.run(dev,{},dev.snap(),SimpleNamespace(mode='tea_toggle'),dev.log,Mock(),authorize)
            self.assertEqual(dev.inputs,[])
