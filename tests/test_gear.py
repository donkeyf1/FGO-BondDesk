"""Synthetic 1280x720 frames. No game, account data, taps or BBC required."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

import numpy as np

import gear
import lantern
import runner


def panel(state='off',x=687):
    a=np.zeros((720,1280,3),np.uint8)
    for name,u,v in [('title',485,102),('done',575,540),('pot',x,376),(state,x+105,382)]:
        t=gear.REF[name]
        a[v:v+len(t),u:u+t.shape[1]]=t
    return a


class Gear(unittest.TestCase):
    def test_tea_follows_icon_not_column(self):
        for x in [437,687]:
            for state in ['off','on']:
                a=panel(state,x)
                self.assertEqual(gear.tea_switch(a),((x+127,404),state=='on'))
                a[375:403,x:x+40]=0
                self.assertIsNone(gear.tea_switch(a))
        a=panel()
        a[376:400,437:476]=gear.REF['pot']
        self.assertIsNone(gear.tea_switch(a))

    def test_zero_and_insufficient_tea_never_click(self):
        dev=Mock()
        for n in [0,1]:
            with patch.object(gear,'tea_frame',return_value=(object(),False)), \
                    patch.object(lantern,'read',return_value=[('1',.99)]):
                with self.assertRaisesRegex(RuntimeError,'茶壶'):
                    gear.set_tea(dev,True,2,lambda a:n==0)
        dev.run.assert_not_called()

    def test_check_then_toggle_only_the_required_segment(self):
        dev=Mock()
        with patch.object(gear,'tea_frame',side_effect=[(None,False),(None,True),(None,True),(None,False)]), \
                patch.object(gear,'stock',return_value=3),patch.object(gear,'_switch_tea') as switch:
            for wanted in (True,True,False,False):gear.set_tea(dev,wanted,3,None)
            self.assertEqual([args[1:] for args,_ in switch.call_args_list],[(False,True),(True,False)])

    def test_guarded_switch_never_retries_unknown_modal(self):
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.return_value=(None,panel(),'confirm')
        with patch.object(gear,'tea_frame',return_value=(None,False)),patch.object(gear.time,'sleep'):
            dev.peek.return_value=(None,panel('on'),'confirm')
            with self.assertRaisesRegex(RuntimeError,'变化'):gear._switch_tea(dev,False,True)
        dev.run.assert_called_once_with('shell','input','tap',884,679)

    def test_no_outfit_click_outside_selection_page(self):
        dev=Mock()
        a=panel()
        dev.wait.return_value=(None,a,'confirm')
        self.assertFalse(gear.selector(a))
        with patch.object(gear,'resources',return_value=('ABC',[])):
            with self.assertRaisesRegex(RuntimeError,'关闭出击道具'):gear.master(dev,{})
        dev.run.assert_not_called()

    def test_placeholder_keeps_card_but_not_empty_or_conflict(self):
        k=(1,'ce')
        slots=[{'ce':'其它五星'}]
        for value in [runner.REMOVE,'普通礼装']:
            self.assertEqual(runner.keep_cards({k:value},slots)[k],'其它五星')
        for value in ['',runner.Conflict('其它')]:
            with self.assertRaisesRegex(RuntimeError,'手动装备'):runner.keep_cards({k:value},slots)
        with self.assertRaisesRegex(RuntimeError,'其他栏'):
            runner.keep_cards({k:'午餐'},slots+[{'ce':'午餐'}])

    def test_badge_timeout_inspects_only_owned_and_cancels(self):
        frame=(None,np.zeros((720,1280,3),np.uint8),'confirm')
        dev=SimpleNamespace(own_only=True,support=2,inspect_dialogs=True,peek=lambda:frame,
                            cancelled=lambda:False,act=Mock(side_effect=[('raw',frame[1],'dialog'),frame]),log=Mock())
        pair=dict(dialog=True,ce={'recognized':True,'empty':True},
                  grand={'recognized':True,'empty':False,'name':'目标','mlb':True})
        clock=SimpleNamespace(monotonic=iter([0,1,11]).__next__,sleep=lambda _:None)
        with patch.object(runner,'time',clock),patch.object(runner,'_crowns',return_value={2,3}), \
                patch.object(runner.vision,'_support',return_value=2),patch.object(runner,'roster',return_value=[]), \
                patch.object(runner.ce,'inspect_grand',return_value=pair),patch.object(runner,'_card',return_value=''):
            _,cards,_=runner.read_cards(dev,frame,[],[{}]*6)
        self.assertEqual(cards[3,'grand'],'目标 · 满破')
        self.assertNotIn((2,'ce'),cards)
        self.assertEqual([args[1] for args,_ in dev.act.call_args_list],[(534,475),(439,561)])
        dev.inspect_dialogs=False
        with self.assertRaisesRegex(RuntimeError,'当前模式'):runner.dialog_cards(dev,frame,[],[],{2,3})
        self.assertEqual(dev.act.call_count,2)

    def test_initial_black_frames_and_scrolling_wait_without_taps(self):
        blank=np.zeros((720,1280,3),np.uint8)
        a=blank.copy()
        for x,y,key in [(1044,3,'header'),(78,18,'close'),(562,324,'skill')]:
            t=gear.REF[key]
            a[y:y+len(t),x:x+t.shape[1]]=t
        b=a.copy()
        b[614:666,552:1210]=70
        dev=Mock()
        dev.cancelled.return_value=False
        dev.peek.side_effect=[(None,f,None) for f in (blank,blank,a,blank,a,a,a,b,b)]
        with patch.object(gear.time,'sleep'):
            self.assertIs(gear.wait_selector(dev),a)
            self.assertIs(gear.wait_selector(dev,previous=a[614:666,552:1210]),b)
        dev.run.assert_not_called()

    def test_missing_page_and_cancellation_do_not_repeat_open(self):
        dev=Mock()
        dev.cancelled.return_value=False
        dev.peek.return_value=(None,np.zeros((720,1280,3),np.uint8),None)
        with self.assertRaisesRegex(RuntimeError,'未重复点击'):
            gear.wait_selector(dev,seconds=0)
        dev.cancelled.return_value=True
        with self.assertRaisesRegex(RuntimeError,'暂停'):gear.wait_selector(dev)
        dev.run.assert_not_called()
