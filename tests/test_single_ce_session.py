"""同任务只复用普通关卡的栏位类型，每次仍读取整队礼装。"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import runner as r


class SingleCeSession(unittest.TestCase):
    def setUp(self):
        self.im=np.zeros((720,1280,3),np.uint8)
        self.confirm=(b'team',self.im,'confirm')
        self.listing=(b'list',self.im,'ce')
        self.edit=(b'edit',self.im,'edit')
        self.ids=['1','2','@support','4','5','6']
        self.slots=[dict(name=s,id=s,ce='',grand='') for s in self.ids]
        self.slots[2].update(name='助战',id='')
        self.session={'bond':{'ce':True}}
        self.quest=dict(name='剑骑极级',ap=20,id=1)
        self.logs=[]
        self.crowns={1,2,3}
        self.visible={}
        self.enterContext(patch.object(r,'targets',side_effect=lambda step,cfg:(self.slots,{2:'@support'},3)))
        self.enterContext(patch.object(r.vision,'_support',return_value=3))
        self.enterContext(patch.object(r,'roster',side_effect=lambda *args:list(self.ids)))
        self.enterContext(patch.object(r,'_crowns',side_effect=lambda im:set(self.crowns)))
        self.enterContext(patch.object(r,'visible_warnings',return_value=set()))
        self.card=self.enterContext(patch.object(r,'_card',side_effect=lambda im,n,**kw:self.visible.get(n,'')))
        self.equip=self.enterContext(patch.object(r,'equip_plan',side_effect=self.change))
        self.marker=self.enterContext(patch.object(r,'_bond_phase',return_value=False))
        self.enterContext(patch.object(r,'_grand_pair',side_effect=AssertionError('未预期的冠位三栏')))

    def change(self,dev,frame,current,desired,ids,crowns,slots):
        self.assertEqual(crowns,set())
        self.visible={n:v for (n,k),v in desired.items()}
        return self.edit

    def run_segment(self,*,cancel=False,allow=True,own=True):
        step=dict(slots=self.slots,_forms_ok=True,_own_only=own,
                  _ce_session=self.session,_ds_quest=self.quest)
        dev=SimpleNamespace(log=self.logs.append,cancelled=lambda:cancel,
                            wait=Mock(return_value=self.confirm),guard=Mock(),
                            act=Mock(side_effect=[self.listing,self.confirm,self.confirm]))
        self.dev=dev
        return r.prepare(step,{},dev.log,dev.cancelled,session_device=dev,apply=allow)

    def test_one_probe_across_new_devices_and_other_members(self):
        self.run_segment()
        self.assertEqual(self.dev.act.call_count,2)
        self.assertIn('single_ce',self.session)
        self.ids[3]='7'
        self.slots[3].update(id='7',name='7')
        for _ in range(3):
            self.card.reset_mock()
            result=self.run_segment()
            self.assertTrue(result['same'])
            self.dev.act.assert_not_called()
            self.assertEqual([x.args[1] for x in self.card.call_args_list],[1,2,4,5,6])
        self.assertEqual(self.session['bond'],{'ce':True})

    def test_fresh_card_is_adjusted_and_verified_even_on_cache_hit(self):
        self.run_segment()
        self.card.reset_mock()
        self.visible[1]='原卡'
        self.slots[0]['ce']='新卡'
        # 命中时不走列表，唯一一次 act 为编制页「决定」。
        with patch.object(r.FormationTask,'verify_and_save',autospec=True,
                          side_effect=r.FormationTask.verify_and_save) as audit:
            orig=self.change
            def change(dev,*args):
                dev.act.side_effect=[self.confirm]
                return orig(dev,*args)
            self.equip.side_effect=change
            result=self.run_segment()
            audit.assert_called_once()
        self.equip.assert_called_once()
        self.assertEqual(result['cards'][1,'ce'],'新卡')
        self.assertEqual([x.args[1] for x in self.card.call_args_list].count(1),2)
        self.dev.act.assert_called_once()
        self.assertTrue(self.dev.act.call_args.kwargs['save'])

    def test_quest_crown_or_badge_change_forces_new_probe(self):
        self.run_segment()
        def check():
            self.run_segment()
            self.assertEqual(self.dev.act.call_count,2)
        self.quest['id']=2
        check()
        self.quest['name']='新关卡'
        check()
        self.ids[0]='8'
        self.slots[0].update(id='8',name='8')
        check()
        self.crowns.remove(2)
        check()
        self.marker.return_value=True
        check()
        self.marker.return_value=False
        self.session={}
        check()
        self.quest=None
        check()
        check()
        self.assertNotIn('single_ce',self.session)

    def test_cancel_or_reward_request_invalidates_stale_mode(self):
        self.run_segment()
        with self.assertRaisesRegex(RuntimeError,'停止'):
            self.run_segment(cancel=True)
        self.assertNotIn('single_ce',self.session)
        self.run_segment()
        self.slots[0]['grand']='报酬栏'
        with self.assertRaisesRegex(RuntimeError,'计划有报酬提升礼装'):
            self.run_segment()
        self.assertEqual(self.dev.act.call_count,2)
        self.assertNotIn('single_ce',self.session)
        self.slots[0]['grand']=''
        self.run_segment()
        self.assertEqual(self.dev.act.call_count,2)

    def test_readonly_and_failed_verification_do_not_seed_cache(self):
        self.run_segment()
        with patch.object(r,'read_cards',side_effect=RuntimeError('复核失败')):
            with self.assertRaisesRegex(RuntimeError,'复核失败'):
                self.run_segment()
        self.assertNotIn('single_ce',self.session)
        self.run_segment()
        self.assertEqual(self.dev.act.call_count,2)
        with patch.object(r,'read_cards',return_value=(
                self.confirm,{(n,'ce'):'' for n in (1,2,4,5,6)},set())):
            self.run_segment(allow=False)
        self.dev.act.assert_not_called()
        self.assertNotIn('single_ce',self.session)
