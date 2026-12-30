"""仅使用模拟截图和内存操作，覆盖快速换装与保留的保护条件。"""
from unittest import TestCase
from unittest.mock import Mock, patch
import numpy as np

import runner as r


A,B=(1,'ce'),(2,'ce')
X,Y='甲卡'+r.MLB,'乙卡'+r.MLB
IDS=['1','2','@support','4','5','6']
EDIT=(b'',object(),'edit')


class BatchEquipment(TestCase):
    def setUp(self):
        self.dev=Mock(batch_formation=True,support=3,own_only=True,single_ce_quest=True)
        self.dev.cancelled.return_value=False
        self.support=self.enterContext(patch.object(r.vision,'_support',return_value=3))
        self.roster=self.enterContext(patch.object(r,'roster',return_value=IDS))
        self.card=self.enterContext(patch.object(r,'_card',return_value=''))
        self.enterContext(patch.object(r,'visible_warnings',return_value=set()))
        a=np.zeros((720,1280,3),np.uint8)
        for x in (1056,1187):
            a[280:325,x:x+21]=(210,164,39)
        self.page=(b'',a,'ce')
        self.hit=dict(x=158,y=430,id='100',name='乙卡',mlb=True,current=False,available=True)

    def test_single_slot_replans_from_visible_cards_then_checks_at_end(self):
        prior={(n,'ce'):'' for n in (1,2,4,5,6)}
        original=[*IDS[:5],'7']
        self.assertEqual(r.read_editor(self.dev,EDIT,IDS,prior,original),(EDIT,prior,set()))
        self.roster.assert_not_called()
        r.read_editor(self.dev,EDIT,IDS,observed_ids=IDS)
        self.roster.assert_not_called()
        with self.assertRaisesRegex(RuntimeError,'目标不符'):
            r.read_editor(self.dev,EDIT,IDS,observed_ids=original)
        r.read_editor(self.dev,EDIT,IDS)
        self.roster.assert_called_once()
        # 取消转移后的回退路径显式标记需复读的位置。
        r.read_editor(self.dev,EDIT,IDS,prior,[None,*IDS[1:]])
        self.assertEqual(self.roster.call_count,2)

    def test_regular_install_defers_to_final_read(self):
        self.dev.act.side_effect=[self.page,self.page,EDIT]
        with patch.object(r.filters,'equips',return_value=self.page), \
             patch.object(r.ce,'first_choice',return_value=self.hit) as lookup, \
             patch.object(r.ce,'preview_ce') as preview,patch.object(r.ce,'inspect_ce') as after:
            self.assertIs(r.change_card(self.dev,EDIT,A,X,Y,IDS,set()),EDIT)
        self.roster.assert_not_called()
        self.card.assert_not_called()
        lookup.assert_called_once_with(self.page[1],Y,'available')
        preview.assert_not_called()
        after.assert_not_called()
        self.assertEqual(self.dev.act.call_args_list[1].kwargs['card'],(Y,'available'))
        self.assertEqual(self.dev.act.call_args_list[-1].args[1],(1129,302))

    def test_crown_keeps_dialog_and_reward_column_guard(self):
        self.dev.single_ce_quest=False
        dialog=(b'',object(),'dialog')
        reward=(*self.page[:2],'reward')
        self.dev.act.side_effect=[dialog,reward,dialog,EDIT]
        with patch.object(r,'_crowns',return_value={1}), \
             patch.object(r.ce,'_grand_dialog',return_value=True) as guard, \
             patch.object(r.ce,'inspect_grand') as read, \
             patch.object(r,'choose_card',return_value=dialog):
            r.change_card(self.dev,EDIT,(1,'grand'),X,Y,IDS,{1})
        self.assertEqual(guard.call_count,2)
        self.assertEqual(self.dev.act.call_args_list[1].args[1:],((890,306),('reward',)))
        read.assert_not_called()

    def grand_setup(self,*pairs,crowns=(1,3)):
        self.dev.single_ce_quest=False
        self.dev.grand_changed=False
        self.dev.fitted_grand={}
        self.slots=[dict(id=s,name=s,ce='',grand='') for s in IDS]
        self.slots[0].update(ce=X,grand=Y)
        self.slots[2].update(name='助战',ce=X,grand=Y)
        self.dialog=(b'',object(),'dialog')
        self.reward=(*self.page[:2],'reward')
        self.enterContext(patch.object(r,'_crowns',return_value=set(crowns)))
        self.enterContext(patch.object(r.ce,'_grand_dialog',return_value=True))
        self.pair=self.enterContext(patch.object(r,'_grand_pair',side_effect=pairs))

    def test_already_matching_grand_opens_once_even_on_final_team_read(self):
        self.grand_setup(dict(ce=X,grand=Y))
        self.dev.act.side_effect=[self.dialog,EDIT]
        _,cards,crowns=r.fit_grand(self.dev,EDIT,IDS,self.slots)
        self.assertEqual(crowns,{1,3})
        self.assertEqual((cards[A],cards[1,'grand']),(X,Y))
        self.assertFalse(any(n==3 for n,k in cards))
        self.assertEqual(r.read_editor(self.dev,EDIT,IDS,slots=self.slots)[1],cards)
        self.assertFalse(self.dev.grand_changed)
        self.pair.assert_called_once()
        self.assertEqual([c.args[1] for c in self.dev.act.call_args_list],[(134,475),(439,561)])

    def test_both_grand_columns_share_panel_and_one_postcheck(self):
        self.grand_setup(dict(ce='',grand=''),dict(ce=X,grand=Y))
        second=(b'',object(),'dialog')
        last=(b'',object(),'dialog')
        self.dev.act.side_effect=[self.dialog,self.page,self.reward,EDIT]
        with patch.object(r,'choose_card',side_effect=[second,last]) as choose:
            _,cards,_=r.fit_grand(self.dev,EDIT,IDS,self.slots)
        self.assertEqual([c.args[1:] for c in choose.call_args_list],
                         [(self.page,'',X,True),(self.reward,'',Y,True)])
        self.assertEqual(r.read_editor(self.dev,EDIT,IDS,slots=self.slots)[1],cards)
        self.assertTrue(self.dev.grand_changed)
        self.assertEqual([c.args[0] for c in self.pair.call_args_list],[self.dialog,last])
        self.assertEqual([c.args[:2] for c in self.dev.act.call_args_list],
                         [(EDIT,(134,475)),(self.dialog,(390,306)),(second,(890,306)),(last,(839,561))])

    def test_grand_swap_releases_first_before_filling_both_in_one_panel(self):
        self.grand_setup(dict(ce=Y,grand=X),dict(ce=X,grand=Y))
        self.dev.act.side_effect=[self.dialog,self.page,self.reward,self.page,EDIT]
        with patch.object(r,'choose_card',return_value=self.dialog) as choose:
            r.fit_grand(self.dev,EDIT,IDS,self.slots)
        self.assertEqual([c.args[2:4] for c in choose.call_args_list],[(Y,''),(X,Y),('',X)])
        self.assertEqual(self.pair.call_count,2)

    def test_move_reward_into_empty_normal_does_not_remove_empty_card(self):
        self.grand_setup(dict(ce='',grand=X),dict(ce=X,grand=''))
        self.slots[0]['grand']=''
        self.dev.act.side_effect=[self.dialog,self.reward,self.page,EDIT]
        with patch.object(r,'choose_card',return_value=self.dialog) as choose:
            r.fit_grand(self.dev,EDIT,IDS,self.slots)
        self.assertEqual([c.args[2:4] for c in choose.call_args_list],[(X,''),('',X)])

    def test_same_card_twice_only_uses_movable_copy_once(self):
        self.grand_setup(dict(ce='',grand=''),dict(ce=X,grand=X))
        self.slots[0]['grand']=X
        self.card.side_effect=lambda image,n,**kw:X if n==2 else ''
        self.dev.act.side_effect=[self.dialog,self.page,self.reward,EDIT]
        with patch.object(r,'choose_card',return_value=self.dialog) as choose, \
             patch.object(r.components,'has_ocr',return_value=True),patch.object(r,'_names'), \
             patch.object(r.transfer,'parties',return_value=('乙','甲')), \
             patch.object(r,'transfer_selection',return_value=(self.dialog,True)) as move:
            r.fit_grand(self.dev,EDIT,IDS,self.slots)
        move.assert_called_once()
        choose.assert_called_once_with(self.dev,self.reward,'',X,True)
        self.assertEqual(r.sequence({A:X,B:''},{A:X,B:X}),[(B,'',X)])

    def test_rejected_second_transfer_leaves_first_column_in_place(self):
        self.grand_setup(dict(ce='',grand=''),dict(ce=X,grand=''))
        self.card.side_effect=lambda image,n,**kw:Y if n==2 else ''
        transfer=(*self.reward[:2],'transfer')
        second=(b'',object(),'dialog')
        self.dev.act.side_effect=[self.dialog,self.page,self.reward,transfer,self.reward,second,EDIT]
        with patch.object(r,'choose_card',return_value=second), \
             patch.object(r.components,'has_ocr',return_value=True),patch.object(r,'_names'), \
             patch.object(r.transfer,'parties',return_value=('乙','甲')), \
             patch.object(r,'find_card',return_value=(self.reward,self.hit)), \
             patch.object(r.transfer,'matches',return_value=False), \
             patch.object(r,'check_preview'),patch('diagnostics.incident'):
            _,cards,_=r.fit_grand(self.dev,EDIT,IDS,self.slots)
        self.assertEqual((cards[A],cards[1,'grand'],cards[B]),(X,'',Y))
        self.assertNotIn(1,self.dev.fitted_grand)
        self.assertEqual([c.args[1] for c in self.dev.act.call_args_list],
                         [(134,475),(390,306),(890,306),(158,430),(439,563),(87,40),(839,561)])

    def test_unread_grand_uses_same_occupied_hit_and_still_checks_parties(self):
        self.grand_setup(crowns=(1,2,3))
        self.slots[0]['ce']=''
        hit=dict(self.hit,equipped=True,available=False,score=.964)
        popup=(*self.reward[:2],'transfer')
        self.dev.act.side_effect=[self.reward,popup,self.reward,self.dialog]
        with patch.object(r.filters,'equips',return_value=self.reward), \
             patch.object(r.ce,'find_ce',return_value=[hit]) as scan, \
             patch.object(r.components,'has_ocr',return_value=True),patch.object(r,'_names'), \
             patch.object(r.transfer,'parties',return_value=('乙','甲')), \
             patch.object(r.transfer,'matches',return_value=True) as match:
            self.pair.side_effect=[dict(ce='',grand=Y)]
            _,actual,changed=r._fit_columns(self.dev,self.dialog,1,IDS,self.slots,{},dict(ce='',grand=''),[2])
        self.assertTrue(changed)
        self.assertEqual(actual,dict(ce='',grand=Y))
        scan.assert_called_once_with(self.reward[1],Y)
        match.assert_called_once_with(popup[1],(('乙',),'甲'),self.dev.log)
        self.assertEqual(self.dev.act.call_args_list[1].kwargs['card'],(Y,'transfer'))
        self.assertIn('匹配分 0.964',str(self.dev.log.call_args_list))

    def test_support_crown_alone_does_not_open_any_panel(self):
        self.grand_setup(crowns=(3,))
        self.slots[0]['grand']=''
        _,cards,_=r.fit_grand(self.dev,EDIT,IDS,self.slots)
        self.assertFalse(any(n==3 or k=='grand' for n,k in cards))
        self.dev.act.assert_not_called()
        self.pair.assert_not_called()

    def test_batch_does_not_bypass_page_slot_or_card_guards(self):
        for key in ((3,'ce'),(1,'bond'),(1,'grand')):
            with self.assertRaises(RuntimeError):
                r.change_card(self.dev,EDIT,key,X,Y,IDS,set())
        self.support.return_value=2
        with self.assertRaisesRegex(RuntimeError,'助战'):
            r.change_card(self.dev,EDIT,A,X,Y,IDS,set())
        for bad in [dict(mlb=None),dict(name='甲卡'),dict(current=True)]:
            with self.assertRaisesRegex(RuntimeError,'满破'):
                r.confirm_selection(self.dev,self.page,dict(self.hit,**bad),Y,False)
        with self.assertRaisesRegex(RuntimeError,'列表已变化'):
            r.confirm_selection(self.dev,EDIT,self.hit,Y,False)
        self.dev.act.assert_not_called()

    def test_conflict_still_checks_empty_before_and_after_removal(self):
        self.assertIs(r.change_card(self.dev,EDIT,A,r.Conflict(X),'',IDS,set()),EDIT)
        self.dev.act.assert_not_called()
        self.card.return_value=X
        self.dev.act.return_value=self.page
        with patch.object(r,'choose_card',return_value=EDIT), \
             patch.object(r.ce,'inspect_ce',return_value=dict(recognized=False)):
            with self.assertRaisesRegex(RuntimeError,'未生效'):
                r.change_card(self.dev,EDIT,A,r.Conflict(X),'',IDS,set())

    def transfer(self,current,desired,*,moved=True,readback=None):
        def change(dev,frame,key,old,new,ids,crowns,*,moving=None):
            return (frame,moved) if moving else frame
        with patch.object(r,'change_card',side_effect=change) as change_mock, \
             patch.object(r,'reread',return_value=(EDIT,readback)) as reread, \
             patch.object(r,'_names',return_value={'甲':'1','乙':'2'}), \
             patch.object(r.components,'has_ocr',return_value=True):
            r.equip_plan(self.dev,EDIT,current,desired,IDS,set(),None)
        return change_mock,reread

    def test_transfer_to_empty_no_secondary_read(self):
        change,read=self.transfer({A:X,B:''},{A:'',B:X})
        change.assert_called_once()
        read.assert_not_called()
        self.card.assert_not_called()

    def test_transfer_to_occupied_distinguishes_swap_and_empty(self):
        for observed,steps in ((Y,1),('',2)):
            self.card.return_value=observed
            change,read=self.transfer({A:X,B:Y},{A:Y,B:X})
            self.card.assert_called_once_with(EDIT[1],1)
            self.card.reset_mock()
            read.assert_not_called()
            self.assertEqual(change.call_count,steps)
            if steps==2:
                self.assertEqual(change.call_args.args[2:5],(A,'',Y))

    def test_stale_source_gets_one_frame_without_repeating_transfer(self):
        self.dev.snap.return_value=EDIT
        self.card.side_effect=[X,'']
        change,read=self.transfer({A:X,B:Y},{A:Y,B:X})
        self.dev.snap.assert_called_once()
        self.assertEqual(change.call_count,2)
        self.assertEqual(change.call_args.args[2:5],(A,'',Y))
        read.assert_not_called()

    def test_glow_on_neighbour_only_rereads_obscured_slot(self):
        self.dev.snap.return_value=EDIT
        self.card.side_effect=[X,Y,r.REMOVE,'','',X]
        _,result,_=r.read_editor(self.dev,EDIT,IDS)
        self.assertEqual(result[(4,'ce')],X)
        self.dev.snap.assert_called_once()
        self.dev.act.assert_not_called()
        self.assertEqual(self.card.call_count,6)

    def test_transfer_unknown_rechecks_and_cancel_requires_unchanged(self):
        self.card.return_value=None
        _,read=self.transfer({A:X,B:Y},{A:Y,B:X},readback={A:Y,B:X})
        read.assert_called_once()
        with self.assertRaisesRegex(RuntimeError,'取消转移'):
            self.transfer({A:X,B:''},{A:'',B:X},moved=False,readback={A:'',B:X})

    def test_batch_transfer_never_confirms_mismatched_dialog(self):
        transfer=(*self.page[:2],'transfer')
        self.dev.act.side_effect=[transfer,self.page,EDIT]
        with patch.object(r,'find_card',return_value=(self.page,self.hit)), \
             patch.object(r.transfer,'matches',return_value=False) as matches, \
             patch.object(r,'check_preview'),patch('diagnostics.incident'):
            self.assertEqual(r.transfer_selection(self.dev,self.page,X,Y,False,('甲','乙')),(EDIT,False))
        matches.assert_called_once()
        self.assertEqual([c.args[1] for c in self.dev.act.call_args_list],[(158,430),(439,563),(87,40)])
