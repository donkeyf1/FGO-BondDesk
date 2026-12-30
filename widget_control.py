"""桌面小窗的单任务控制。只在周回线程碰到安全边界时兑现预约。"""
import ctypes
from ctypes import wintypes
import os
import threading
import time


class RoundPause(Exception):
    """尚未出击，或结算已写入且本批 BBC 已停止。"""

    def __init__(self, *, immediate=False):
        super().__init__()
        self.immediate = immediate


class PauseControl:
    def __init__(self):
        self._lock = threading.Lock()
        self._mode = ''
        self.stopped = False
        self.battle_paused = False
        self.ap_list_paused = False

    @property
    def mode(self):
        with self._lock:
            return self._mode

    def request(self, action):
        with self._lock:
            if action == 'now':
                self._mode = 'now'
            elif action == 'after' and not self._mode:
                self._mode = 'after'
            elif action == 'cancel' and self._mode == 'after':
                self._mode = ''
            else:
                return False
            return True

    def take(self):
        # 领取与撤回互斥。领取后菜单显示正在暂停，不再承诺可以撤回。
        with self._lock:
            if self._mode != 'after':
                return False
            self._mode = 'now'
            return True

    def take_result(self):
        """本批已记账时两种暂停共用同一停机路径，仍可区分玩家点了哪一项。"""
        with self._lock:
            action = self._mode
            if action:
                self._mode = 'now'
            return action

    def boundary(self):
        if self.take():
            raise RoundPause()


def focus_resume_page(token):
    """只还原认领此次继续请求的手帐窗口，浏览器不允许前台切换时仍保留确认页。"""
    if os.name != 'nt':
        return
    u = ctypes.WinDLL('user32')
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    u.EnumWindows.argtypes = [callback, wintypes.LPARAM]
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    for name in ('IsIconic', 'IsWindowVisible', 'SetForegroundWindow'):
        getattr(u, name).argtypes = [wintypes.HWND]
    u.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    marker = '羁绊手帐 · 继续周回 ' + token
    found = []

    @callback
    def match(hwnd, _):
        title = ctypes.create_unicode_buffer(512)
        if u.IsWindowVisible(hwnd) and u.GetWindowTextW(hwnd, title, len(title)) and marker in title.value:
            found.append(hwnd)
            return False
        return True

    for _ in range(8):
        u.EnumWindows(match, 0)
        if found:
            hwnd = found[0]
            if u.IsIconic(hwnd):
                u.ShowWindowAsync(hwnd, 9)
            u.SetForegroundWindow(hwnd)
            break
        time.sleep(.05)
