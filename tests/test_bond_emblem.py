import unittest
from itertools import count, cycle
from unittest.mock import Mock, patch
from types import SimpleNamespace

import numpy as np
import runner as r


class BondEmblemTests(unittest.TestCase):
    def scene(self,kind='',slot=1,bg=90):
        a=np.full((720,1280,3),bg,np.uint8)
        x=r.ce._SLOTS[slot-1]
        if kind=='blue':
            a[441:465,x+7:x+29]=r.filters.REF['emblem']
        if kind=='sword':
            sword=r.filters.REF['emblem_sword']
            m=sword.any(axis=2)
            a[440:469,x+4:x+34][m]=sword[m]
        return a

    def test_both_badges_over_light_and_dark_cards(self):
        for bg in (5,245):
            for kind in ('blue','sword'):
                for slot in range(1,7):
                    a=self.scene(kind,slot,bg)
                    self.assertTrue(r._bond_phase(a,{slot}))
                    self.assertFalse(r._bond_phase(a,set(range(1,7))-{slot}))

    def test_color_alone_and_partial_badge_rejected(self):
        a=self.scene('sword')
        a[440:460,44:74]=[5,110,230]
        self.assertFalse(r._bond_phase(a,{1}))
        a[:]=[10,123,235]
        self.assertFalse(r._bond_phase(a,{1}))

    def test_phase_order_and_single_flash(self):
        for kind in ('blue','sword'):
            ce,marker,grand=[(None,self.scene(k),'confirm') for k in ('',kind,'')]
            frames=[(t,f,r._bond_phase(f[1],{1})) for t,f in
                    [(0,ce),(.5,ce),(2,marker),(2.5,marker),(4,grand),(4.5,grand)]]
            groups=r._phase_groups(frames,{1})
            self.assertIs(groups['ce'][1],ce)
            self.assertIs(groups['grand'][1],grand)
            self.assertFalse(r._phase_groups(frames[:3]+frames[4:],{1}))

    def test_missing_badge_reports_counts_without_guessing(self):
        frame=(None,self.scene('sword',2),'confirm')
        logs=[]
        dev=SimpleNamespace(support=2,own_only=True,peek=lambda:frame,
                            cancelled=lambda:False,log=logs.append)
        clock=SimpleNamespace(monotonic=iter([0,1,26]).__next__,sleep=lambda _:None)
        with patch.object(r,'time',clock),patch.object(r,'_crowns',return_value={1,2}), \
                patch.object(r.vision,'_support',return_value=2):
            with self.assertRaisesRegex(RuntimeError,'未识别到冠位牵绊徽章'):
                r.read_cards(dev,frame,[],[{}]*6)
        self.assertIn('采样 2 帧，牵绊徽章 0 帧',logs[-1])


