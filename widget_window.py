"""独立的 Win32 小窗。所有窗口及绘图操作只在小窗线程进行，不占用周回线程。"""
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import struct
import threading
import time

from widget_loot import Spill


def _load_placement(path):
    try:
        point = json.loads(path.read_text(encoding='utf-8'))
        x, y = point['x'], point['y']
        if all(type(n) is int and -(2**30) < n < 2**30 for n in (x, y)):
            # 旧坐标是带人物时的左上角。精简窗贴顶时它可能落在上一块屏幕。
            panel = point.get('panelY')
            if type(panel) is int and y <= panel <= y + 1024:
                return (x, y), (x, panel)
            return (x, y), None
    except (OSError, TypeError, ValueError, KeyError):
        pass
    return None, None


def _load_position(path):
    return _load_placement(path)[0]


def _save_position(path, xy, *, panel_y=None):
    # 只保存屏幕坐标，目录只读时仍能正常显示和拖动。
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(f'.{os.getpid()}.tmp')
        data = dict(x=xy[0], y=xy[1])
        if panel_y is not None:
            data['panelY'] = panel_y
        temp.write_text(json.dumps(data), encoding='utf-8')
        temp.replace(path)
    except OSError:
        pass


def _clamp(point, size, work):
    """使用显示器工作区（可有负坐标），屏幕拔出后小窗仍能找回。"""
    left, top, right, bottom = work
    max_x, max_y = right - size[0], bottom - size[1]
    x, y = point if point is not None else (max_x - 24, max_y - 24)
    return max(left, min(x, max_x)), max(top, min(y, max_y))


def _render(state, scale, drop=None):
    from widget_render import render
    return render(state, scale=scale, drop=drop)


