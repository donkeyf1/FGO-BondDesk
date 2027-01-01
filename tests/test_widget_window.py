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
    def test_detail_placement_keeps_widget_free(self):
        work = (-1280, 0, 0, 720)
        size, tip = (285, 268), (393, 285)
        self.assertEqual(ww._detail_position((-1280, 0), size, tip, work, 10), (-985, 0))
        self.assertEqual(ww._detail_position((-285, 452), size, tip, work, 10), (-688, 435))
        self.assertEqual(ww._detail_position((180, 340), size, tip, (0, 0, 640, 960), 10), (126, 45))

    def test_menu_actions(self):
        def options(phase, pinned=False, **kwargs):
            return [key for key, _ in ww._menu_items(dict(phase=phase, **kwargs), pinned) if key]
        self.assertEqual(options('running'), ['after', 'now', 'pin', 'close'])
        self.assertEqual(options('cards', True, pausing='after'), ['cancel', 'now', 'unpin', 'close'])
        self.assertEqual(options('team', pausing='now'), ['pin', 'close'])
        self.assertEqual(options('paused', canResume=True), ['resume', 'pin', 'close'])
        self.assertEqual(options('error', canResume=True), ['resume', 'pin', 'close'])
        self.assertEqual(options('done'), ['pin', 'close'])
        self.assertEqual(options('idle', True), ['unpin', 'close'])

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
        self.assertEqual(view.size, (round(228 * view.last[0]), round(178 * view.last[0])))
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

    def test_toggle_characters_keeps_panel_and_remembers_compact_drag(self):
        self.window.configure(True,True)
        self.wait(lambda: self.window._window and self.window._window.shown)
        view = self.window._window
        original = view.xy
        scale = view.last[0]
        self.state.update(phase='paused', characters=False)
        self.wait(lambda: view.last and view.last[1] == self.state)
        self.assertEqual(view.size, (round(228*scale),round(70*scale)))
        self.assertEqual(view.xy[1]+view.size[1], original[1]+round(178*scale))
        self.assertTrue(self.u.GetWindowLongW(view.hwnd,-20) & 8)
        x, y = view.xy
        def test_cursor(out):
            pt = c.cast(out, w.LPPOINT).contents
            pt.x, pt.y = x - 8, y - 12
            return True
        view.u.GetCursorPos = test_cursor
        view.u.SetCapture = view.u.ReleaseCapture = lambda *args: 1
        view.u.GetAsyncKeyState = lambda key: -32768
        for msg in (0x201,0x200,0x202):
            self.assertTrue(self.u.PostMessageW(view.hwnd,msg,0,0))
        restored = original[0] - 8, original[1] - 12
        self.wait(lambda: ww._load_position(self.position) == restored)
        self.window.shutdown()
        again = ww.WidgetWindow(lambda: self.state.copy(), self.closed.set, self.errors.append, self.position)
        self.addCleanup(again.shutdown)
        again.configure(True,False)
        self.wait(lambda: again._window and again._window.shown)
        self.assertEqual(again._window.xy, (x-8,y-12))
        self.state['characters']=True
        self.wait(lambda: again._window.last and again._window.last[1]==self.state)
        self.assertEqual(again._window.xy,restored)
        self.assertFalse(self.errors)

    def test_hover_long_title_survives_status_refresh_and_resets_on_leave(self):
        self.state.update(title='【2027年新年】每日替换 搜集种火<剑·骑篇> 极级', phase='paused')
        self.window.configure(True, False)
        self.wait(lambda: self.window._window and self.window._window.shown)
        view = self.window._window
        view.u.TrackMouseEvent = lambda info: True
        def hover():
            for msg in (ww._WM_MOUSEMOVE, ww._WM_MOUSEHOVER):
                self.assertTrue(self.u.PostMessageW(view.hwnd,msg,0,0))
            self.wait(lambda: view.hover and view.tip_frame)
        hover()
        self.assertEqual(view.tip_frame[2],0)
        start = view.title_since
        self.wait(lambda: view.tip_frame[2] > 1)
        self.state.update(elapsed=101, quartz=1)
        self.wait(lambda: view.last[1].get('elapsed') == 101)
        self.assertEqual(view.title_since,start)
        self.assertGreater(view.tip_frame[2],0)
        self.assertTrue(self.u.PostMessageW(view.hwnd,ww._WM_MOUSELEAVE,0,0))
        self.wait(lambda: not view.hover)
        self.assertIsNone(view.tip_frame)
        self.assertIsNone(view.title_strip)
        hover()
        self.assertGreater(view.title_since,start)
        self.assertEqual(view.tip_frame[2],0)
        self.state.update(title='剑·骑 极级')
        self.wait(lambda: view.last[1].get('title')=='剑·骑 极级' and view.title_strip is None and view.tip_frame is None)
        self.assertTrue(self.u.IsWindowVisible(view.tip))
        self.assertIsNone(view.tip_frame)

    def test_hover_update_leave_and_menu(self):
        actions = []
        self.window.on_action = lambda action, state: actions.append((action, state))
        self.window.configure(True, True)
        self.wait(lambda: self.window._window and self.window._window.shown)
        view = self.window._window
        self.assertTrue(view.tip)
        self.assertFalse(self.u.IsWindowVisible(view.tip))
        for bit in (ww._WS_EX_TRANSPARENT, ww._WS_EX_NOACTIVATE, ww._WS_EX_LAYERED):
            self.assertTrue(self.u.GetWindowLongW(view.tip, -20) & bit)
        # 只对本测试窗口模拟几条消息，不移动桌面鼠标，也不弹出实际菜单。
        view.u.TrackMouseEvent = lambda info: True
        view.u.GetCursorPos = lambda pos: True
        def select(*args):
            self.state.update(phase='done')
            return 1
        view.u.TrackPopupMenu = select
        def post(*messages):
            for msg in messages:
                self.assertTrue(self.u.PostMessageW(view.hwnd, msg, 0, 0))
        post(ww._WM_MOUSEMOVE, ww._WM_MOUSEHOVER)
        self.wait(lambda: self.u.IsWindowVisible(view.tip))
        self.state.update(quartzTarget=300, cardsTarget=12, quartz=120)
        self.wait(lambda: view.last and view.last[1].get('quartz') == 120)
        self.assertTrue(self.u.IsWindowVisible(view.tip))
        post(ww._WM_MOUSELEAVE)
        self.wait(lambda: not self.u.IsWindowVisible(view.tip))
        post(ww._WM_MOUSEMOVE, ww._WM_MOUSEHOVER)
        self.wait(lambda: self.u.IsWindowVisible(view.tip))
        post(0x205)
        self.wait(lambda: actions)
        self.assertEqual(actions[0][0], 'after')
        self.assertEqual(actions[0][1]['phase'], 'running')
        self.assertFalse(self.u.IsWindowVisible(view.tip))
        post(ww._WM_MOUSEMOVE, ww._WM_MOUSEHOVER)
        self.wait(lambda: self.u.IsWindowVisible(view.tip))
        self.window.configure(False, False)
        self.wait(lambda: not self.u.IsWindowVisible(view.tip))
        self.window.shutdown()
        self.assertFalse(self.u.IsWindow(view.tip))
        self.assertFalse(self.errors)

    def test_shield_drops_stop_and_do_not_replay_when_shown_again(self):
        self.state.update(job='one',key='plan',quartz=12,cards=6)
        self.window.configure(True, False)
        self.wait(lambda: self.window._window and self.window._window.shown)
        view = self.window._window
        original = view._blit
        origin = view.xy,view.size
        frames = []
        def capture(hwnd, image, point):
            original(hwnd,image,point)
            if hwnd == view.hwnd:
                frames.append(hash(image.tobytes()))
        view._blit = capture
        self.state.update(quartz=30,cards=9)
        view.wake()
        self.wait(lambda: len(set(frames)) >= 3)
        self.wait(lambda: view.spill.active is None and
                  frames[-1] == hash(ww._render(self.state,view.last[0],view.spill.scene(9)).tobytes()))
        self.assertNotEqual(frames[-1],hash(ww._render(self.state,view.last[0]).tobytes()))
        self.assertEqual((view.xy,view.size), origin)
        final_count = len(frames)
        time.sleep(.3)
        self.assertEqual(len(frames),final_count)
        self.state.update(elapsed=80)
        view.wake()
        self.wait(lambda: len(frames)>final_count)
        self.assertEqual(frames[-1],hash(ww._render(
            self.state,view.last[0],view.spill.scene(10)).tobytes()))
        self.window.configure(False,False)
        self.wait(lambda: not self.u.IsWindowVisible(view.hwnd))
        self.state.update(quartz=90,cards=15)
        self.window.configure(True,False)
        self.wait(lambda: view.shown and view.last and view.last[1]==self.state)
        self.assertIsNone(view.spill.active)
        self.assertFalse(self.errors)

    def test_switch_removes_ground_immediately_and_stops_repainting(self):
        self.state.update(job='one',key='plan',quartz=12,cards=6,lootDrops=True)
        self.window.configure(True, False)
        self.wait(lambda: self.window._window and self.window._window.shown)
        view = self.window._window
        original = view._blit
        origin = view.xy,view.size
        tray = hash(ww._render(self.state,view.last[0]).tobytes())
        frames = []
        def capture(hwnd,image,point):
            original(hwnd,image,point)
            if hwnd == view.hwnd:
                frames.append(hash(image.tobytes()))
        view._blit = capture
        def change(**kwargs):
            self.state.update(kwargs)
            view.wake()
            self.wait(lambda: view.last and view.last[1] == self.state)
        change(quartz=120,cards=40)
        self.wait(lambda: len(set(frames))>=3)
        self.assertIsNotNone(view.spill.active)
        change(lootDrops=False)
        self.assertEqual(frames[-1],tray)
        self.assertIsNone(view.spill.active)
        change(quartz=121,cards=41)
        self.assertEqual(frames[-1],tray)
        stopped = len(frames)
        time.sleep(.3)
        self.assertEqual(len(frames),stopped)
        change(lootDrops=True)
        self.assertIsNone(view.spill.active)
        self.assertNotEqual(frames[-1],tray)
        self.assertEqual(frames[-1],hash(ww._render(self.state,view.last[0],view.spill.scene(0)).tobytes()))
        change(quartz=122)
        self.assertIsNotNone(view.spill.active)
        self.assertEqual((view.xy,view.size),origin)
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
