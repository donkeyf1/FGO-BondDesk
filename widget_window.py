"""独立的 Win32 小窗。所有窗口及绘图操作只在小窗线程进行，不占用周回线程。"""
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import struct
import threading


def _load_position(path):
    try:
        point = json.loads(path.read_text(encoding='utf-8'))
        x, y = point['x'], point['y']
        if all(type(n) is int and -(2**30) < n < 2**30 for n in (x, y)):
            return x, y
    except (OSError, TypeError, ValueError, KeyError):
        pass
    return None


def _save_position(path, xy):
    # 只保存屏幕坐标，目录只读时仍能正常显示和拖动。
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(f'.{os.getpid()}.tmp')
        temp.write_text(json.dumps(dict(x=xy[0], y=xy[1])), encoding='utf-8')
        temp.replace(path)
    except OSError:
        pass


def _clamp(point, size, work):
    """使用显示器工作区（可有负坐标），屏幕拔出后小窗仍能找回。"""
    left, top, right, bottom = work
    max_x, max_y = right - size[0], bottom - size[1]
    x, y = point if point is not None else (max_x - 24, max_y - 24)
    return max(left, min(x, max_x)), max(top, min(y, max_y))


def _render(state, scale):
    from widget_render import render
    return render(state, scale=scale)


class WidgetWindow:
    """configure 只提交显示意图，允许在设置和服务器线程中调用。"""
    def __init__(self, snapshot, on_close, on_error, position_file):
        self.snapshot = snapshot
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
_TICK, _DRAG = 1, 2
_WM_TIMER, _WM_CLOSE = 0x113, 0x10
_WS_EX_LAYERED, _WS_EX_NOACTIVATE, _WS_EX_TOOLWINDOW = 0x80000, 0x8000000, 0x80
_SWP_NOACTIVATE, _SWP_NOSIZE, _SWP_NOMOVE, _SWP_NOZORDER = 16, 1, 2, 4
_HWND_TOPMOST, _HWND_NOTOPMOST = -1, -2


class _WindowClass(c.Structure):
    _fields_ = [('style', w.UINT), ('wndproc', c.c_void_p), ('classExtra', c.c_int),
                ('windowExtra', c.c_int), ('instance', w.HINSTANCE), ('icon', w.HICON),
                ('cursor', w.HANDLE), ('brush', w.HBRUSH), ('menu', w.LPCWSTR), ('name', w.LPCWSTR)]


class _Monitor(c.Structure):
    _fields_ = [('size', w.DWORD), ('rect', w.RECT), ('work', w.RECT), ('flags', w.DWORD)]


