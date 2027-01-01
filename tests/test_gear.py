"""Synthetic 1280x720 frames. No game, account data, taps or BBC required."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

import numpy as np

import gear
import teapot
import lantern
import runner


def panel(state='off',x=687):
    a=np.zeros((720,1280,3),np.uint8)
    for name,u,v in [('title',485,102),('done',575,540),('pot',x,376),(state,x+105,382)]:
        t=gear.REF[name]
        a[v:v+len(t),u:u+t.shape[1]]=t
    return a


class Gear(unittest.TestCase):
    def test_confirm_thumbnail_does_not_override_verified_outfit(self):
        dev=Mock()
        dev.wait.return_value=(None,np.zeros((720,1280,3),np.uint8),'confirm')
        with patch.object(gear,'wait_selector'),patch.object(gear,'selector',return_value=True), \
                patch.object(gear,'preview',return_value=9) as preview,patch.object(gear,'tap') as tap, \
                patch.object(gear,'equipped',side_effect=AssertionError('unexpected thumbnail check')), \
                patch.object(gear,'on_team',return_value=True):
            gear.choose_master(dev,'决战服',[])
            self.assertTrue(tap.call_args.args[2]((None,object(),None)))
            preview.return_value=65
            self.assertFalse(tap.call_args.args[2]((None,object(),None)))

    def test_rounded_thumbnail(self):
        import cv2
        t=np.random.default_rng(17).integers(0,256,(143,98,4),dtype=np.uint8)
        t[:,:,3]=255
        a=np.zeros((720,1280,3),np.uint8)
        a[654:707,36:73]=cv2.resize(t,(37,53),interpolation=cv2.INTER_AREA)[:,:,:3]
        self.assertLess(gear.equipped(a,[t]),1)
        self.assertGreater(gear.equipped(a,[t[::-1].copy()]),26)

    def test_tea_follows_icon_not_column(self):
        for x in [437,687]:
            for state in ['off','on']:
                a=panel(state,x)
                self.assertEqual(teapot.tea_switch(a),((x+127,404),state=='on'))
                a[375:403,x:x+40]=0
                self.assertIsNone(teapot.tea_switch(a))
        a=panel()
        a[376:400,437:476]=gear.REF['pot']
        self.assertIsNone(teapot.tea_switch(a))

    def test_zero_and_insufficient_tea_never_click(self):
        dev=Mock()
        dev.cancelled.return_value=False
        dev.peek.return_value=(None,panel(),'confirm')
        for n in [0,1]:
            with patch.object(lantern,'read',return_value=[(str(n),.99)]),patch('time.sleep'):
                with self.assertRaisesRegex(RuntimeError,'茶壶'):
                    teapot.set_tea(dev,True,2,lambda a:n==0)
        dev.run.assert_not_called()

    def test_check_then_toggle_only_the_required_segment(self):
        dev=Mock()
        frames=[((None,panel(),'confirm'),teapot.Control(teapot.TEAM_BUTTON,k,False))
                for k in (False,True,True,False)]
        with patch.object(teapot,'observe',side_effect=frames),patch.object(teapot,'stock',return_value=3), \
                patch.object(teapot,'_tap') as tap,patch.object(teapot,'_wait_after') as after:
            after.side_effect=[frames[1][1],frames[-1][1]]
            for wanted in (True,True,False,False):teapot.set_tea(dev,wanted,3,None)
            self.assertEqual([args[2].enabled for args,_ in tap.call_args_list],[False,True])

    def test_guarded_switch_never_retries_unknown_modal(self):
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.return_value=(None,panel(),'confirm')
        control=teapot.Control(teapot.TEAM_BUTTON,False,False)
        with patch.object(teapot,'observe',return_value=(None,control)),patch('time.sleep'):
            dev.peek.return_value=(None,panel('on'),'confirm')
            with self.assertRaisesRegex(RuntimeError,'变化'):teapot.apply_control(dev,control,True)
        dev.run.assert_called_once_with('shell','input','tap',884,679)

    def test_no_outfit_click_outside_selection_page(self):
        dev=Mock()
        a=panel()
        dev.wait.return_value=(None,a,'confirm')
        self.assertFalse(gear.selector(a))
        with patch.object(gear,'resources',return_value=('ABC',[])):
            with self.assertRaisesRegex(RuntimeError,'关闭出击道具'):gear.master(dev,{})
        dev.run.assert_not_called()

    def placeholders(self,normal,other='',goal='',grand=''):
        slots=[dict(ce='',grand='') for _ in range(6)]
        slots[1].update(ce='其它五星',grand=grand)
        slots[2].update(name='助战',ce='助战礼装')
        slots[3]['ce']=goal
        current={(i,'ce'):'' for i in (1,2,4,5,6)}
        current[2,'ce']=normal
        current[2,'grand']=''
        current[4,'ce']=other
        runner.keep_cards(current,slots)
        desired=runner.desired_cards(slots,3,{2},current,Mock())
        return current,desired

    def test_placeholder_accepts_manual_empty_and_preserves_existing_ce(self):
        for value in ['',runner.REMOVE,'普通礼装','助战礼装']:
            current,desired=self.placeholders(value)
            self.assertEqual(current[2,'ce'],'其它五星' if value else '')
            self.assertEqual(runner.sequence(current,desired),[])
            self.assertNotIn((3,'ce'),desired)

    def test_placeholder_empty_does_not_skip_named_grand_or_other_slots(self):
        current,desired=self.placeholders('',other='午餐',goal='午餐',grand='检查报告')
        self.assertEqual(runner.sequence(current,desired),[((2,'grand'),'','检查报告')])

    def test_placeholder_conflict_clears_and_named_target_gets_card(self):
        current,desired=self.placeholders(runner.Conflict('午餐'),runner.Conflict('午餐'),'午餐')
        moves=runner.sequence(current,desired)
        self.assertEqual(desired[2,'ce'],'')
        self.assertEqual(moves[0][0],(2,'ce'))
        self.assertTrue(all(new not in runner.PLACEHOLDERS for _,_,new in moves))
        for key,old,new in moves:current[key]=new
        self.assertEqual(current,desired)
        self.assertEqual(current[4,'ce'],'午餐')

    def test_placeholder_yields_to_named_target_before_search(self):
        current,desired=self.placeholders('午餐',goal='午餐')
        self.assertEqual(runner.transfer.candidate(current,desired,3,{2}),((2,'ce'),(4,'ce')))
        self.assertEqual(desired[2,'ce'],'')
        self.assertEqual(runner.sequence(current,desired),[((2,'ce'),'午餐',''),((4,'ce'),'','午餐')])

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
