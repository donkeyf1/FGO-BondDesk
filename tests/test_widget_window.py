"""纯坐标测试默认执行。BONDDESK_NATIVE_WIDGET_TEST=1 另开隔离小窗，不连接 BBC 或模拟器。"""
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest

import widget_window as ww


class WidgetGeometry(unittest.TestCase):
    def test_work_area_and_negative_monitor(self):
        work = (-1920, -30, 0, 1010)
        self.assertEqual(ww._clamp(None, (228, 214), work), (-252, 772))
        self.assertEqual(ww._clamp((-10000, -1000), (228, 214), work), (-1920, -30))
        self.assertEqual(ww._clamp((300, 900), (228, 214), work), (-228, 796))

    def test_position_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'positions' / 'position.json'
            self.assertIsNone(ww._load_position(path))
            ww._save_position(path, (-720, 45))
            self.assertEqual(ww._load_position(path), (-720, 45))
            for data in ('{', '{"x": true, "y": 23}', '{"x": 0, "y": 99999999999}', 'null'):
                path.write_text(data, encoding='utf-8')
                self.assertIsNone(ww._load_position(path))

    def test_off_does_not_start_a_thread(self):
        def unexpected(*args):
            self.fail(args)
        window = ww.WidgetWindow(unexpected, unexpected, unexpected, '__unused__.json')
        window.configure(False, True)
        self.assertIsNone(window._thread)
        window.shutdown()
        window.configure(True, True)
        self.assertIsNone(window._thread)


@unittest.skipUnless(os.name == 'nt' and os.environ.get('BONDDESK_NATIVE_WIDGET_TEST') == '1',
                     '需要显式启用真实桌面小窗验证')
class WidgetDesktop(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.position = Path(folder.name) / 'window.json'
        self.errors = []
        self.closed = threading.Event()
        self.state = dict(phase='running', elapsed=100, total=100, completed=39, quartz=90, cards=3)
        self.window = ww.WidgetWindow(lambda: self.state.copy(), self.closed.set, self.errors.append, self.position)
        self.addCleanup(self.window.shutdown)
        self.u = c.WinDLL('user32')
        self.u.IsWindowVisible.argtypes = [w.HWND]
        self.u.IsWindow.argtypes = [w.HWND]
        self.u.GetWindowLongW.argtypes = [w.HWND, c.c_int]
        self.u.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]

    def wait(self, condition):
        limit = time.monotonic() + 6
        while time.monotonic() < limit:
            if self.errors:
                self.fail(self.errors)
            if condition():
                return
            time.sleep(0.02)
        self.fail('小窗未进入预期状态')

    def test_visibility_topmost_drag_restart(self):
        self.window.configure(True, False)
        self.wait(lambda: self.window._window and self.window._window.shown)
        view = self.window._window
        hwnd = view.hwnd
        style = lambda: self.u.GetWindowLongW(hwnd, -20)
        self.assertTrue(self.u.IsWindowVisible(hwnd))
        for bit in (ww._WS_EX_LAYERED, ww._WS_EX_NOACTIVATE, ww._WS_EX_TOOLWINDOW):
            self.assertTrue(style() & bit)
        self.assertFalse(style() & 8)
        self.assertEqual(view.size, (round(228 * view.last[0]), round(214 * view.last[0])))
        self.window.configure(True, True)
        self.wait(lambda: style() & 8)
        prior = view.last
        time.sleep(0.35)
        self.assertIs(prior, view.last)  # 相同内容不重画
        self.state.update(elapsed=101, phase='error', reason='礼装识别失败', detail='测试小窗')
        self.wait(lambda: view.last and view.last[1] == self.state)
        self.assertIn('测试小窗', view.tooltip_text)
        # 仅向自己的测试窗口发鼠标消息，替换此窗口的鼠标读取方法，不移动或捕获真实指针。
        x, y = view.xy
        def test_cursor(out):
            pt = c.cast(out, w.LPPOINT).contents
            pt.x, pt.y = x - 10, y - 20
            return True
        view.u.GetCursorPos = test_cursor
        view.u.SetCapture = view.u.ReleaseCapture = lambda *args: 1
        view.u.GetAsyncKeyState = lambda key: -32768
        for msg in (0x201, 0x200, 0x202):
            # 客户区原点在不同线程的 DPI 虚拟化下仍是原点。
            self.assertTrue(self.u.PostMessageW(hwnd, msg, 0, 0))
        self.wait(lambda: ww._load_position(self.position) == (x - 10, y - 20))
        self.window.configure(False, True)
        self.wait(lambda: not self.u.IsWindowVisible(hwnd))
        self.assertFalse(self.closed.is_set())
        self.window.configure(True, False)
        self.wait(lambda: self.u.IsWindowVisible(hwnd) and not style() & 8)
        self.assertTrue(self.u.PostMessageW(hwnd, ww._WM_CLOSE, 0, 0))
        self.wait(self.closed.is_set)
        self.assertFalse(self.u.IsWindowVisible(hwnd))
        self.window.shutdown()
        self.assertFalse(self.u.IsWindow(hwnd))
        again = ww.WidgetWindow(lambda: self.state, self.closed.set, self.errors.append, self.position)
        self.addCleanup(again.shutdown)
        again.configure(True, False)
        self.wait(lambda: again._window and again._window.shown)
        self.assertEqual(again._window.xy, (x - 10, y - 20))
        again.shutdown()
        self.assertFalse(self.errors)

    def test_failed_render_allows_retry(self):
        def broken():
            raise RuntimeError('broken-private-state')
        self.window.snapshot = broken
        self.window.configure(True, True)
        for _ in range(100):
            if self.errors:
                break
            time.sleep(0.02)
        self.assertEqual(len(self.errors), 1)
        self.assertNotIn('broken-private-state', self.errors.pop())
        self.window.snapshot = lambda: self.state
        self.window.configure(True, False)
        self.wait(lambda: self.window._window and self.window._window.shown)
