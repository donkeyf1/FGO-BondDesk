"""Synthetic cards only. No screenshots, player records or device interactions."""
import unittest
from collections import OrderedDict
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


class ListArtTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(ce,'_list_art',(None,None)))
        samples=np.random.default_rng(13).integers(5,230,(2,119,119,3),dtype=np.uint8)
        self.gallery=[('甲','1',samples[0]),('乙','2',samples[1])]
        self.load=self.enterContext(patch.object(ce,'_gallery',return_value=self.gallery))
        self.matches=self.enterContext(patch.object(ce,'_identify',wraps=ce._identify))
        self.frame=np.zeros((720,1280,3),dtype=np.uint8)
        for x in ce._COLS:
            self.frame[381:500,x:x+119]=samples[0]
            self.frame[502:509,x+10:x+40]=(15,180,212)

    def test_only_exact_strip_reused_and_occupancy_and_mlb_always_fresh(self):
        with patch.object(ce,'_diamonds',return_value=4) as stars:
            hits=ce._scan_rows(self.frame,[381])
            self.assertEqual(len(hits),8)
            self.assertEqual(self.matches.call_count,1)
            self.assertTrue(all(h['available'] and h['mlb'] for h in hits))
            hits[0]['name']='改动的结果'
            stars.return_value=3
            a=self.frame.copy()
            x=ce._COLS[0]
            a[429:459,x+16:x+57]=255
            a[502:509,x+10:x+40]=0
            updated=ce._scan_rows(a,[381])
            self.assertEqual(self.matches.call_count,1)
            self.assertEqual(updated[0]['name'],'甲')
            self.assertTrue(updated[0]['equipped'])
            self.assertFalse(updated[0]['available'])
            self.assertIsNone(updated[0]['mlb'])
            self.assertTrue(updated[1]['available'])
            self.assertEqual(stars.call_count,16)
            a[404,x+4,0]^=1
            ce._scan_rows(a,[381])
            self.assertEqual(self.matches.call_count,2)

    def test_gallery_reloaded_and_target_filter_only_skips_unneeded_badges(self):
        x=ce._COLS[1]
        self.frame[381:500,x:x+119]=self.gallery[1][2]
        with patch.object(ce,'_diamonds',return_value=4) as stars:
            target=ce._scan_rows(self.frame,[381],wanted='乙')
            stars.assert_called_once()
            full=ce._scan_rows(self.frame,[381])
            self.assertEqual(target,[h for h in full if h['name']=='乙'])
            self.assertEqual(self.matches.call_count,2)
            self.load.return_value=[('丙','3',self.gallery[0][2]),self.gallery[1]]
            self.assertEqual(ce._scan_rows(self.frame,[381])[0]['name'],'丙')
            self.assertEqual(self.matches.call_count,4)

    def test_transfer_is_unique_and_only_if_no_available_copy(self):
        available=dict(x=100,y=400,available=True,equipped=False,current=False,mlb=True)
        occupied=dict(available,x=200,available=False,equipped=True)
        with patch.object(ce,'find_ce') as scan:
            for hits,expected in [([occupied,available],available),([occupied],occupied),
                                  ([occupied,occupied],None),([dict(occupied,current=True)],None),
                                  ([dict(occupied,mlb=None)],None),([],None)]:
                scan.reset_mock()
                scan.return_value=hits
                self.assertEqual(ce.first_choice(None,'甲','available_or_transfer'),expected)
                scan.assert_called_once()


class BannerCacheTests(unittest.TestCase):
    def setUp(self):
        isolated=patch.object(ce,'_banner_hits',OrderedDict())
        isolated.start()
        self.addCleanup(isolated.stop)
        self.card=warned()[0][51:136]
        self.crop=self.card[5:80,40:155]

    def test_match_reusable_across_array_copies_but_not_result_mutation(self):
        with patch.object(ce,'_gallery',gallery(warned()[0])), \
             patch.object(ce,'_match_banner',wraps=ce._match_banner) as match:
            first=ce._banner(self.crop,188)
            self.assertEqual(first['name'],'A')
            first['name']='changed'
            second=ce._banner(self.crop.copy(),188)
            self.assertEqual(second['name'],'A')
            second.clear()
            self.assertEqual(ce._banner(self.crop,188)['name'],'A')
            self.assertEqual(match.call_count,1)

    def test_gallery_size_shape_and_exact_pixels_are_distinct(self):
        with patch.object(ce,'_match_banner',return_value={'id':'1'}) as match:
            ce._banner(self.crop,188)
            for name in ('PLANNER','MAA'):
                with patch.object(ce,name,getattr(ce,name)/'other'):
                    ce._banner(self.crop,188)
            ce._banner(self.crop,157)
            ce._banner(self.crop.reshape(115,75,3),188)
            self.crop[-1,-1,-1]^=1
            ce._banner(self.crop,188)
            self.assertEqual(match.call_count,6)

    def test_no_failure_cache_and_least_recent_hit_evicted(self):
        with patch.object(ce,'_match_banner',side_effect=[None,{'id':'1'}]) as match:
            self.assertIsNone(ce._banner(self.crop,188))
            self.assertFalse(ce._banner_hits)
            self.assertEqual(ce._banner(self.crop,188)['id'],'1')
            self.assertEqual(match.call_count,2)
        with patch.object(ce,'_BANNER_LIMIT',2),patch.object(ce,'_match_banner',return_value={'id':'2'}) as match:
            ce._banner(self.crop,157)
            ce._banner(self.crop,188)
            ce._banner(self.crop[::-1],188)
            self.assertEqual(len(ce._banner_hits),2)
            self.assertEqual(ce._banner(self.crop,188)['id'],'1')
            ce._banner(self.crop,157)
            self.assertEqual(match.call_count,3)

    def test_repeat_hits_do_not_cache_warning_or_limit_break(self):
        with patch.object(ce,'_match_banner',return_value={'name':'A'}) as match, \
             patch.object(ce,'_warning',side_effect=[False,False,True]), \
             patch.object(ce,'_star',side_effect=[True,None,True]), \
             patch.object(ce,'_sides',return_value=None):
            self.assertTrue(ce._inspect_card(self.card,1)['mlb'])
            self.assertIsNone(ce._inspect_card(self.card,2)['mlb'])
            conflict=ce._inspect_card(self.card,3)
            self.assertTrue(conflict['conflict'])
            self.assertFalse(conflict['recognized'])
            self.assertEqual(match.call_count,1)

    def test_screen_accepts_only_native_bgr_arrays_without_decoding(self):
        frame=np.zeros((720,1280,3),np.uint8)
        frame[435:520,40:228]=self.card
        png=cv2.imencode('.png',frame)[1].tobytes()
        with patch.object(ce,'_gallery',gallery(warned()[0])):
            expected=ce.inspect_ce(png,1)
            with patch.object(ce.cv2,'imdecode',side_effect=AssertionError('不应重复解码')):
                self.assertIs(ce._screen(frame),frame)
                self.assertEqual(ce.inspect_ce(frame,1),expected)
                for bad in (frame[:,1:],frame[:,:,0],frame.astype(np.float32),np.zeros((720,1280,4),np.uint8)):
                    self.assertIsNone(ce._screen(bad))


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
