"""只模拟工作区、鼠标和 DPI，不创建窗口或移动真实鼠标。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import widget_window as ww
from widget_render import WIDTH, HEIGHT, PANEL_HEIGHT


class PanelAnchor(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = Path(folder) / 'position.json'
        self.work = (0, 0, 1920, 1040)
        self.open_view()

    def open_view(self):
        with patch.object(ww.c, 'WinDLL', create=True):
            view = ww._Overlay(SimpleNamespace(position_file=self.path))
        view.hwnd = 10
        view.shown = True
        view._blit = Mock()
        view._work = Mock(side_effect=lambda point: self.work)
        view.u.GetDpiForWindow.return_value = 96
        self.view = view

    def paint(self, full):
        scale = self.view._scale()
        size = round(WIDTH * scale), round((HEIGHT if full else PANEL_HEIGHT) * scale)
        self.view._paint(SimpleNamespace(size=size, height=size[1]), scale)
        return self.view.xy

    def drag(self, xy, dpi=96):
        view = self.view
        view._dispatch(view.hwnd, 0x201, 0, 0)
        view.u.GetDpiForWindow.return_value = dpi
        view.xy = xy
        view._dispatch(view.hwnd, 0x202, 0, 0)
        self.assertIsNone(view.error)

    def test_top_edge_no_drift_with_clicks_refreshes_and_restart(self):
        self.paint(False)
        self.drag((90, 10))
        for _ in range(3):
            self.assertEqual(self.paint(True), (90, 0))
            self.assertEqual(self.paint(True), (90, 0))
            self.drag((90, 0))  # 仅点击临时下移的窗口
            self.assertEqual(self.paint(False), (90, 10))
        self.assertEqual(ww._load_position(self.path), (90, -98))
        self.open_view()
        self.assertEqual(self.paint(True), (90, 0))
        self.assertEqual(self.paint(False), (90, 10))

    def test_compact_top_edge_does_not_select_monitor_above(self):
        self.paint(False)
        self.drag((40, 12), 144)
        self.open_view()
        self.assertEqual(self.view.xy, (40, 12))
        self.view._work.side_effect = lambda point: (0, -1080, 1920, 0) if point[1] < 0 else self.work
        self.view.u.GetDpiForWindow.return_value = 144
        self.assertEqual(self.paint(True), (40, 0))
        self.assertEqual(self.paint(False), (40, 12))
        self.view.u.GetDpiForWindow.return_value = 120
        self.assertEqual(self.paint(False), (40, 12))

    def test_negative_screen_drag_uses_destination_dpi_and_clamps_right_edge(self):
        self.paint(False)
        self.work = (-1920, 48, 0, 1080)
        self.drag((-180, 60), 144)
        self.assertEqual(self.paint(False), (-342, 60))
        self.assertEqual(ww._load_position(self.path), (-342, 60 - 162))
        self.assertEqual(self.paint(True), (-342, 48))
        self.drag((-660, 180), 120)
        self.assertEqual(self.paint(True), (-660, 180))
        self.assertEqual(self.paint(False), (-660, 180 + round(178 * 1.25) - round(70 * 1.25)))
        self.assertEqual(ww._load_position(self.path), (-660, 180))

    def test_taskbar_moves_and_display_scale_changes_are_reversible(self):
        self.paint(False)
        self.drag((12, 28))
        self.work = (48, 40, 1920, 1080)
        self.assertEqual(self.paint(True), (48, 40))
        self.assertEqual(self.paint(False), (48, 40))
        self.work = (0, 0, 1920, 1040)
        self.assertEqual(self.paint(False), (12, 28))
        self.drag((1680, 950))
        self.view.u.GetDpiForWindow.return_value = 192
        self.assertEqual(self.paint(True), (1464, 684))
        self.view.u.GetDpiForWindow.return_value = 96
        self.assertEqual(self.paint(False), (1680, 950))

    def test_legacy_full_coordinate_file_and_fractional_scale(self):
        ww._save_position(self.path, (60, 40))
        self.open_view()
        self.view.u.GetDpiForWindow.return_value = 120
        self.assertEqual(self.paint(False), (60, 174))
        self.assertEqual(self.paint(True), (60, 40))
        self.assertEqual(self.paint(False), (60, 174))