def _detail_position(xy, size, tip, work, gap):
    """优先水平并排，靠近屏幕边缘时切换方向。"""
    x, y = xy
    w, h = size
    tw, th = tip
    left, top, right, bottom = work
    options = [
        (right - x - w - tw - gap, (x + w + gap, y + h - th)),
        (x - tw - gap - left, (x - tw - gap, y + h - th)),
        (y - th - gap - top, (x + (w - tw)//2, y - th - gap)),
        (bottom - y - h - th - gap, (x + (w - tw)//2, y + h + gap)),
    ]
    point = next((pt for space, pt in options if space >= 0), max(options)[1])
    return _clamp(point, tip, work)


def _menu_items(state, pinned):
    items = []
    if state.get('canResume'):
        items.append(('resume', '继续周回…'))
    elif state.get('running', state.get('phase', 'idle') not in ('paused', 'error', 'done', 'idle')):
        if state.get('pausing') == 'now':
            items.append(('', '正在暂停…'))
        else:
            items.append(('cancel', '取消本局结束后暂停') if state.get('pausing') == 'after'
                         else ('after', '本局结束后暂停'))
            items.append(('now', '立即暂停'))
    if items:
        items.append(('', ''))
    items.append(('unpin', '取消置顶') if pinned else ('pin', '始终置顶'))
    items.append(('close', '关闭小窗'))
    return items


class WidgetWindow:
    """configure 只提交显示意图，允许在设置和服务器线程中调用。"""
    def __init__(self, snapshot, on_close, on_error, position_file, on_action=None):
        self.snapshot = snapshot
        self.on_action = on_action
        self.on_close = on_close
        self.on_error = on_error
        self.position_file = Path(position_file)
        self._lock = threading.Lock()
        self._thread = self._window = None
        self._visible = self._topmost = self._stopped = False

    def configure(self, visible, topmost):
        with self._lock:
            if self._stopped:
                return
            self._visible, self._topmost = bool(visible), bool(topmost)
            if visible and self._thread is None:
                self._thread = threading.Thread(target=self._run, name='BondDeskWidget', daemon=True)
                self._thread.start()
            elif self._window:
                self._window.wake()

    def shutdown(self):
        with self._lock:
            self._stopped = True
            if self._window:
                self._window.wake()
            worker = self._thread
        if worker and worker is not threading.current_thread():
            worker.join(1.5)

    def _run(self):
        failure = None
        try:
            _Overlay(self).loop()
        except Exception as exc:
            # 小窗出错不能中断战斗，也不向诊断记录复制画面或任务数据。
            failure = '周回小窗无法显示（' + type(exc).__name__ + '）。请重新开启小窗。'
        finally:
            with self._lock:
                self._window = self._thread = None
                notify = failure and not self._stopped
                if notify:
                    self._visible = False
            if notify:
                self.on_error(failure)


_REFRESH = 0x8000 + 61
_TICK, _DRAG, _TITLE, _SPILL = 1, 2, 3, 4
_WM_TIMER, _WM_CLOSE = 0x113, 0x10
_WM_MOUSEMOVE, _WM_MOUSEHOVER, _WM_MOUSELEAVE = 0x200, 0x2a1, 0x2a3
_TME_HOVER, _TME_LEAVE, _TME_CANCEL = 1, 2, 0x80000000
_WS_EX_TRANSPARENT = 0x20
_WS_EX_LAYERED, _WS_EX_NOACTIVATE, _WS_EX_TOOLWINDOW = 0x80000, 0x8000000, 0x80
_SWP_NOACTIVATE, _SWP_NOSIZE, _SWP_NOMOVE, _SWP_NOZORDER = 16, 1, 2, 4
_HWND_TOPMOST, _HWND_NOTOPMOST = -1, -2


class _WindowClass(c.Structure):
    _fields_ = [('style', w.UINT), ('wndproc', c.c_void_p), ('classExtra', c.c_int),
                ('windowExtra', c.c_int), ('instance', w.HINSTANCE), ('icon', w.HICON),
                ('cursor', w.HANDLE), ('brush', w.HBRUSH), ('menu', w.LPCWSTR), ('name', w.LPCWSTR)]


class _Monitor(c.Structure):
    _fields_ = [('size', w.DWORD), ('rect', w.RECT), ('work', w.RECT), ('flags', w.DWORD)]


class _MouseTrack(c.Structure):
    _fields_ = [('size', w.DWORD), ('flags', w.DWORD), ('hwnd', w.HWND), ('delay', w.DWORD)]


def _bind(dll, name, result, *args):
    function = getattr(dll, name)
    function.restype, function.argtypes = result, args
    return function


def _check(value):
    if not value:
        raise c.WinError(c.get_last_error())
    return value


class _Overlay:
    def __init__(self, owner):
        self.owner = owner
        self.hwnd = self.tip = None
        self.shown = self.menu_active = False
        self.tracking = self.hover = False
        self.title_strip = self.tip_frame = None
        self.title_since = 0.
        self.spill = Spill()
        self.drag = self.pinned = self.last = self.error = None
        self.size = (1, 1)
        legacy, self.panel = _load_placement(owner.position_file)
        self.xy = self.panel or legacy
        self.drag_origin = None
        self.art_offset = 0
        self.u = u = c.WinDLL('user32', use_last_error=True)
        self.g = g = c.WinDLL('gdi32', use_last_error=True)
        h, p, i, d, b = w.HANDLE, c.c_void_p, c.c_int, w.DWORD, w.BOOL
        # 明确指针和返回值的宽度，避免 64 位窗口句柄被 ctypes 默认截断。
        _bind(u, 'RegisterClassW', w.ATOM, p)
        _bind(u, 'UnregisterClassW', b, w.LPCWSTR, h)
        _bind(u, 'DefWindowProcW', w.LPARAM, h, w.UINT, w.WPARAM, w.LPARAM)
        _bind(u, 'CreateWindowExW', h, d, w.LPCWSTR, w.LPCWSTR, d, i, i, i, i, h, h, h, p)
        _bind(u, 'DestroyWindow', b, h)
        _bind(u, 'LoadCursorW', h, h, p)
        _bind(u, 'GetMessageW', i, p, h, w.UINT, w.UINT)
        _bind(u, 'DispatchMessageW', w.LPARAM, p)
        _bind(u, 'PostMessageW', b, h, w.UINT, w.WPARAM, w.LPARAM)
        _bind(u, 'TrackMouseEvent', b, p)
        _bind(u, 'SetTimer', w.WPARAM, h, w.WPARAM, w.UINT, p)
        _bind(u, 'KillTimer', b, h, w.WPARAM)
        _bind(u, 'ShowWindow', b, h, i)
        _bind(u, 'SetWindowPos', b, h, h, i, i, i, i, w.UINT)
        _bind(u, 'MonitorFromPoint', h, w.POINT, d)
        _bind(u, 'GetMonitorInfoW', b, h, p)
        _bind(u, 'GetCursorPos', b, p)
        _bind(u, 'SetCapture', h, h)
        _bind(u, 'GetAsyncKeyState', c.c_short, i)
        _bind(u, 'CreatePopupMenu', h)
        _bind(u, 'AppendMenuW', b, h, w.UINT, w.WPARAM, w.LPCWSTR)
        _bind(u, 'TrackPopupMenu', w.UINT, h, w.UINT, i, i, i, h, p)
        _bind(u, 'DestroyMenu', b, h)
        _bind(u, 'UpdateLayeredWindow', b, h, h, p, p, h, p, d, p, d)
        _bind(g, 'CreateCompatibleDC', h, h)
        _bind(g, 'CreateDIBSection', h, h, p, w.UINT, p, h, d)
        _bind(g, 'SelectObject', h, h, h)
        _bind(g, 'DeleteObject', b, h)
        _bind(g, 'DeleteDC', b, h)
        if hasattr(u, 'SetThreadDpiAwarenessContext'):
            _bind(u, 'SetThreadDpiAwarenessContext', h, h)(-4)  # Per-monitor v2，仅本线程
        if hasattr(u, 'GetDpiForWindow'):
            _bind(u, 'GetDpiForWindow', w.UINT, h)

    def wake(self):
        self.u.PostMessageW(self.hwnd, _REFRESH, 0, 0)

    def loop(self):
        u = self.u
        callback = c.WINFUNCTYPE(w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPARAM)(self._dispatch)
        instance = _bind(c.WinDLL('kernel32'), 'GetModuleHandleW', w.HMODULE, w.LPCWSTR)(None)
        name = f'BondDeskWidget_{id(self):x}'
        cls = _WindowClass(wndproc=c.cast(callback, c.c_void_p), instance=instance,
                           cursor=u.LoadCursorW(None, 32649), name=name)
        _check(u.RegisterClassW(c.byref(cls)))
        try:
            flags = _WS_EX_LAYERED | _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE
            self.hwnd = _check(u.CreateWindowExW(flags, name, '羁绊手帐 · 周回小窗',
                0x80000000, *(self.xy or (0, 0)), 1, 1, None, None, instance, None))
            # 两窗共用同一线程，详情只负责绘制，不获得焦点或拦截点击。
            self.tip = u.CreateWindowExW(flags | _WS_EX_TRANSPARENT, 'STATIC', '周回详情',
                0x80000000, 0, 0, 1, 1, self.hwnd, None, instance, None)
            with self.owner._lock:
                self.owner._window = self
            self.wake()
            message = w.MSG()
            while True:
                result = u.GetMessageW(c.byref(message), None, 0, 0)
                if result < 0:
                    raise c.WinError(c.get_last_error())
                if result == 0:
                    break
                u.DispatchMessageW(c.byref(message))
            if self.error:
                raise self.error
        finally:
            with self.owner._lock:
                self.owner._window = None
            if self.tip:
                u.DestroyWindow(self.tip)
            if self.hwnd:
                u.DestroyWindow(self.hwnd)
            u.UnregisterClassW(name, instance)

    @property
    def tooltip_text(self):
        from widget_render import detail_text
        return detail_text(self.last[1]) if self.last else ''

    def _track(self, cancel=False):
        flags = _TME_HOVER | _TME_LEAVE | (_TME_CANCEL if cancel else 0)
        event = _MouseTrack(c.sizeof(_MouseTrack), flags, self.hwnd, 240)
        ok = self.u.TrackMouseEvent(c.byref(event))
        self.tracking = bool(ok and not cancel)

    def _hide_tip(self):
        if self.title_strip is not None:
            self.u.KillTimer(self.hwnd, _TITLE)
            self.title_strip = self.tip_frame = None
        if self.tracking:
            self._track(cancel=True)
        if self.hover:
            self.hover = False
            self.u.ShowWindow(self.tip, 0)

    def _show_tip(self):
        if not (self.tip and self.tracking and self.shown and self.last) or self.drag or self.menu_active:
            return
        from widget_render import detail_title, render_details
        scale, state = self.last
        _, strip = detail_title(state, scale)
        now = time.monotonic()
        if strip is not self.title_strip:
            if strip is None:
                self.u.KillTimer(self.hwnd, _TITLE)
                self.tip_frame = None
            else:
                self.title_since = now
                _check(self.u.SetTimer(self.hwnd, _TITLE, 32, None))
            self.title_strip = strip
        seconds = now - self.title_since
        image = render_details(state, scale, title_seconds=seconds)
        point = _detail_position(self.xy, self.size, image.size, self._work(self.xy), round(scale * 9))
        self.tip_frame = (image, point, strip.offset(seconds)) if strip else None
        self._blit(self.tip, image, point)
        if not self.hover:
            self.u.ShowWindow(self.tip, 4)
            self.hover = True

    def _scroll_title(self):
        if not (self.hover and self.title_strip and self.tip_frame):
            return
        image, point, previous = self.tip_frame
        offset = self.title_strip.offset(time.monotonic() - self.title_since)
        if offset != previous:
            self.title_strip.paint(image, offset)
            self._blit(self.tip, image, point)
            self.tip_frame = image, point, offset

    def _work(self, point):
        u = self.u
        monitor = u.MonitorFromPoint(w.POINT(*(point or (0, 0))), 2)  # MONITOR_DEFAULTTONEAREST
        info = _Monitor(size=c.sizeof(_Monitor))
        _check(u.GetMonitorInfoW(monitor, c.byref(info)))
        rect = info.work
        return rect.left, rect.top, rect.right, rect.bottom

    def _scale(self):
        dpi = self.u.GetDpiForWindow(self.hwnd) if hasattr(self.u, 'GetDpiForWindow') else 96
        return min(4., max(.5, (dpi or 96) / 96))

    def _paint(self, image, scale):
        from widget_render import HEIGHT, PANEL_HEIGHT
        # 白色面板坐标仅由初始定位或拖动确定。贴顶展开人物时只临时下移，
        # 不用被工作区裁过的窗口坐标反推面板位置，也不用虚拟人物区选择屏幕。
        self.art_offset = round(HEIGHT * scale) - image.height
        panel_offset = image.height - round(PANEL_HEIGHT * scale)
        self.size = image.size
        if self.panel is None:
            if self.xy is None:
                x, y = _clamp(None, self.size, self._work(None))
            else:
                x, y = self.xy[0], self.xy[1] + self.art_offset
            self.panel = x, y + panel_offset
        self.xy = _clamp((self.panel[0], self.panel[1] - panel_offset), self.size, self._work(self.panel))
        self._blit(self.hwnd, image, self.xy)

    def _blit(self, hwnd, image, point):
        # UpdateLayeredWindow 使用自上而下的 BGRA 预乘像素，以保留透明发丝和圆角。
        width, height = image.size
        pixels = image.convert('RGBa').tobytes('raw', 'BGRa')
        header = struct.pack('<IiiHH6I', 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        bits, blend = c.c_void_p(), (c.c_ubyte * 4)(0, 0, 255, 1)
        dc = _check(self.g.CreateCompatibleDC(None))
        bitmap = old = None
        try:
            bitmap = _check(self.g.CreateDIBSection(dc, header, 0, c.byref(bits), None, 0))
            c.memmove(bits, pixels, len(pixels))
            old = _check(self.g.SelectObject(dc, bitmap))
            _check(self.u.UpdateLayeredWindow(hwnd, None, c.byref(w.POINT(*point)),
                   c.byref(w.SIZE(*image.size)), dc, c.byref(w.POINT()), 0, c.byref(blend), 2))
        finally:
            if old:
                self.g.SelectObject(dc, old)
            if bitmap:
                self.g.DeleteObject(bitmap)
            self.g.DeleteDC(dc)

    def _refresh(self):
        with self.owner._lock:
            stopped, visible, pinned = self.owner._stopped, self.owner._visible, self.owner._topmost
        if stopped or not visible:
            self._hide_tip()
            self.u.KillTimer(self.hwnd, _SPILL)
            self.spill.suspend()
            if self.menu_active:
                self.u.EndMenu()
            self._stop_drag()
            if self.shown:
                self.u.KillTimer(self.hwnd, _TICK)
                self.u.ShowWindow(self.hwnd, 0)
                self.shown = False
                self.last = self.pinned = None
            if stopped:
                self.u.PostQuitMessage(0)
            return
        if self.drag is not None:
            return
        scale = self._scale()
        state = dict(self.owner.snapshot())
        if self.last != (scale, state):
            now = time.monotonic()
            playing = self.spill.active is not None
            self.spill.observe(state, now)
            drop = self.spill.scene(now)
            if self.spill.active and not playing:
                if not self.u.SetTimer(self.hwnd, _SPILL, 32, None):
                    self.spill.active = None
                    drop = self.spill.scene(now)
            elif playing and not self.spill.active:
                self.u.KillTimer(self.hwnd, _SPILL)
            self._paint(_render(state, scale, drop), scale)
            self.last = scale, state
            if self.hover:
                self._show_tip()
        if self.pinned != pinned:
            z = _HWND_TOPMOST if pinned else _HWND_NOTOPMOST
            _check(self.u.SetWindowPos(self.hwnd, z, 0, 0, 0, 0, _SWP_NOACTIVATE | _SWP_NOSIZE | _SWP_NOMOVE))
            self.pinned = pinned
        if not self.shown:
            self.u.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
            _check(self.u.SetTimer(self.hwnd, _TICK, 250, None))
            self.shown = True

    def _drop_frame(self):
        # 仅复用上次快照，落地即停止计时。不会提高对周回线程的轮询频率。
        if not self.spill.active or not self.shown:
            return
        drop = self.spill.scene(time.monotonic())
        if not self.spill.active:
            self.u.KillTimer(self.hwnd, _SPILL)
        if self.drag is not None or not self.last:
            self.last = None
            return
        scale, state = self.last
        self._blit(self.hwnd, _render(state, scale, drop), self.xy)

    def _move(self):
        point = w.POINT()
        button = 2 if self.u.GetSystemMetrics(23) else 1  # SM_SWAPBUTTON
        if not self.u.GetAsyncKeyState(button) & 0x8000 or not self.u.GetCursorPos(c.byref(point)):
            self._stop_drag()
            return
        xy = (point.x - self.drag[0], point.y - self.drag[1])
        if xy != self.xy:
            self.xy = xy
            self.u.SetWindowPos(self.hwnd, None, *xy, 0, 0, _SWP_NOACTIVATE | _SWP_NOSIZE | _SWP_NOZORDER)

    def _stop_drag(self):
        if self.drag is None:
            return
        self.drag = None
        self.u.KillTimer(self.hwnd, _DRAG)
        self.u.ReleaseCapture()
        origin, self.drag_origin = self.drag_origin, None
        if origin == self.xy:
            self.wake()
            return
        from widget_render import WIDTH, HEIGHT, PANEL_HEIGHT
        center = tuple(n + length // 2 for n, length in zip(self.xy, self.size))
        # 跨屏拖动期间暂停重画，松开时按目标屏的 DPI 排布，不能沿用源屏偏移。
        scale = self._scale()
        height, compact = round(HEIGHT * scale), round(PANEL_HEIGHT * scale)
        visible = compact if self.art_offset else height
        self.xy = _clamp(self.xy, (round(WIDTH * scale), visible), self._work(center))
        self.panel = self.xy[0], self.xy[1] + visible - compact
        self.last = None
        _save_position(self.owner.position_file, (self.xy[0], self.xy[1] + visible - height),
                       panel_y=self.panel[1])
        self.wake()

    def _menu(self):
        pt = w.POINT()
        if self.menu_active or not self.u.GetCursorPos(c.byref(pt)):
            return
        self._hide_tip()
        state = dict(self.owner.snapshot())
        items = _menu_items(state, self.pinned) if self.owner.on_action else [('close', '关闭小窗')]
        menu = _check(self.u.CreatePopupMenu())
        try:
            self.menu_active = True
            for index, (action, label) in enumerate(items, 1):
                flags = 0 if action else 1 if label else 0x800  # 启用、禁用、分隔线
                self.u.AppendMenuW(menu, flags, index, label)
            command = self.u.TrackPopupMenu(menu, 0x182, pt.x, pt.y, 0, self.hwnd, None)
        finally:
            self.menu_active = False
            self.u.DestroyMenu(menu)
        if not 1 <= command <= len(items) or not self.shown:
            return
        action = items[command-1][0]
        if action == 'close':
            self.u.PostMessageW(self.hwnd, _WM_CLOSE, 0, 0)
        elif action:
            self.owner.on_action(action, state)
            self.wake()

    def _dispatch(self, hwnd, message, param, value):
        # ctypes 回调不能向外抛异常。退出消息循环后，再由窗口线程报告。
        try:
            if message == 0x21:  # WM_MOUSEACTIVATE
                return 3  # MA_NOACTIVATE
            if message == _REFRESH or (message == _WM_TIMER and param == _TICK):
                self._refresh()
            elif message == _WM_TIMER and param == _TITLE:
                self._scroll_title()
            elif message == _WM_TIMER and param == _SPILL:
                self._drop_frame()
            elif message == _WM_CLOSE:
                with self.owner._lock:
                    manual = self.owner._visible and not self.owner._stopped
                    self.owner._visible = False
                self._refresh()
                if manual:
                    self.owner.on_close()
            elif message == 0x201 and self.shown:  # WM_LBUTTONDOWN
                self._hide_tip()
                self.drag_origin = self.xy
                self.drag = (c.c_short(value).value, c.c_short(value >> 16).value)
                self.u.SetCapture(hwnd)
                self.u.SetTimer(hwnd, _DRAG, 16, None)
            elif self.drag is not None and (message == _WM_MOUSEMOVE or (message == _WM_TIMER and param == _DRAG)):
                self._move()
            elif message == _WM_MOUSEMOVE and self.shown and not self.menu_active and not self.tracking:
                self._track()
            elif message == _WM_MOUSEHOVER:
                self._show_tip()
            elif message == _WM_MOUSELEAVE:
                self._hide_tip()
            elif message in (0x202, 0x215, 0x1f):  # 松开、丢失捕获或系统取消拖动
                self._stop_drag()
                return self.u.DefWindowProcW(hwnd, message, param, value)
            elif message == 0x205 and self.shown:  # WM_RBUTTONUP
                self._menu()
            elif message in (0x7e, 0x1a, 0x2e0):  # 显示器、工作区或 DPI 改变
                self.last = None
                if self.hwnd:
                    self.wake()
            else:
                return self.u.DefWindowProcW(hwnd, message, param, value)
        except Exception as exc:
            self.error = exc
            self.u.PostQuitMessage(1)
        return 0
