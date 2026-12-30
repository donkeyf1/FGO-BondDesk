import unittest
from unittest.mock import patch, Mock
import numpy as np
import runner as r
import transfer as t

A,B=(1,'ce'),(2,'ce')
X,Y='甲卡'+r.MLB,'乙卡'+r.MLB


class Transfers(unittest.TestCase):
    @patch('cevision.transfer_dialog',return_value=True)
    @patch('lantern.read')
    def test_ascension_both_directions(self,ocr,dialog):
        a=np.full((720,1280,3),255,dtype=np.uint8)
        ids=['4000100','@support','800100','303000','202000','900100']
        names={'Ｕ－奥尔加玛丽':'4000100','帕尔瓦蒂':'303000','伊什塔尔':'202000'}
        alt='奥尔加玛丽·阿尼姆斯菲亚'
        for src,dst,left,right in [(4,1,'帕尔瓦蒂',alt),(1,5,alt,'伊什塔尔')]:
            def expected(mapping):
                return t.parties(mapping,ids,(src,'ce'),(dst,'grand'),2)
            pair=expected(names)
            lines=['装备概念礼装的变更','现在装备中的从者',left,'变更后装备的从者',right,'是否进行所装备的概念礼装的变更？']
            ocr.return_value=[(x,.993) for x in lines]
            self.assertTrue(t.matches(a,pair))
            self.assertFalse(t.matches(a,pair[::-1]))
            self.assertFalse(t.matches(a,expected({**names,alt:'777'})))
            index=lines.index(alt)
            ocr.return_value[index]=(alt,.6)
            self.assertFalse(t.matches(a,pair))
            ocr.return_value[index]=('奥尔加玛丽',.999)
            self.assertFalse(t.matches(a,pair))

    def test_candidate(self):
        start,goal={A:X,B:''},{A:'',B:X}
        self.assertEqual(t.candidate(start,goal,3,set()),(A,B))
        for support in (1,2):
            self.assertIsNone(t.candidate(start,goal,support,set()))
        self.assertIsNone(t.candidate(start,{A:X,B:X},3,set()))
        self.assertIsNone(t.candidate({**start,(4,'ce'):X},{**goal,(4,'ce'):''},3,set()))
        for k,crowns,ok in [((1,'grand'),{1},False),((2,'grand'),set(),False),((2,'grand'),{2},True),((2,'bond'),{2},False)]:
            self.assertEqual(bool(t.candidate({A:X,k:''},{A:'',k:X},3,crowns)),ok)

    def test_party_direction(self):
        ids=['1','2','3']
        names={'甲 · 乙':'1','丙':'2'}
        self.assertEqual(t.parties(names,ids,A,B,3),('甲乙','丙'))
        self.assertIsNone(t.parties(names,ids,A,B,1))
        self.assertIsNone(t.parties(dict(names,甲乙='3'),ids,A,B,3))
        self.assertIsNone(t.parties(dict(names,丙别名='2'),ids,A,B,3))

    @patch('cevision.transfer_dialog',return_value=True)
    @patch('lantern.read')
    def test_exact_dialog(self,ocr,dialog):
        a=np.full((720,1280,3),255,dtype=np.uint8)
        lines=['装备概念礼装的变更','现在装备中的从者','甲 · 乙','变更后装备的从者','丙','是否进行所装备的概念礼装的变更？']
        ocr.return_value=[(x,.99) for x in lines]
        self.assertTrue(t.matches(a,('甲乙','丙')))
        self.assertFalse(t.matches(a,('丙','甲乙')))
        ocr.return_value[4]=('丙',.60)
        self.assertFalse(t.matches(a,('甲乙','丙')))
        ocr.side_effect=RuntimeError()
        self.assertFalse(t.matches(a,('甲乙','丙')))

    def test_unknown_dialog(self):
        self.assertFalse(r.ce.transfer_dialog(None))
        self.assertFalse(r.ce.transfer_dialog(np.full((720,1280,3),255,dtype=np.uint8)))

    @patch('cevision.find_ce')
    def test_unique_occupied(self,find):
        hit=dict(equipped=True,current=False,mlb=True)
        for hits in ([],[hit,hit],[dict(hit,mlb=False)],[dict(hit,current=True)],[dict(hit,equipped=False)]):
            find.return_value=hits
            self.assertIsNone(r.ce.first_choice(b'',X,'transfer'))
        find.return_value=[hit]
        self.assertEqual(r.ce.first_choice(b'',X,'transfer'),hit)

    def run_plan(self,cur,goal,observed=None,moved=True,ocr=True):
        dev=Mock(support=3)
        dev.cancelled.return_value=False
        self.ops=[]
        def change(dev,frame,key,old,new,ids,crowns,*,moving=None):
            self.ops.append((key,old,new,bool(moving)))
            return (frame,moved) if moving else frame
        with patch.object(r,'change_card',change),patch.object(r,'reread',return_value=(0,observed)), \
             patch.object(r,'_names',return_value={'甲':'1','乙':'2'}),patch.object(r.components,'has_ocr',return_value=ocr):
            r.equip_plan(dev,0,cur,goal,['1','2','3'],set(),None)

    @patch('runner.check_preview')
    @patch('runner.find_card')
    @patch('transfer.matches',return_value=False)
    def test_decline_before_returning_to_editor(self,matches,find,preview):
        page=(None,None,'reward')
        dialog=(None,None,'dialog')
        home=(None,None,'edit')
        dev=Mock()
        find.return_value=page,dict(x=200,y=400)
        dev.act.side_effect=[(None,None,'transfer'),page,dialog,home]
        self.assertEqual(r.transfer_selection(dev,page,X,Y,True,('甲','乙')),(home,False))
        self.assertEqual([c.args[1] for c in dev.act.call_args_list],
                         [(200,400),(439,563),(87,40),(439,561)])
        matches.assert_called_once()
        preview.assert_called_once_with(page,X)

    @patch('runner.check_preview')
    @patch('runner.find_card')
    def test_hidden_card_back_without_choosing(self,find,preview):
        page=(None,None,'ce')
        home=(None,None,'edit')
        find.return_value=page,None
        dev=Mock()
        dev.act.return_value=home
        self.assertEqual(r.transfer_selection(dev,page,X,Y,False,('甲','乙')),(home,False))
        dev.act.assert_called_once_with(page,(87,40),r.HOME,delay=1)

    def test_direct_and_swap(self):
        self.run_plan({A:X,B:''},{A:'',B:X},{A:'',B:X})
        self.assertEqual(self.ops,[(B,'',X,True)])
        self.run_plan({A:X,B:Y},{A:Y,B:X},{A:Y,B:X})
        self.assertEqual(len(self.ops),1)
        self.run_plan({A:X,B:Y},{A:Y,B:X},{A:'',B:X})
        self.assertEqual(self.ops,[(B,Y,X,True),(A,'',Y,False)])

    def test_decline_and_fallback(self):
        start,goal={A:X,B:''},{A:'',B:X}
        self.run_plan(start,goal,start,False)
        self.assertEqual(self.ops,[(B,'',X,True),(A,X,'',False),(B,'',X,False)])
        self.run_plan(start,goal,ocr=False)
        self.assertEqual(self.ops,[(A,X,'',False),(B,'',X,False)])

    def test_decline_replaces_origin_without_extra_unequip(self):
        start,goal={A:X,B:''},{A:Y,B:X}
        self.run_plan(start,goal,start,False)
        self.assertEqual(self.ops,[(B,'',X,True),(A,X,Y,False),(B,'',X,False)])

    def test_decline_unequips_before_swapping_occupied_pair(self):
        start,goal={A:X,B:Y},{A:Y,B:X}
        self.run_plan(start,goal,start,False)
        self.assertEqual(self.ops,[(B,Y,X,True),(A,X,'',False),(B,Y,X,False),(A,'',Y,False)])

    def test_no_second_attempt_if_unexpected(self):
        for moved in (True,False):
            with self.assertRaises(RuntimeError):
                self.run_plan({A:X,B:''},{A:'',B:X},{A:Y,B:X},moved)
            self.assertEqual(len(self.ops),1)

    def test_flashing_conflict(self):
        self.run_plan({A:r.Conflict(X),B:X},{A:X,B:''})
        self.assertEqual(self.ops,[(A,X,'',False),(B,X,'',False),(A,'',X,False)])