class _Tool(c.Structure):
    _fields_ = [('size', w.UINT), ('flags', w.UINT), ('hwnd', w.HWND), ('uid', w.WPARAM),
                ('rect', w.RECT), ('instance', w.HINSTANCE), ('text', w.LPCWSTR),
                ('param', w.LPARAM), ('reserved', c.c_void_p)]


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
        self.drag = self.pinned = self.last = self.error = None
        self.size = (1, 1)
        self.xy = _load_position(owner.position_file)
        self.tooltip_text = ''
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
        _bind(u, 'SendMessageW', w.LPARAM, h, w.UINT, w.WPARAM, w.LPARAM)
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
            self._init_tip(instance)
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

    def _init_tip(self, instance):
        control = c.WinDLL('comctl32')
        opts = (w.DWORD * 2)(8, 4)  # ICC_BAR_CLASSES，包括系统工具提示
        if not control.InitCommonControlsEx(c.byref(opts)):
            return
        self.tip = self.u.CreateWindowExW(_WS_EX_NOACTIVATE, 'tooltips_class32', None,
            0x80000003, 0, 0, 0, 0, self.hwnd, None, instance, None)
        if self.tip:
            self.tool = _Tool(size=c.sizeof(_Tool), flags=0x11, hwnd=self.hwnd, uid=self.hwnd, text='')
            self.u.SendMessageW(self.tip, 0x400 + 24, 0, 360)  # TTM_SETMAXTIPWIDTH
            self.u.SendMessageW(self.tip, 0x400 + 50, 0, c.addressof(self.tool))  # TTM_ADDTOOLW

    def _tooltip(self, state):
        detail = state.get('detail') or state.get('reason') or ''
        text = (str(detail)[:600] + '\n' if detail else '') + '拖动可移动，右键可关闭小窗'
        if self.tip and text != self.tooltip_text:
            self.tooltip_text = text
            self.tool.text = text
            self.u.SendMessageW(self.tip, 0x400 + 57, 0, c.addressof(self.tool))  # TTM_UPDATETIPTEXTW

    def _place(self, point):
        u = self.u
        monitor = u.MonitorFromPoint(w.POINT(*(point or (0, 0))), 2)  # MONITOR_DEFAULTTONEAREST
        info = _Monitor(size=c.sizeof(_Monitor))
        _check(u.GetMonitorInfoW(monitor, c.byref(info)))
        rect = info.work
        return _clamp(self.xy, self.size, (rect.left, rect.top, rect.right, rect.bottom))

    def _paint(self, image):
        # UpdateLayeredWindow 使用自上而下的 BGRA 预乘像素，以保留透明发丝和圆角。
        width, height = self.size = image.size
        pixels = image.convert('RGBa').tobytes('raw', 'BGRa')
        self.xy = self._place(self.xy)
        header = struct.pack('<IiiHH6I', 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        bits, blend = c.c_void_p(), (c.c_ubyte * 4)(0, 0, 255, 1)
        dc = _check(self.g.CreateCompatibleDC(None))
        bitmap = old = None
        try:
            bitmap = _check(self.g.CreateDIBSection(dc, header, 0, c.byref(bits), None, 0))
            c.memmove(bits, pixels, len(pixels))
            old = _check(self.g.SelectObject(dc, bitmap))
            _check(self.u.UpdateLayeredWindow(self.hwnd, None, c.byref(w.POINT(*self.xy)),
                   c.byref(w.SIZE(*self.size)), dc, c.byref(w.POINT()), 0, c.byref(blend), 2))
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
        scale = (self.u.GetDpiForWindow(self.hwnd) or 96) / 96 if hasattr(self.u, 'GetDpiForWindow') else 1.
        state = dict(self.owner.snapshot())
        if self.last != (scale, state):
            self._paint(_render(state, scale))
            self._tooltip(state)
            self.last = scale, state
        if self.pinned != pinned:
            z = _HWND_TOPMOST if pinned else _HWND_NOTOPMOST
            _check(self.u.SetWindowPos(self.hwnd, z, 0, 0, 0, 0, _SWP_NOACTIVATE | _SWP_NOSIZE | _SWP_NOMOVE))
            self.pinned = pinned
        if not self.shown:
            self.u.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
            _check(self.u.SetTimer(self.hwnd, _TICK, 250, None))
            self.shown = True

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
        center = tuple(n + length // 2 for n, length in zip(self.xy, self.size))
        self.xy = self._place(center)
        self.last = None
        _save_position(self.owner.position_file, self.xy)
        self.wake()

    def _menu(self):
        pt = w.POINT()
        if self.menu_active or not self.u.GetCursorPos(c.byref(pt)):
            return
        menu = _check(self.u.CreatePopupMenu())
        try:
            self.menu_active = True
            self.u.AppendMenuW(menu, 0, 1, '关闭小窗')
            self.u.AppendMenuW(menu, 0, 2, '取消')
            command = self.u.TrackPopupMenu(menu, 0x182, pt.x, pt.y, 0, self.hwnd, None)
        finally:
            self.menu_active = False
            self.u.DestroyMenu(menu)
        if command == 1:
            self.u.PostMessageW(self.hwnd, _WM_CLOSE, 0, 0)

    def _dispatch(self, hwnd, message, param, value):
        # ctypes 回调不能向外抛异常。退出消息循环后，再由窗口线程报告。
        try:
            if message == 0x21:  # WM_MOUSEACTIVATE
                return 3  # MA_NOACTIVATE
            if message == _REFRESH or (message == _WM_TIMER and param == _TICK):
                self._refresh()
            elif message == _WM_CLOSE:
                with self.owner._lock:
                    manual = self.owner._visible and not self.owner._stopped
                    self.owner._visible = False
                self._refresh()
                if manual:
                    self.owner.on_close()
            elif message == 0x201 and self.shown:  # WM_LBUTTONDOWN
                self.drag = (c.c_short(value).value, c.c_short(value >> 16).value)
                self.u.SetCapture(hwnd)
                self.u.SetTimer(hwnd, _DRAG, 16, None)
            elif self.drag is not None and (message == 0x200 or (message == _WM_TIMER and param == _DRAG)):
                self._move()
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
