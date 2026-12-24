"""本机 BBC 第一标签页。只读配置、设置连续出击局数及启停，不修改补给。"""

import json
import socket
import threading
import time

__all__ = ["bbc_idle", "set_count", "start_batch", "stop", "state", "settings"]

_ENDPOINT = ("127.0.0.1", 25001)
_TIMEOUT = 3.0
_DEVICES = ("127.0.0.1:7555", "127.0.0.1:16384")
_LOCK = threading.RLock()

class BattleModeUninitialized(RuntimeError):
    """The control service has not yet loaded its battle mode constants."""

def select_device(serial):
    global _DEVICES
    defaults=("127.0.0.1:7555","127.0.0.1:16384")
    _DEVICES=defaults if serial in defaults else (serial,)


def _valid_count(n):
    return type(n) is int and 1 <= n <= 500


def _read(sock, length, deadline):
    data = bytearray()
    while len(data) < length:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        sock.settimeout(remaining)
        chunk = sock.recv(length - len(data))
        if not chunk:
            raise RuntimeError("BBC 连接提前断开，未能收到完整回复。")
        data.extend(chunk)
    return bytes(data)


def _request(command, count=None):
    if command in ("get_status", "get_config", "get_settings", "get_ui_status", "get_popups",
                   "start_battle", "stop_battle","bond_assist_status","bond_assist_select","bond_assist_stop",
                 "bond_continue_start","bond_continue_finish","bond_compat") and count is None:
        args = {}
    elif command == "set_battle_type" and count is None:
        args = {"battle_type": 0}
    elif command == "set_run_times" and _valid_count(count):
        args = {"times": count}
    else:
        raise ValueError("不支持该 BBC 操作或参数。")
    payload = json.dumps({"cmd": command, "args": args}, separators=(",", ":")).encode("utf-8")
    deadline = time.monotonic() + _TIMEOUT
    try:
        with socket.create_connection(_ENDPOINT, timeout=_TIMEOUT) as sock:
            sock.sendall(len(payload).to_bytes(4, "big") + payload)
            length = int.from_bytes(_read(sock, 4, deadline), "big")
            if not 1 <= length <= 65535:
                raise RuntimeError("BBC 回复长度异常，请核对本机 25001 端口。")
            reply = json.loads(_read(sock, length, deadline).decode("utf-8"))
    except (TimeoutError, socket.timeout) as exc:
        raise RuntimeError("BBC 通信超时，请检查本机 BBC 窗口和弹窗。") from exc
    except OSError as exc:
        raise RuntimeError("无法连接本机 BBC，请确认程序已打开并监听 127.0.0.1:25001。") from exc
    except (ValueError, RecursionError) as exc:
        raise RuntimeError("无法解析 BBC 回复，请核对 BBC 版本和端口。") from exc
    if not isinstance(reply, dict) or reply.get("success") is not True:
        if (command=="get_settings" and isinstance(reply,dict) and reply.get("success") is False
                and reply.get("error")=="'NoneType' object has no attribute 'BATTLE_TYPE'"):
            raise BattleModeUninitialized("BBC 连续出击模式尚未初始化。请确认 BBC 的第一个战斗标签页可用。")
        raise RuntimeError(f"BBC 未能完成 {command}，请检查 BBC 窗口。")
    return reply


def bbc_idle() -> dict:
    """只读核对 BBC 第一个标签页的设备和战斗配置，返回当前配置字典。"""
    with _LOCK:
        status = _request("get_status")
        if status.get("ready") is not True:
            raise RuntimeError("BBC 尚未就绪。")
        if status.get("device_available") is not True:
            raise RuntimeError("BBC 尚未连接可用的模拟器。")
        if status.get("device_running") is not False:
            raise RuntimeError("BBC 正在执行任务或无法确认空闲，请等待任务结束。")
        pending = status.get("popup_queue_size")
        if type(pending) is not int or pending != 0:
            raise RuntimeError("BBC 存在弹窗或无法确认弹窗状态，请检查 BBC 窗口。")
        cfg = _request("get_config").get("config")
        if not isinstance(cfg, dict):
            raise RuntimeError("未能读取 BBC 第一个标签页的配置。")
        if cfg.get("server") != "CH":
            raise RuntimeError("BBC 当前配置需使用国服。")
        if type(cfg.get("assistIdx")) is not int or cfg["assistIdx"] not in range(6):
            raise RuntimeError("无法确定 BBC 的助战位置。")
        names = [cfg.get(f"servant_{i}_name") for i in range(3)]
        if not all(isinstance(name,str) and name for name in names):
            raise RuntimeError("请先在 BBC 为当前关卡配置前三名从者。")
        for key, label in (("snapshotDevice", "截图"), ("operateDevice", "操作")):
            device = cfg.get(key)
            if not (isinstance(device, list) and len(device) == 2
                    and device[0] == "normal" and device[1] in _DEVICES):
                raise RuntimeError(f"BBC 的{label}设备与当前 MuMu 不符，请核对本机 ADB 端口。")
        return cfg


