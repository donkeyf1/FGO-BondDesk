"""只使用 controls.npz 和合成纹理，包内无需实机截图。"""
from unittest import TestCase

import cv2
import numpy as np

import device
from theme_match import foreground_match


def draw(a, x, y, template):
    h, w = template.shape[:2]
    a[y:y+2*h, x:x+2*w] = cv2.resize(template, (w*2, h*2), interpolation=cv2.INTER_NEAREST)


def themed(t, background):
    g = cv2.cvtColor(t, cv2.COLOR_BGR2GRAY)
    dim = g.max() < 115
    ink = (g >= (69 if dim else 229)) & (np.ptp(t, axis=2) < (13 if dim else 23))
    near = cv2.dilate(ink.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    keep = ink | (near & (g <= (56 if dim else 171)))
    return np.where(keep[:, :, None], t, background).astype(np.uint8)


class TitleMasks(TestCase):
    def setUp(self):
        self.titles = {p: v[0] for p, v in device.anchors().items() if v[0][1] < 10}

    def test_light_dark_and_textured_backgrounds(self):
        rng = np.random.default_rng(408)
        for page, (x, y, t) in self.titles.items():
            for bg in (0, 95, 255, [10, 65, 180], rng.integers(0, 256, t.shape, dtype=np.uint8)):
                with self.subTest(page=page):
                    img = themed(t, bg)
                    self.assertTrue(foreground_match(img, t))
                    self.assertTrue(foreground_match(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY),
                                                     cv2.cvtColor(t, cv2.COLOR_BGR2GRAY)))

    def test_occluded_shifted_wrong_page_and_overlay_do_not_match(self):
        for page, (_, _, t) in self.titles.items():
            covered = t.copy()
            covered[:, :t.shape[1]//4] = 0
            for fake in [covered, np.flip(t, axis=1), np.roll(t, 5, axis=1),
                         (t*.74).astype(np.uint8), np.full_like(t, 255),
                         *(cv2.resize(other, t.shape[1::-1])
                           for p, (_, _, other) in self.titles.items() if p != page)]:
                with self.subTest(page=page):
                    self.assertFalse(device._same_title(fake, t))

    def test_every_other_anchor_remains_required(self):
        for page, controls in device.anchors().items():
            a = np.zeros((720, 1280, 3), np.uint8)
            for x, y, t in controls:
                draw(a, x, y, themed(t, [18, 31, 90]) if y < 10 else t)
            self.assertEqual(device.classify(a), page)
            for x, y, t in controls:
                with self.subTest(page=page, x=x, y=y):
                    damaged = a.copy()
                    draw(damaged, x, y, np.zeros_like(t))
                    self.assertFalse(device.matches(damaged, page))

    def test_icon_needs_local_contrast(self):
        icon = np.full((36, 36), 162, np.uint8)
        cv2.circle(icon, (18, 18), 12, 14, -1)
        cv2.circle(icon, (18, 18), 9, 245, -1)
        actual = icon.copy()
        actual[actual == 162] = 30
        self.assertTrue(foreground_match(actual, icon))
        actual[actual == 14] = 240
        self.assertFalse(foreground_match(actual, icon))
        self.assertFalse(foreground_match(icon[:-1], icon))
        self.assertFalse(foreground_match(icon, np.full_like(icon, 255)))
