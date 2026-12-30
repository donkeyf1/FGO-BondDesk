"""使用已有字形模板合成高亮底图，不访问游戏、设备或用户数据。"""
from unittest import TestCase

import cv2
import numpy as np

import cevision
import device
import filters


def put(a, x, y, key):
    t = filters.REF[key]
    if t.ndim == 2:
        surround = cv2.dilate(t, np.ones((5, 5), np.uint8))
        t = np.where(surround > 0, t, 212)[:, :, None]
    h, w = t.shape[:2]
    a[y:y+h, x:x+w] = t


class FilterThemes(TestCase):
    def setUp(self):
        self.a = np.zeros((720, 1280, 3), np.uint8)

    def test_header_and_vertical_labels_keep_offsets_and_button_guards(self):
        for k, x, y in [('header', 569, 47), ('decide', 990, 614), ('reset', 129, 614),
                        ('rare', 590, 112), ('svclass', 609, 268)]:
            put(self.a, x, y, k)
        self.assertTrue(filters.dialog(self.a))
        self.assertEqual(filters._sv_headings(self.a)[:2], ((3, -4), (3, -4)))
        self.a[611:, 986:] = 0
        self.assertFalse(filters.sv_dialog(self.a))
        self.assertFalse(filters.dialog(self.a))

    def test_bond_label_does_not_replace_box_state(self):
        put(self.a, 271, 199, 'bond')
        for name, checked in (('unchecked', False), ('checked', True)):
            put(self.a, 235, 203, name)
            self.assertEqual(filters.bond_box(self.a), ((248, 216), checked))
        self.a[203:230, 235:261] = 156
        self.assertIsNone(filters.bond_box(self.a))
        put(self.a, 235, 203, 'checked')
        self.a[199:239, 271:427] = 255
        self.assertIsNone(filters.bond_box(self.a))

    def test_dark_overlay_and_wrong_title_have_no_fallback(self):
        for key in ('rare', 'header', 'svclass', 'bond'):
            t = filters.REF[key]
            for bad in (np.flip(t, 1), np.full_like(t, 229), t // 2):
                with self.subTest(key=key):
                    self.assertIsNone(filters._label(bad, t, .90, binary=True)[0])

    def test_grand_dialog_uses_both_titles_and_both_buttons(self):
        a = self.a
        for x in (304, 706):
            a[539:585, x:x+269] = 221
            a[539:585, x:x+39] = 0
        for x, y, t in device.anchors()['dialog']:
            if y < 500:
                t = t.copy()
                t[cv2.cvtColor(t, cv2.COLOR_BGR2GRAY) < 130] = [185, 118, 55]
            h, w = t.shape[:2]
            a[y:y+2*h, x:x+2*w] = cv2.resize(t, (2*w, 2*h), interpolation=cv2.INTER_NEAREST)
        for x in (225, 1000):
            a[210:370, x:x+55] = [80, 200, 190]
        self.assertTrue(cevision._grand_dialog(a))
        for x, y in [(524, 96), (804, 234), (304, 539), (706, 539)]:
            bad = a.copy()
            bad[y:y+48, x:x+175] = 0
            self.assertFalse(cevision._grand_dialog(bad))

    def test_transfer_title_with_bright_fill_needs_both_button_labels(self):
        a = self.a
        for x in (345, 745):
            a[544:582, x:x+190] = 230
        for x, y, w, bits in cevision._TRANSFER_MARKS:
            ink = np.unpackbits(np.frombuffer(bytes.fromhex(bits), np.uint8))[:10*(w//4)]
            label = cv2.resize(ink.reshape(10, -1)*255, (w, 40), interpolation=cv2.INTER_NEAREST)
            if y == 115:
                label[cv2.dilate(label, np.ones((5, 5), np.uint8)) == 0] = 225
            else:
                label = 255 - label
            a[y:y+40, x:x+w] = label[:, :, None]
        self.assertTrue(cevision.transfer_dialog(a))
        for x, y, w, _ in cevision._TRANSFER_MARKS:
            bad = a.copy()
            bad[y:y+40, x:x+w] = 225
            self.assertFalse(cevision.transfer_dialog(bad))
