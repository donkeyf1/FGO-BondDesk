"""Synthetic cards only. No screenshots, player records or device interactions."""
import unittest
from unittest.mock import patch
import numpy as np
import cv2
import runner
import cevision as ce


def warned():
    image=np.random.default_rng(42).integers(10,200,(188,188,3),dtype=np.uint8)
    card=image[51:136].copy()
    red=(49,60,215)
    cv2.polylines(card,[np.int32([[94,2],[49,80],[139,80]])],True,red,5)
    cv2.line(card,(94,28),(94,54),red,6)
    cv2.circle(card,(94,64),5,red,-1)
    return image,card


def gallery(image):
    def generate(_,w):
        scaled=cv2.resize(image,(w,w))
        return [('A','1',scaled),('B','2',scaled[::-1].copy())]
    return generate


class WarningTests(unittest.TestCase):
    def test_warning_needs_both_sides(self):
        art,banner=warned()
        with patch.object(ce,'_gallery',gallery(art)):
            self.assertTrue(ce._warning(banner))
            self.assertEqual(ce._sides(banner)['id'],'1')
            for side in [slice(None,45),slice(143,None)]:
                cut=banner.copy()
                cut[:,side]=0
                self.assertIsNone(ce._sides(cut))

    def test_triangle_not_just_red(self):
        _,card=warned()
        self.assertTrue(ce._warning(card))
        card[:]=(35,50,210)
        self.assertFalse(ce._warning(card))

    def test_warning_never_counts_as_finished_or_empty(self):
        art,banner=warned()
        with patch.object(ce,'_gallery',gallery(art)),patch.object(ce,'_blank_score',return_value=.98):
            info=ce._inspect_card(banner,3)
            self.assertTrue(info['recognized'] and info['conflict'])
            self.assertFalse(info['empty'])
            self.assertIsNone(runner.read_card(info))
            info['mlb']=True
            item=runner.read_card(info)
            self.assertEqual(item,'A'+runner.MLB)
            with self.assertRaisesRegex(RuntimeError,'感叹号'):
                runner.require_clear({(6,'grand'):item})
            self.assertTrue(runner.sequence({(6,'grand'):item},{(6,'grand'):'B'+runner.MLB}))

    def test_unknown_requires_full_limit_break_and_normal_slot(self):
        art=warned()[0][51:136]
        info=dict(recognized=False,mlb=True)
        self.assertIsNone(runner.read_card(info))
        self.assertIsNone(runner.read_card(dict(info,conflict=True),art))
        self.assertIsNone(runner.read_card(dict(info,mlb=None),art))
        old=runner.read_card(info,art)
        self.assertIsInstance(old,ce.ExistingCard)
        self.assertEqual(old,ce.ExistingCard(art.copy()))
        self.assertNotEqual(old,ce.ExistingCard(art[::-1]))
        self.assertNotEqual(old,'')
        self.assertIsNone(ce.first_choice(b'',old,'available'))
        with self.assertRaisesRegex(RuntimeError,'原卡'):
            runner.require_clear({(6,'ce'):old})

    def test_current_card_has_to_match_preview_and_button(self):
        art=warned()[0][51:136]
        orig=ce.ExistingCard(art)
        page=np.zeros((720,1280,3),np.uint8)
        page[280:325,1056:1077]=page[280:325,1187:1208]=(200,145,40)
        page[302:345,80:202]=cv2.resize(art,(157,71))[13:56,6:128]
        page[559:613,99:218]=cv2.resize(art,(119,54))
        with patch.object(ce,'_diamonds',return_value=4):
            self.assertIsNone(orig.current_hit(page))
            page[631:659,99:218]=210
            self.assertEqual(orig.current_hit(page)['x'],158)
            with patch.object(ce,'_diamonds',return_value=3):
                self.assertIsNone(orig.current_hit(page))
            duplicate=page.copy()
            duplicate[530:669,238:357]=page[530:669,99:218]
            self.assertIsNone(orig.current_hit(duplicate))
            page[302:345,80:202]=0
            self.assertIsNone(orig.current_hit(page))
            with self.assertRaisesRegex(RuntimeError,'预览不符'):
                runner.check_preview((b'',page,'ce'),orig)
