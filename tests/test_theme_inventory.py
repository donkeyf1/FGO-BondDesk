"""仅用内置模板和合成底图，绝不发送设备操作。"""
from unittest import TestCase

import cv2
import numpy as np

import embers
import lantern
import training


def themed(t, bg):
    gray = cv2.cvtColor(t, cv2.COLOR_BGR2GRAY)
    ink = (gray >= 229) & (np.ptp(t, axis=2) < 23)
    edge = cv2.dilate(ink.astype('uint8'), np.ones((5, 5), 'uint8')) > 0
    return np.where((ink | (edge & (gray <= 171)))[:, :, None], t, bg).astype('uint8')


def paste(a, x, y, t):
    h, w = t.shape[:2]
    a[y:y+h, x:x+w] = t


class InventoryHeaders(TestCase):
    def test_theme_changes_only_the_header(self):
        rng = np.random.default_rng(721)
        for key in ('strength', 'title', 'list', 'sell', 'store', 'shopTitle', 'formation',
                    'trainTitle', 'trainPick'):
            if key in lantern.CONTROLS:
                x, y, t = lantern.CONTROLS[key]
                def match(): return lantern.ispage(a, key)
            elif key.startswith('train'):
                x, y = embers.T[key + 'XY']
                t = embers.T[key]
                def match(): return training.hit(a, key[5:])
            else:
                x, y = dict(sell=(1032, 6), store=(985, 6), shopTitle=(951, 9), formation=(1150, 7))[key]
                t = embers.T[key]
                def match(): return embers.near(a, x, y, key)
            a = np.zeros((720, 1280, 3), np.uint8)
            with self.subTest(key=key):
                for bg in (0, 255, [16, 29, 182], rng.integers(0, 256, t.shape, dtype=np.uint8)):
                    paste(a, x, y, themed(t, bg))
                    self.assertTrue(match())
                for fake in (np.fliplr(t), np.full_like(t, 240), np.zeros_like(t)):
                    paste(a, x, y, fake)
                    self.assertFalse(match())

    def test_authorization_and_other_markers_are_still_required(self):
        a = np.zeros((720, 1280, 3), np.uint8)
        for k in ('store', 'sell'):
            x = 985 if k == 'store' else 1032
            paste(a, x, 6, themed(embers.T[k], 0))
            self.assertFalse(getattr(embers, k)(a))
        paste(a, *embers.T['trainTitleXY'], themed(embers.T['trainTitle'], 0))
        self.assertFalse(training.picker(a))
        self.assertFalse(training.popup(a))
        x, y, t = lantern.CONTROLS['title']
        paste(a, x, y, themed(t, 0))
        self.assertFalse(lantern.ispage(a, 'title', 'open', 'cost'))
        for key in ('decision', 'confirm', 'moveTitle', 'trainAccept', 'trainFive', 'trainGold', 'inward'):
            t = embers.T[key]
            self.assertFalse(embers.header(t, 0, 0, key))