class SingleCardQuestTests(unittest.TestCase):
    """普通关卡保留冠位卡框，但点通常礼装会直接进入列表。"""
    def setUp(self):
        self.ids=['1','2','@support','4','5','6']
        self.slots=[dict(ce='',grand='') for _ in self.ids]
        self.cards={(n,'ce'):f'通常{n}' for n in (1,2,4,5,6)}
        image=np.full((720,1280,3),90,np.uint8)
        self.frame=(b'team',image,'confirm')
        self.listing=(b'list',image,'ce')
        self.dialog=(b'dialog',image,'dialog')
        self.dev=SimpleNamespace(support=3,own_only=True,inspect_dialogs=True,
                                 peek=lambda:self.frame,cancelled=lambda:False,
                                 log=Mock(),act=Mock(side_effect=[self.listing,self.frame]))
        def mock(obj,name,**kwargs):
            p=patch.object(obj,name,**kwargs)
            self.addCleanup(p.stop)
            return p.start()
        mock(r,'time',new=SimpleNamespace(monotonic=count().__next__,sleep=lambda _:None))
        mock(r.vision,'_support',return_value=3)
        self.roster=mock(r,'roster',return_value=self.ids)
        self.crowns=mock(r,'_crowns',return_value={1,3})
        mock(r,'_card',side_effect=lambda a,n,*,own:self.cards[n,'ce'])
        self.inspect=mock(r.ce,'inspect_grand',side_effect=AssertionError('普通列表不能当作三栏弹窗'))

    def read(self):
        return r.read_cards(self.dev,self.frame,self.ids,self.slots)

    def test_direct_list_returns_to_confirm_and_reuses_single_slot_for_same_run(self):
        for _ in range(2):
            frame,cards,crowns=self.read()
            self.assertIs(frame,self.frame)
            self.assertEqual((cards,crowns),(self.cards,set()))
        self.assertTrue(self.dev.single_ce_quest)
        self.assertEqual([c.args[1:] for c in self.dev.act.call_args_list],
                         [((r.CENTERS[0],475),('dialog','ce')),((87,40),('confirm',))])
        self.inspect.assert_not_called()

    def test_direct_list_does_not_create_a_requested_reward_slot(self):
        self.slots[0]['grand']='计划报酬'
        _,cards,crowns=self.read()
        self.assertNotIn((1,'grand'),cards)
        desired=r.desired_cards(self.slots,3,crowns,cards,self.dev.log)
        with self.assertRaisesRegex(RuntimeError,'礼装栏不一致'):
            r.sequence(cards,desired)

    def test_first_crown_added_in_editor_can_return_from_regular_list(self):
        edit=(b'edit',self.frame[1],'edit')
        self.dev.act.side_effect=[self.listing,edit]
        with patch.object(r,'visible_warnings',return_value=set()):
            frame,cards,crowns=r.read_editor(self.dev,edit,self.ids,slots=self.slots)
        self.assertIs(frame,edit)
        self.assertEqual((cards,crowns),(self.cards,set()))
        self.assertEqual(self.dev.act.call_count,2)
        self.assertTrue(self.dev.single_ce_quest)
        self.inspect.assert_not_called()

    def test_return_rejects_changed_lineup_or_crown_frame(self):
        for changed in ('roster','crowns'):
            with self.subTest(changed=changed):
                self.dev.act.side_effect=[self.listing,self.frame]
                self.roster.side_effect=[self.ids,['9',*self.ids[1:]] if changed=='roster' else self.ids]
                self.crowns.return_value={1,3} if changed=='roster' else {2,3}
                with self.assertRaisesRegex(RuntimeError,'队伍或栏位类型改变'):
                    r.dialog_cards(self.dev,self.frame,self.ids,self.slots,{1,3})
                self.assertFalse(getattr(self.dev,'single_ce_quest',False))

    def test_read_only_static_frame_has_no_input_or_cached_single_slot(self):
        self.dev.inspect_dialogs=False
        _,cards,crowns=self.read()
        self.assertEqual((cards,crowns),(self.cards,set()))
        self.assertFalse(getattr(self.dev,'single_ce_quest',False))
        self.assertEqual(r._equip_crowns(self.dev,self.frame[1]),{1,3})
        self.dev.act.assert_not_called()

    def test_read_only_static_frame_cannot_verify_reward_or_changed_lineup(self):
        self.dev.inspect_dialogs=False
        self.slots[0]['grand']='计划报酬'
        with self.assertRaisesRegex(RuntimeError,'未识别到冠位牵绊徽章'):
            self.read()
        self.slots[0]['grand']=''
        self.roster.return_value=['9',*self.ids[1:]]
        with self.assertRaisesRegex(RuntimeError,'无法核实当前可见'):
            self.read()
        self.dev.act.assert_not_called()

    def test_read_only_unmarked_changing_cards_are_not_static(self):
        self.dev.inspect_dialogs=False
        other=self.frame[1].copy()
        x=r.ce._SLOTS[0]
        other[447:506,x+36:x+156]=140
        self.dev.peek=cycle([self.frame,(b'other',other,'confirm')]).__next__
        with self.assertRaisesRegex(RuntimeError,'未识别到冠位牵绊徽章'):
            self.read()
        self.dev.act.assert_not_called()

    def test_grand_dialog_still_reads_both_cards_and_cancels(self):
        self.dev.act.side_effect=[self.dialog,self.frame]
        self.inspect.side_effect=None
        card=dict(recognized=True,empty=False,mlb=True)
        self.inspect.return_value=dict(dialog=True,ce=dict(card,name='通常'),grand=dict(card,name='报酬'))
        _,cards,crowns=self.read()
        self.assertEqual(crowns,{1,3})
        self.assertEqual(cards,{**self.cards,(1,'ce'):'通常'+r.MLB,(1,'grand'):'报酬'+r.MLB})
        self.assertEqual(self.dev.act.call_args.args[1:],((439,561),('confirm',)))
        self.assertFalse(getattr(self.dev,'single_ce_quest',False))

    def test_batch_single_owned_crown_reads_both_without_waiting_and_returns_fresh_frame(self):
        self.dev.batch_formation=True
        self.slots[0]['grand']='报酬'+r.MLB
        fresh=(b'after',self.frame[1].copy(),'confirm')
        self.dev.peek=Mock(side_effect=AssertionError('不应等待轮显'))
        self.dev.act.side_effect=[self.dialog,fresh]
        self.inspect.side_effect=None
        card=dict(recognized=True,empty=False,mlb=True)
        self.inspect.return_value=dict(dialog=True,ce=dict(card,name='通常'),grand=dict(card,name='报酬'))
        frame,cards,crowns=self.read()
        self.assertIs(frame,fresh)
        self.assertEqual(crowns,{1,3})
        self.assertEqual(cards,{**self.cards,(1,'ce'):'通常'+r.MLB,(1,'grand'):'报酬'+r.MLB})
        self.assertEqual([c.args[1:] for c in self.dev.act.call_args_list],
                         [((r.CENTERS[0],475),('dialog','ce')),((439,561),('confirm',))])

    def test_batch_single_owned_crown_respects_cancellation_support_and_roster(self):
        self.dev.batch_formation=True
        self.dev.cancelled=lambda:True
        with self.assertRaisesRegex(RuntimeError,'已停止'):
            self.read()
        self.dev.cancelled=lambda:False
        with patch.object(r.vision,'_support',return_value=2),self.assertRaisesRegex(RuntimeError,'助战标记'):
            self.read()
        self.roster.return_value=['9',*self.ids[1:]]
        with self.assertRaisesRegex(RuntimeError,'从者已变化'):
            self.read()
        self.dev.act.assert_not_called()

    def test_batch_keeps_rotation_for_multiple_crowns_support_or_readonly(self):
        self.dev.batch_formation=True
        self.dev.peek=Mock(side_effect=RuntimeError('开始采样'))
        for own_only,inspect,crowns in [(True,True,{1,2,3}),(False,True,{1}),(True,False,{1})]:
            self.dev.own_only=own_only
            self.dev.inspect_dialogs=inspect
            self.crowns.return_value=crowns
            with self.assertRaisesRegex(RuntimeError,'开始采样'):
                self.read()
        self.dev.act.assert_not_called()
