"""Inventory decisions, screen gates and shared per-trigger limits. No device I/O."""
import unittest
from unittest.mock import Mock, patch
from contextlib import ExitStack
import numpy as np
import embers as e
import ember_filter
import bridge
import lantern
import navigation
import overflow


def options(**kw):
    return dict(dict(mode='sell',stars=[5],limit=63,authorized=True),**kw)


class Inventory(unittest.TestCase):
    def test_all_sizes_for_inventory_and_lantern(self):
        import cardlayout
        for first in ('大','中','小'):
            for single in [True,False]:
                def frame(size):
                    a=np.zeros((720,1280,3),np.uint8)
                    tpl=cardlayout.icons()[size]
                    h,w=tpl.shape[:2]
                    a[650:650+h,6:6+w]=tpl
                    return a
                dev=Mock()
                dev.cancelled.return_value=False
                state=[first]
                dev.snap.side_effect=lambda:(None,frame(state[0]),None)
                def tap(*args):
                    self.assertEqual(args[-2:],(30,670))
                    state[0]=cardlayout.NEXT[state[0]]
                dev.run.side_effect=tap
                with patch.object(e,'empty',return_value=not single),patch('time.sleep'):
                    e.layout(dev,lambda a:True,lantern_list=single)
                self.assertEqual(state[0],'小')
                self.assertEqual(dev.run.call_count,{'大':2,'中':1,'小':0}[first])

    def test_after_inventory_loading_can_land_directly_on_quest_list(self):
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.side_effect=[(None,'loading',None),(None,'list',None),(None,'list',None)]
        with patch.object(navigation,'targets'),patch.object(navigation.apguard,'panel',return_value=None),patch.object(navigation,'_check_capacity'),patch.object(navigation,'assist_page',return_value=False),patch.object(navigation,'_action',side_effect=[None,('上次执行的关卡',(444,215)),('上次执行的关卡',(444,215))]),patch.object(navigation,'checked_card',return_value=(None,(444,215))) as check,patch('time.sleep'):
            navigation.back_to_team(dev,{}, {}, {},stop_at_list=True)
            check.assert_called_once()
            with self.assertRaisesRegex(RuntimeError,'缺少从本段'):
                navigation.back_to_team(dev,{}, {}, {})
            dev.run.assert_not_called()

    def test_policy(self):
        self.assertEqual(e.policy(None)['mode'],'stop')
        self.assertFalse(e.policy(None)['authorized'])
        for x in [dict(stars=[]),dict(stars=[3]),dict(stars=[4,4]),dict(stars=[True]),dict(stars=['4']),
                  dict(stars=[4,5,5]),dict(mode='auto'),dict(mode='both',authorized=False),
                  dict(authorized=False),dict(authorized=1),dict(limit=1),dict(limit=False),dict(extra=1)]:
            with self.subTest(x=x),self.assertRaises(RuntimeError):
                e.policy(options(**x))
        self.assertEqual(e.policy(options(mode='both',limit=0,stars=[4,5]))['limit'],0)
        self.assertEqual(e.policy(options(mode='store',authorized=False,limit=105))['limit'],105)

    def test_wrong_star_or_unapproved_cannot_select(self):
        dev=Mock()
        for opts,expected in [(options(stars=[4]),[5]),(options(),[4]),(options(authorized=False),[5]),
                               (options(mode='store'),[5]),(options(),[]),(options(),[5]*22)]:
            with self.assertRaises(RuntimeError):e.sell_batch(dev,opts,expected)
        self.assertFalse(dev.mock_calls)

    def test_nonempty_rare_prism_aborts(self):
        dev=Mock()
        with patch.object(e,'select_batch'),patch.object(e,'near',return_value=False),self.assertRaises(RuntimeError):
            e.sell_batch(dev,options(),[5])
        dev.run.assert_not_called()

    def test_preview_checks_every_thumbnail_and_remaining_grid(self):
        frame=np.zeros((720,1280,3),np.uint8)
        with patch.object(e,'near',return_value=True),patch.object(e,'rarity',return_value=5):
            self.assertTrue(e.preview(frame,[5]*12))
            self.assertFalse(e.preview(frame,[5,4]))
            self.assertFalse(e.preview(frame,[]))
            frame[341:382,1006:1053]=255
            self.assertFalse(e.preview(frame,[5]*12))
        self.assertFalse(e.preview(frame,[5]))

    def test_confirm_grid_bright_experience_stars(self):
        a=np.zeros((720,1280,3),np.uint8)
        for y,star,rank in [(137,'tinyExpFive',5),(244,'tinyExpFiveRow',5),(137,'tinyFourExp',4)]:
            a.fill(0)
            x=231
            for key,u,v in [('tinyGold',x-13,y+37),(star,x if rank==4 else x-6,y+23)]:
                t=e.T[key]
                a[v:v+len(t),u:u+len(t[0])]=t
            with patch.object(e,'portrait',return_value=rank):
                self.assertEqual(e.rarity(a,x,y,True),rank)
            with patch.object(e,'portrait',return_value=9-rank):
                self.assertEqual(e.rarity(a,x,y,True),0)
            a[y+37:]=0
            with patch.object(e,'portrait',return_value=rank):
                self.assertEqual(e.rarity(a,x,y,True),0)

    def test_rechecks_and_stops_if_page_changes(self):
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.side_effect=[(None,True,None),(None,False,None)]
        with self.assertRaises(RuntimeError):e.click(dev,bool,7,8,'preview')
        dev.run.assert_not_called()

    def test_capacities_checked(self):
        for pair in [[(0,3),(3,300)],[(1,3),(3,300)],[(0,3),(1,300)],[(0,300),(300,200)]]:
            with patch.object(e,'ratios',return_value=pair):
                if pair[0]==(0,3) and pair[1]==(3,300):self.assertEqual(e.capacity(None),3)
                else:
                    with self.assertRaises(RuntimeError):e.capacity(None)

    def test_joint_filter_preserves_card_order_and_combined_limit(self):
        for kind in ('sell','store'):
            with ExitStack() as stack:
                def mock(obj,name,value):return stack.enter_context(patch.object(obj,name,return_value=value))
                mock(e,'layout',7)
                mock(e,'capacity',21)
                mock(e,'wait',object())
                mock(e,'near',False)
                choose=mock(ember_filter,'apply',None)
                mock(ember_filter,'reset',None)
                mock(e,'cards',[5,4,5,4,5])
                mock(e,'sell_receipt',None)
                sell=mock(e,'sell_batch',None)
                archive=mock(e,'archive_batch',None)
                self.assertEqual(e.clean_list(Mock(),kind,options(mode=kind,stars=[5,4]),4),(4,False))
                self.assertEqual(choose.call_count,1)
                self.assertEqual(choose.call_args.args[2],[4,5])
                self.assertEqual(sell.call_args.args[2] if kind=='sell' else archive.call_args.args[1],[5,4,5,4])

    def test_empty_four_never_promotes_itself_to_five(self):
        with ExitStack() as stack:
            def mock(obj,name,value):return stack.enter_context(patch.object(obj,name,return_value=value))
            mock(e,'layout',7)
            mock(e,'wait',object())
            mock(e,'near',True)
            choose=mock(ember_filter,'apply',None)
            mock(ember_filter,'reset',None)
            sell=mock(e,'sell_batch',None)
            self.assertEqual(e.clean_list(Mock(),'sell',options(stars=[4]),63),(0,False))
            self.assertEqual(choose.call_args.args[2],[4])
            sell.assert_not_called()

    def test_storage_then_sale_share_limit_only_when_full(self):
        for full,limits in [(True,[63,23]),(False,[63])]:
            dev=Mock()
            dev.cancelled.return_value=False
            dev.snap.return_value=(None,None,None)
            with ExitStack() as stack:
                def mock(obj,name,**kw):return stack.enter_context(patch.object(obj,name,**kw))
                mock(bridge,'state',return_value={'device_running':False})
                mock(overflow,'dismiss')
                mock(lantern,'to_list')
                mock(lantern,'ispage',return_value=True)
                mock(navigation,'last_quest',return_value=(300,200))
                verify=mock(navigation,'checked_card')
                mock(e.time,'sleep')
                mock(e,'branch')
                mock(e,'leave')
                clean=mock(e,'clean_list',side_effect=[(40,full),(23,False)])
                e.handle(dev,dict(quest={},_embers=options(mode='both')),{}, {})
                self.assertEqual([c.args[-1] for c in clean.call_args_list],limits)
                self.assertEqual(verify.call_count,len(limits)+1)
