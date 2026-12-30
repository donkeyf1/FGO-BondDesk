"""合成 720p 御主装备轮播，不调用真实模拟器、BBC 或本机脚本。"""
from unittest import TestCase
from unittest.mock import Mock, patch

import cv2
import numpy as np

import gear


class Carousel:
    def __init__(self, step=5, wrap=True):
        self.step, self.wrap, self.pos = step, wrap, 0
        self.actions = []
        rng = np.random.default_rng(612)
        self.clothes = rng.integers(0, 256, (25, 144, 96, 4), np.uint8)
        self.clothes[:, :, :, 3] = 255
        self.dev = Mock()
        self.dev.cancelled.return_value = False
        self.dev.peek.side_effect = lambda: (None, self.a, 'other')
        self.dev.wait.return_value = (None, np.zeros((720, 1280, 3), np.uint8), 'confirm')
        self.dev.run.side_effect = self.move
        self.render()

    def render(self):
        self.a = np.zeros((720, 1280, 3), np.uint8)
        for x, y, k in [(1044, 3, 'header'), (78, 18, 'close'), (562, 324, 'skill')]:
            t = gear.REF[k]
            self.a[y:y+len(t), x:x+t.shape[1]] = t
        for i, x in enumerate(range(642, 1123, 80)):
            icon = self.clothes[(self.pos+i) % 24]
            self.a[616:688, x-24:x+24] = cv2.resize(icon, (48, 72), interpolation=cv2.INTER_AREA)[:, :, :3] // 2

    def move(self, shell, command, action, x, y, *args):
        self.actions.append((action, x, y, *args))
        if action == 'swipe':
            delta = self.step
        elif x in (530, 1233):
            delta = 1 if x == 1233 else -1
        elif y == 649:
            idx = (self.pos + round((x-642)/80)) % 24
            self.a[162:306, 620:716] = self.clothes[idx, :, :, :3]
            return
        else:
            return
        self.pos = (self.pos+delta) % 24 if self.wrap else min(17, max(0, self.pos+delta))
        self.render()

    def choose(self, n):
        with patch.object(gear.time, 'sleep'):
            gear.choose_master(self.dev, '目标', [self.clothes[n]])


class BatchGear(TestCase):
    def test_different_levels_never_change_matching_or_row_offset(self):
        c=Carousel()
        # 实际缩略图的顶部会因服装而下移数个像素，仍需留够搜索余量。
        c.a[605:691]=np.roll(c.a[605:691],4,axis=0)
        before=gear._row(c.a)
        for text in ('1','6','10'):
            c.a[669:693,602:1162]=0
            for x in gear._CENTERS:
                cv2.putText(c.a,text,(x-13,686),cv2.FONT_HERSHEY_SIMPLEX,.6,(0,210,250),2)
            self.assertEqual(gear._advance(before,gear._row(c.a)),0)
            self.assertEqual(gear._target_x(c.a,[c.clothes[4]]),962)

    def test_row_overlap_survives_settling_by_two_pixels_without_guessing(self):
        c=Carousel()
        before=gear._row(c.a)
        c.move('shell','input','swipe',1060,646,800,646,620)
        after=gear._row(np.roll(c.a,2,axis=1))
        self.assertEqual(gear._advance(before,after),5)
        self.assertIsNone(gear._advance(before,gear._row(np.roll(c.a,5,axis=1))))
        self.assertFalse(gear._same_icon(before[-1],after[0]))

    def test_visible_and_three_rows_away(self):
        for n, count, x in [(6, 0, 1122), (7, 1, 802), (21, 3, 1122), (23, 4, 882)]:
            c = Carousel()
            c.choose(n)
            self.assertEqual(c.actions, [('swipe',1060,646,850,646,620)] * count +
                             [('tap',x,649), ('tap',90,40)])

    def test_inertial_skip_and_ignored_swipe_fall_back(self):
        for step, arrow in ((9, 530), (0, 1233)):
            c = Carousel(step)
            c.choose(7)
            self.assertEqual(c.actions[1], ('tap',arrow,650))
            self.assertEqual(c.actions[-1], ('tap',90,40))

    def test_nonwrapping_end_returns_to_start(self):
        c = Carousel(wrap=False)
        c.pos = 16
        c.render()
        c.choose(11)
        self.assertIn(('tap',530,650), c.actions)
        self.assertEqual(c.actions[-1], ('tap',90,40))

    def test_missing_target_wraps_without_selecting_or_closing(self):
        c = Carousel()
        with self.assertRaisesRegex(RuntimeError,'没有核实目标'):
            c.choose(24)
        self.assertEqual([a[0] for a in c.actions], ['swipe'] * 4)

    def test_preflight_change_never_taps_or_swipes(self):
        for n in (0, 12):
            c = Carousel()
            c.dev.guard.side_effect = lambda: c.move('shell','input','tap',1233,650)
            with self.assertRaisesRegex(RuntimeError,'变化'):
                c.choose(n)
            c.dev.run.assert_not_called()
