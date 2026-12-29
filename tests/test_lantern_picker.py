"""梦火选人使用合成的七列画面和隔离设备，不连接模拟器。"""
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

import filters
import lantern
import lantern_picker as picker


def page(active=False, thumb=None):
    a = np.zeros((720, 1280, 3), np.uint8)
    for key in ('title', 'list'):
        x, y, t = lantern.CONTROLS[key]
        h, w = t.shape[:2]
        a[y:y+h, x:x+w] = t
    t = filters.REF['on' if active else 'off']
    h, w = t.shape[:2]
    a[106:106+h, 921:921+w] = t
    if thumb:
        a[thumb:thumb+69, 1007:1018] = 255
    return a


def card(a, chip, column, y, ready=True):
    x = 77+133*column
    a[y+25:y+92, x+16:x+97] = chip
    if ready:
        t = lantern.CONTROLS['eligible'][2]
        h, w = t.shape[:2]
        a[y+52:y+52+h, x+26:x+26+w] = t


class ListPicker(TestCase):
    def setUp(self):
        self.dev = Mock()
        self.dev.cancelled.return_value = False
        self.chip = np.random.default_rng(720).integers(0, 256, size=(67,81,3), dtype=np.uint8)
        self.enterContext(patch('time.sleep'))
        self.enterContext(patch('embers.grid', return_value=7))
        self.faces = self.enterContext(patch('lantern.face_templates', return_value=[self.chip]))
        self.filter = self.enterContext(patch('filters.servants'))

    def test_active_button_offset_and_first_duplicate(self):
        a = page(True)
        card(a, self.chip, 2, 195, False)
        card(a, self.chip, 6, 336)
        card(a, self.chip, 4, 337)
        self.assertTrue(lantern._people(a))
        self.dev.snap.return_value = (None, a, None)
        self.assertEqual(picker.select(self.dev, a, 600300), (665, 397))
        self.filter.assert_not_called()
        self.dev.run.assert_called_once_with('shell', 'input', 'tap', 665, 397)

    def test_disabled_and_wrong_class_portraits_not_clicked(self):
        a = page(False)
        card(a, self.chip, 3, 241, False)
        card(a, 255-self.chip, 1, 397)
        with self.assertRaises(lantern.NotEligible):
            picker.locate(a, 600300)
        self.faces.return_value = []
        with self.assertRaisesRegex(RuntimeError, '图库'):
            picker.select(self.dev, a, 600300)
        self.filter.assert_not_called()
        self.dev.run.assert_not_called()

    def test_preset_is_replaced_then_scroll_finds_card(self):
        initial = page(True)
        top = page(True, 207)
        next_page = page(True, 269)
        card(next_page, self.chip, 5, 245)
        self.filter.return_value = (None, top, 'sv')
        self.dev.snap.side_effect = [(None, top, None)]+[(None, next_page, None)]*4
        self.assertEqual(picker.select(self.dev, initial, 600300), (798, 305))
        self.assertEqual(self.filter.call_args.args[-2:], (600300, True))
        self.assertEqual([c.args[2] for c in self.dev.run.call_args_list], ['swipe', 'tap'])

    def test_rare_filter_miss_retries_only_class(self):
        a, b = page(True), page(True)
        card(b, self.chip, 0, 267)
        self.dev.snap.return_value = (None, b, None)
        def apply(adapter, frame, sid, stars):
            adapter.sv_group_only = False
            return None, a if stars else b, 'sv'
        self.filter.side_effect = apply
        self.assertEqual(picker.select(self.dev, page(), 600300), (133, 327))
        self.assertEqual([c.args[-1] for c in self.filter.call_args_list], [True, False])

    def test_failed_filter_cleared_before_full_scan(self):
        self.filter.side_effect = RuntimeError('窗口未稳定')
        answer = page()
        card(answer, self.chip, 0, 483)
        self.dev.snap.return_value = (None, answer, None)
        with patch.object(picker, '_clear', return_value=answer) as clear:
            self.assertEqual(picker.select(self.dev, page(True), 800100), (133, 543))
            clear.assert_called_once()

    def test_unknown_filter_or_unfinished_scan_never_suggests_catchup(self):
        with patch.object(filters, 'button', return_value=None), patch('lantern._people', return_value=True):
            self.dev.snap.return_value = (None, page(), None)
            with self.assertRaisesRegex(RuntimeError, '未判定') as exc:
                picker.select(self.dev, page(), 600300)
            self.assertNotIsInstance(exc.exception, lantern.NotEligible)
        for later in (page(False, 350), page(False, 460), page(False)):
            with patch.object(picker, '_scroll', return_value=later), self.assertRaises(RuntimeError) as exc:
                picker._scan(self.dev, page(False, 350), 600300, False)
            self.assertNotIsInstance(exc.exception, lantern.NotEligible)
        self.dev.run.assert_not_called()

    def test_confirmed_unfiltered_end_reports_not_eligible(self):
        self.filter.side_effect = RuntimeError('界面暂不可用')
        self.dev.snap.return_value = (None, page(False,207), None)
        with patch.object(picker, '_scroll', return_value=page(False,620)) as turn:
            with self.assertRaises(lantern.NotEligible):
                picker.select(self.dev, page(), 600300)
            turn.assert_called_once()
        self.dev.run.assert_not_called()

    def test_missing_thumb_requires_short_still_list_in_both_directions(self):
        a = page(False)
        with patch.object(picker, '_scroll', return_value=a) as turn:
            self.assertIsNone(picker._scan(self.dev, a, 600300, False)[1])
            self.assertEqual([c.args[2] for c in turn.call_args_list], [-1,1])
        b = a.copy()
        b[232:473,180:620] = 220
        with patch.object(picker, '_scroll', return_value=b), self.assertRaisesRegex(RuntimeError, '未判定'):
            picker._scan(self.dev, a, 600300, False)

    def test_fragmented_thumb_is_not_a_short_list(self):
        a = page(False, 207)
        a[230:246, 1007:1018] = 0
        with self.assertRaisesRegex(RuntimeError, '滚动条不完整'):
            picker._scan(self.dev, a, 600300, False)
        self.dev.run.assert_not_called()

    def test_adapter_maps_only_lantern_list(self):
        adapter = picker._FilterDevice(self.dev)
        self.dev.peek.side_effect = [(None, page(), None), (None, np.zeros((720,1280,3),np.uint8), 'sv')]
        self.assertEqual(adapter.peek()[2], 'sv')
        self.assertNotEqual(adapter.peek()[2], 'sv')

    def test_unknown_screen_is_never_cleared(self):
        self.dev.snap.return_value = (None, np.zeros((720,1280,3),np.uint8), None)
        with self.assertRaisesRegex(RuntimeError, '未确认梦火筛选'):
            picker._clear(self.dev)
        self.dev.run.assert_not_called()