def set_count(n: int) -> str:
    """由用户主动填写连续出击模式和次数。写入后回读核验，不启动战斗。"""
    if not _valid_count(n):
        raise ValueError("刷本次数必须为 1 至 500 的整数。")
    with _LOCK:
        bbc_idle()
        try:
            # 先选择连续出击，BBC 据此初始化战斗类型常量。
            _request("set_battle_type")
            _request("set_run_times", n)
            settings = _request("get_settings")
            mode = settings.get("battle_type_index")
            times = settings.get("run_times")
            if (type(mode) is not int or mode != 0 or type(times) not in (str, int)
                    or str(times) != str(n)):
                raise RuntimeError("BBC 回读的模式或次数与计划不一致。")
        except RuntimeError as exc:
            raise RuntimeError(f"{exc} 设置可能已部分写入，请在 BBC 内核实。未发送出击指令。") from exc
    return f"已核对 BBC 连续出击 {n} 次，尚未启动战斗。"


def state():
    status = _request("get_status")
    if status.get("ready") is not True or status.get("device_available") is not True:
        raise RuntimeError("BBC 设备未就绪。")
    if type(status.get("device_running")) is not bool:
        raise RuntimeError("BBC 运行状态未知。")
    if status.get("popup_queue_size"):
        status["popups"] = _request("get_popups").get("popups", [])
    return status


def settings():
    return _request("get_settings")

def initial_settings(expected,cancelled,log):
    """Called exclusively on a confirmed automatic job, before team edits and item use."""
    with _LOCK:
        if cancelled():raise RuntimeError('已暂停。')
        try:return settings()
        except BattleModeUninitialized:pass
        if bbc_idle()!=expected:
            raise RuntimeError('BBC 脚本已变化，取消初始化。')
        if cancelled():raise RuntimeError('已暂停。')
        log('BBC 首次读取设置失败，正在初始化连续出击模式并复核补给。')
        result=_request('set_battle_type')
        if cancelled():raise RuntimeError('已暂停。')
        current=settings()
        for val in (result.get('battle_type_index'),current.get('battle_type_index')):
            if type(val) is not int or val!=0:
                raise RuntimeError('BBC 连续出击模式未能回读核实，已停止。')
        if bbc_idle()!=expected:raise RuntimeError('BBC 脚本已变化，已停止。')
        return current


def check_bond_mode(cfg,enabled):
    if not enabled or cfg.get('fullFriendshipStop')==0:return False
    if cfg.get('fullFriendshipStop')!=1:
        raise RuntimeError('BBC 的满绊设置无法识别，请核对版本或关闭「目标满绊后提前结束本段」。')
    try:available=_request('bond_assist_status').get('continueBond') is True
    except RuntimeError:available=False
    if not available:
        raise RuntimeError('当前 BBC 开启了满绊停止。请保存并退出 BBC（含托盘），在新版手帐设置中启动 BBC 助战版，或在 BBC 中关闭满绊停止。')
    return True

def start_batch(n,expected=None,on_send=None,*,keep_full=False):
    if not _valid_count(n):raise ValueError("次数须在 1 到 500 之间。")
    cfg=bbc_idle()
    if expected is not None and cfg!=expected:
        raise RuntimeError("BBC 脚本已经变化，未启动。")
    settings=_request("get_settings")
    if settings.get("battle_type_index") != 0 or str(settings.get("run_times")) != str(n):
        raise RuntimeError("BBC 计划次数回读失败。")
    if on_send:on_send()
    _request("bond_continue_start" if keep_full else "start_battle")


def stop():
    _request("stop_battle")

def assist_ready():
    try:
        status=_request('bond_assist_status')
    except RuntimeError as e:
        raise RuntimeError('请先在手帐设置中启动 BBC 助战版。当前 BBC 没有仅选助战接口，不会提前出击。') from e
    if status.get('version')!=1 or status.get('state') not in ('idle','done','failed'):
        raise RuntimeError('BBC 助战服务未就绪，已暂停。')
