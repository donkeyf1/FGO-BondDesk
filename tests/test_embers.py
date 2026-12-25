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
