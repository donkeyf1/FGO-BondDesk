"""Return routing by marker and by name. No game connection."""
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

class ByName(unittest.TestCase):
    def setUp(self):
        self.a=np.zeros((720,1280,3),np.uint8)
        self.a[260:326,750:1118,2]=190
        self.a[448:514,750:1118,2]=190
        self.q={'name':'每日替换 搜集种火<暗·枪篇> 极级'}
        self.target=guard.card_name(self.q['name'])
        self.dev=Mock()
        self.dev.cancelled.return_value=False
        self.dev.snap.return_value=(None,self.a,None)
        self.marker=self.enterContext(patch.object(navigation,'_last_marker',return_value=None))
        self.enterContext(patch('time.sleep'))
        self.enterContext(patch('lantern.ispage',return_value=True))
        self.enterContext(patch('relaunch.battle_prompt',return_value=False))
        self.enterContext(patch('apguard.panel',return_value=False))
        self.enterContext(patch.object(navigation,'assist_page',return_value=False))
        self.enterContext(patch.object(navigation.rv,'detect_frame',return_value={'kind':'unknown'}))
        self.ocr=self.enterContext(patch('lantern.read',return_value=self.rows('超级','极级')))

    def rows(self,*suffixes):
        raw=[('每日任务',.99)]
        for s in suffixes:
            title='每日替换 搜集种火〈暗·枪篇〉 '+s
            raw.extend([(title,.99),(title,.99),(title[:-2],.95),('AP 40',.99),('AP 40',.91),(s,.99)])
        return raw

    def test_same_cost_distinct_levels(self):
        point=navigation.last_quest(self.a,self.q)
        self.assertIsInstance(point,guard.NamedPoint)
        self.assertEqual(point,(932,518))
        self.assertEqual(navigation.checked_card(self.dev,self.q,self.a,point)[1],point)
        self.dev.route.check.assert_not_called()
        self.dev.run.assert_not_called()
        self.assertIsNone(navigation.last_quest(self.a,{'name':'搜集种火〈枪·暗篇〉极级'}))

    def duel(self,levels):
        # 720p 标题末尾的 Ⅰ 读成了全角竖线。三个难度均为 AP 40。
        raw=[('冠位戴冠战',[1.]*5)]
        self.a.fill(0)
        self.duel_rows=[(625,121),(624,309),(624,496)]
        for (x,y),n in zip(self.duel_rows,levels):
            name='冠位钻研战〔狂战士〕'+('｜','Ⅱ','Ⅲ')[n-1]
            score=[.99]*len(name)
            score[5]=.60
            score[-1]=.72
            raw.extend([(name,score),(name,score),('AP 40',[.95]*5)])
            for col in ((356,),(355,359),(353,357,361))[n-1]:
                self.a[y+22:y+36,x+col]=245
        self.ocr.return_value=raw
        return raw

    def test_duel_name_roman_difficulty_and_same_cost(self):
        self.duel([1,2,3])
        self.assertEqual(guard.card_name('冠位钻研战〔狂战士〕'),'')
        self.assertEqual(guard.duel_name('冠位钻研战〔狂战士〕Ⅳ'),'')
        self.assertEqual(guard.duel_name('冠位钻研战〔狂战士〕｜'),guard.card_name('冠位钻研战〔Berserker〕Ⅰ'))
        with patch.object(guard,'locations',return_value=self.duel_rows):
            for j,suffix in enumerate(('Ⅰ','Ⅱ','Ⅲ')):
                name='冠位钻研战〔狂战士〕'+suffix
                quest={'name':name}
                pt=navigation.last_quest(self.a,quest)
                self.assertIsInstance(pt,guard.NamedPoint)
                x,y=self.duel_rows[j]
                self.assertEqual(pt,(x+307,y+70))
                self.assertEqual(navigation.checked_card(self.dev,quest,self.a,pt)[1],pt)
                self.assertEqual(guard.card_name(name),guard.card_name('冠位钻研战〔Berserker〕 '+suffix))
                self.assertNotEqual(guard.card_name(name),guard.card_name('冠位钻研战〔弓兵〕'+suffix))
            self.duel([3,1,2])
            self.assertEqual(navigation.last_quest(self.a,{'name':'冠位钻研战[狂战士] I'}),(931,379))
            self.dev.run.assert_not_called()

    def test_duel_rejects_missing_or_conflicting_evidence(self):
        q={'name':'冠位钻研战〔狂战士〕Ⅰ'}
        raw=self.duel([1,2,3])
        with patch.object(guard,'locations',return_value=self.duel_rows):
            def blocked():
                self.assertIsNone(navigation.last_quest(self.a,q))
            raw[2]=raw[5]
            blocked()
            raw=self.duel([1,2,3])
            raw[1]=raw[2]=('冠位钻研战〔狂战士〕',[.99]*10)
            blocked()
            raw=self.duel([1,2,3])
            raw[3]=('AP 30',[.99]*5)
            blocked()
            raw=self.duel([1,2,3])
            raw[0]=('冠位戴冠战',[.1]*5)
            blocked()
            raw=self.duel([1,2,3])
            raw[1][1][7]=.65
            blocked()
            self.duel([1,1,3])
            blocked()
            self.duel([1,2,3])
            x,y=self.duel_rows[0]
            self.a[y+22:y+36,x+360]=245
            blocked()
            self.a[y+22:y+36,x+360]=0
            self.a[y+22:y+29,x+356]=0
            blocked()
            self.dev.run.assert_not_called()

    def test_duel_ocr_reuses_only_unchanged_text_recomputes_positions_and_strokes(self):
        self.duel([1,2,3])
        title=guard.card_name('冠位钻研战〔狂战士〕Ⅰ')
        def find(a,rows):
            return guard.named(guard._duel_cards(a,rows,self.ocr),title)
        self.assertEqual(find(self.a,self.duel_rows),(932,191))
        moved=np.roll(self.a,-6,axis=0)
        rows=[(x,y-6) for x,y in self.duel_rows]
        moved[20,1020]=(30,20,182)
        self.assertEqual(find(moved,rows),(932,185))
        self.ocr.assert_called_once()
        x,y=rows[0]
        moved[y+22:y+36,x+420]=245  # 标题框外出现另一个笔画
        self.assertIsNone(find(moved,rows))
        self.ocr.assert_called_once()
        moved[y+22:y+36,x+420]=0
        for u,v in [(x+160,y+90),(x+161,y+18),(1020,20)]:
            moved[v,u]=255
            self.assertEqual(find(moved,rows),(932,185))
        self.assertEqual(self.ocr.call_count,4)
        with patch('questguard.time.monotonic',return_value=guard._duel_ocr[1]+10):
            self.assertEqual(find(moved,rows),(932,185))
        self.assertEqual(self.ocr.call_count,5)

    def test_duel_no_strokes_skips_ocr_and_low_confidence_retries(self):
        raw=self.duel([1,2,3])
        self.assertFalse(guard._duel_cards(np.zeros_like(self.a),self.duel_rows,self.ocr))
        self.ocr.assert_not_called()
        original=raw[0]
        raw[0]=('冠位戴冠战',[.1]*5)
        self.assertFalse(guard._duel_cards(self.a,self.duel_rows,self.ocr))
        raw[0]=original
        self.assertEqual(len(guard._duel_cards(self.a,self.duel_rows,self.ocr)),3)
        self.assertEqual(self.ocr.call_count,2)

    def test_marker_stays_first_and_multiple_never_falls_through(self):
        self.marker.return_value=POINT
        self.assertEqual(navigation.last_quest(self.a,self.q),POINT)
        self.marker.side_effect=navigation.MultipleMarkers()
        with self.assertRaises(navigation.MultipleMarkers):navigation.last_quest(self.a,self.q)
        self.ocr.assert_not_called()

    def test_ambiguous_and_unreadable(self):
        self.ocr.return_value=self.rows('极级','极级')
        self.assertIsNone(navigation.last_quest(self.a,self.q))
        self.ocr.return_value=self.rows('超级','极级')
        self.ocr.return_value[-1]=('超级',1)
        self.assertIsNone(navigation.last_quest(self.a,self.q))
        with patch('apguard.panel',return_value='list'):
            self.ocr.return_value=self.rows('超级','极级')
            self.assertIsNone(navigation.last_quest(self.a,self.q))

    def test_lost_title_or_changed_source_blocks_tap(self):
        hit=navigation.last_quest(self.a,self.q)
        self.ocr.return_value=self.rows('极级','超级')
        with self.assertRaises(RuntimeError):navigation.checked_card(self.dev,self.q,self.a,hit)
        self.marker.return_value=tuple(hit)
        with self.assertRaises(RuntimeError):navigation.checked_card(self.dev,self.q,self.a,hit)
        self.dev.run.assert_not_called()

    def test_scroll_then_fresh_frame_and_no_loop(self):
        self.ocr.return_value=self.rows('上级','超级')
        self.a[148:275,1250:1263]=238
        self.assertIsNone(navigation.seek_quest(self.dev,self.a,self.q))
        self.assertIsNone(navigation.seek_quest(self.dev,self.a,self.q))
        self.dev.run.assert_called_once_with('shell','input','swipe',920,558,920,302,588)
        self.ocr.return_value=self.rows('超级','极级')
        self.assertEqual(navigation.seek_quest(self.dev,self.a,self.q),(932,518))
        self.assertIsNone(self.dev.quest_scroll)

    def test_scroll_does_not_click_after_move(self):
        self.a[148:275,1250:1263]=238
        self.ocr.side_effect=[self.rows('上级','超级'),self.rows('超级','极级')]
        self.assertFalse(navigation.scroll_list(self.dev,self.a,self.q))
        self.dev.run.assert_not_called()

    def test_different_event_and_daily_types(self):
        self.assertEqual(guard.card_name('大蛇·冰封领域 追忆战α'),guard.card_name('大蛇·冻土追忆战α'))
        self.assertNotEqual(guard.card_name('大蛇·冻土追忆战β'),guard.card_name('大蛇·冻土追忆战α'))
        self.assertEqual(guard.direction([('试炼追忆战ε',1,1,1),('试炼追忆战δ',1,2,1)],'试炼追忆战β'),1)
        self.assertEqual(guard.direction([('弓之修炼场中级',1,1,1)],'弓之修炼场初级'),-1)
        self.assertEqual(guard.direction([('弓之修炼场中级',1,1,1)],'剑之修炼场初级'),0)
        self.assertEqual(guard.card_name('大蛇·冻土追忆战'),'')
        for name in ('打开宝物库之门 极级','演示自由关卡 第3节','M·光谱 追忆战α'):
            actual=self.rows('中级','上级')
            actual[7]=actual[8]=(name,.97)
            self.ocr.return_value=actual
            self.assertEqual(navigation.last_quest(self.a,{'name':name}),(932,518))
