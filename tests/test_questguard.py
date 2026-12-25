"""Return routing uses only the current last-played marker. No game connection."""
import unittest
from unittest.mock import Mock, patch

import numpy as np
import navigation
import questguard as guard


POINT=(254,143)


def example(point=POINT,light=242):
    a=np.zeros((720,1280,3),np.uint8)
    x,y=guard.origin(point)
    a[y:y+23,x:x+61]=light
    return a


class QuestCheck(unittest.TestCase):
    def setUp(self):
        self.route=guard.QuestRoute(Mock())
        self.frame=example()
        self.ocr=self.enterContext(patch('lantern.read',side_effect=AssertionError('unexpected OCR')))

    def test_no_text_or_art_required(self):
        other=example()
        other[128:217,:500]=255
        refresh=Mock(return_value=(other,POINT))
        frame,point=self.route.check(self.frame,POINT,refresh)
        self.assertIs(frame,other)
        self.assertEqual(point,POINT)
        refresh.assert_called_once()
        self.ocr.assert_not_called()

    def test_follow_current_marker_not_previous_card(self):
        self.route.check(self.frame,POINT,lambda:(self.frame,POINT))
        point=(785,280)
        current=example(point)
        seq=Mock(side_effect=[(current,point),(current,point)])
        self.assertEqual(self.route.check(self.frame,POINT,seq)[1],point)
        self.assertEqual(seq.call_count,2)

    def test_wait_out_fade_and_missing_marker(self):
        seq=Mock(side_effect=[(example(light=48),POINT),(self.frame,None),
                              (self.frame,POINT),(self.frame,POINT)])
        self.route.check(self.frame,POINT,seq)
        self.assertEqual(seq.call_count,4)

    def test_never_follow_dark_or_missing_marker(self):
        for value in [(example(light=50),POINT),(self.frame,None)]:
            with self.assertRaisesRegex(RuntimeError,'未稳定'):
                self.route.check(self.frame,POINT,lambda:value)

    def test_never_click_ambiguous_or_moving_markers(self):
        new=(254,340)
        seq=Mock(side_effect=[(example(new),new),(self.frame,POINT)]*4)
        with self.assertRaisesRegex(RuntimeError,'未稳定'):
            self.route.check(self.frame,POINT,seq)
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.return_value=(None,self.frame,None)
        with patch.object(navigation,'targets'),patch.object(navigation,'_check_capacity'), \
             patch.object(navigation,'assist_page',return_value=False),patch('time.sleep'), \
             patch.object(navigation,'_action',side_effect=navigation.MultipleMarkers('重复')), \
             self.assertRaises(navigation.MultipleMarkers):
            navigation.back_to_team(dev,{}, {}, {},verified_list=True)
        self.assertEqual(dev.snap.call_count,3)
        dev.run.assert_not_called()

    def test_duplicate_template_never_picks_first(self):
        tpl=np.random.default_rng(2).integers(0,255,(23,61,3),dtype=np.uint8)
        with patch.object(navigation,'image',return_value=tpl):
            self.frame[100:123,:61]=tpl
            self.assertEqual(navigation.last_quest(self.frame,{}),POINT)
            self.frame[330:353,410:471]=tpl
            with self.assertRaises(navigation.MultipleMarkers):navigation.last_quest(self.frame,{})
