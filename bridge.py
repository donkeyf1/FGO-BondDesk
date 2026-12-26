"""本机 BBC 第一标签页。读取配置、临时同步站位、设置连续出击局数及启停，不修改补给。"""

import json
import hashlib,contextlib,secrets
import socket
import emulators as em
import threading
import time

__all__ = ["bbc_idle", "set_count", "start_batch", "stop", "state", "settings"]

_ENDPOINT = ("127.0.0.1", 25001)
_TIMEOUT = 3.0
_SERIAL = ''
_LOCK = threading.RLock()

class ReadInterrupted(RuntimeError):
    """本机通道短时中断。仅可重试只读请求。"""


class BattleModeUninitialized(RuntimeError):
    """The control service has not yet loaded its battle mode constants."""

def select_device(serial):
    global _SERIAL
    _SERIAL=em.serial(serial)
    if not _SERIAL:raise ValueError('请输入本机 ADB 地址或 emulator- 编号。')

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
            raise ReadInterrupted("BBC 连接提前断开，未能收到完整回复。")
        data.extend(chunk)
    return bytes(data)


def _request(command, count=None):
    if command in ("get_status", "get_config", "get_settings", "get_ui_status", "get_popups",
                   "start_battle", "stop_battle","bond_assist_status","bond_assist_select","bond_assist_stop",
                 "bond_compat","bond_devices","bond_slots_status","bond_script_status") and count is None:
        args = {}
    elif command in ("bond_ap_off","bond_slots_bind","bond_slots_release","bond_script_bind","bond_script_touch","bond_script_release") and type(count) is dict:
        args=count
    elif command == "set_battle_type" and count is None:
        args = {"battle_type": 0}
    elif command == "set_run_times" and _valid_count(count):
        args = {"times": count}
    else:
        raise ValueError("不支持该 BBC 操作或参数。")
    payload = json.dumps({"cmd": command, "args": args}, separators=(",", ":")).encode("utf-8")
    timeout=15 if command in ("bond_slots_bind","bond_slots_release","bond_script_bind","bond_script_release") else _TIMEOUT
    deadline = time.monotonic() + timeout
    try:
        with socket.create_connection(_ENDPOINT, timeout=timeout) as sock:
            sock.sendall(len(payload).to_bytes(4, "big") + payload)
            length = int.from_bytes(_read(sock, 4, deadline), "big")
            if not 1 <= length <= 65535:
                raise RuntimeError("BBC 回复长度异常，请核对本机 25001 端口。")
            reply = json.loads(_read(sock, length, deadline).decode("utf-8"))
    except (TimeoutError, socket.timeout) as exc:
        raise ReadInterrupted("BBC 通信超时，请检查本机 BBC 窗口和弹窗。") from exc
    except OSError as exc:
        raise ReadInterrupted("无法连接本机 BBC，请确认程序已打开并监听 127.0.0.1:25001。") from exc
    except (ValueError, RecursionError) as exc:
        raise RuntimeError("无法解析 BBC 回复，请核对 BBC 版本和端口。") from exc
    if not isinstance(reply, dict) or reply.get("success") is not True:
        if (command=="get_settings" and isinstance(reply,dict) and reply.get("success") is False
                and reply.get("error")=="'NoneType' object has no attribute 'BATTLE_TYPE'"):
            raise BattleModeUninitialized("BBC 连续出击模式尚未初始化。请确认 BBC 的第一个战斗标签页可用。")
        if command=='bond_ap_off':
            raise RuntimeError('未能关闭 BBC 清空 AP。请结束编辑，旧助战版请保存后从托盘退出并由手帐重新启动，或手动关闭清空 AP。')
        if command=='bond_slots_bind':
            raise RuntimeError('BBC 未接受本段编成，请核对第一标签页的脚本、从者和设备状态。')
        if command=='bond_script_bind':
            raise RuntimeError('BBC 未接受本段脚本。请检查脚本版本、从者名称，并确认 BBC 第一标签页没有正在编辑或运行的任务。')
        raise RuntimeError(f"BBC 未能完成 {command}，请检查 BBC 窗口。")
    return reply


def legacy_endpoints(cfg):
    live={}
    for key in ('snapshot','operate'):
        ep=cfg.get(key+'Device') if isinstance(cfg,dict) else None
        if not (isinstance(ep,list) and len(ep)==2 and ep[0]=='normal' and em.address(ep[1])):
            raise RuntimeError('旧版 BBC 无法核对该设备模式，请在手帐设置中启动新版助战版。')
        live[key]=dict(kind='Android',serial=ep[1])
    return live


def bbc_idle(selected=None) -> dict:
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
        import deskcfg as dc
        chosen=em.serial(selected or _SERIAL)
        if not chosen:raise RuntimeError('尚未选择手帐的本机设备。')
        try:live=_request('bond_devices')
        except RuntimeError as exc:
            # Legacy TCP versions can still identify ordinary local ADB endpoints.
            # Never downgrade on a timeout, bad frame or malformed live response.
            if '未能完成 bond_devices' not in str(exc):raise
            live=legacy_endpoints(cfg)
            reported=em.address((status.get('device_info') or {}).get('serialno'))
            if reported and reported!=chosen:dc.devices().verify(live,reported)
        if not isinstance(live,dict):
            raise RuntimeError('BBC 设备状态无效，请重新连接。')
        for key in ('snapshot','operate'):
            ep=live.get(key)
            if em.mode(ep)!='ADB' or em.address(ep.get('serial'))!=chosen:
                dc.devices().verify(live,chosen)
                break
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
    if not status['device_running'] and status.get("popup_queue_size"):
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


def start_batch(n,expected=None,on_send=None):
    """保留 BBC 的满绊、满仓等停止设置。仅启动常规战斗。"""
    if not _valid_count(n):raise ValueError("次数须在 1 到 500 之间。")
    cfg=bbc_idle()
    if not all(cfg.get(f'servant_{i}_name') for i in range(3)):
        raise RuntimeError('BBC 前排尚未补齐，未发送出击指令。')
    if expected is not None and cfg!=expected:
        raise RuntimeError("BBC 脚本已经变化，未启动。")
    settings=_request("get_settings")
    if settings.get("battle_type_index") != 0 or str(settings.get("run_times")) != str(n):
        raise RuntimeError("BBC 计划次数回读失败。")
    if on_send:on_send()
    _request("start_battle")


def stop():
    _request("stop_battle")

def assist_ready():
    try:
        status=_request('bond_assist_status')
    except RuntimeError as e:
        raise RuntimeError('请先在手帐设置中启动 BBC 助战版。当前 BBC 没有仅选助战接口，不会提前出击。') from e
    if status.get('version')!=1 or status.get('state') not in ('idle','done','failed'):
        raise RuntimeError('BBC 助战服务未就绪，已暂停。')

def slots_ready():
    message='临时同步站位需要新版 BBC 助战版。请保存脚本，从托盘退出旧 BBC，再由手帐启动。'
    try:reply=_request('bond_slots_status')
    except RuntimeError as e:raise RuntimeError(message) from e
    if reply.get('version')!=1 or reply.get('capable') is not True:raise RuntimeError(message)
    if reply.get('idle') is not True:raise RuntimeError('BBC 仍在使用上一次临时编成，请等待还原后再试。')


def same_config(current,expected):
    if current==expected:return True
    used=list(expected.get('usedServant') or [])
    used.extend(i for i in range(3) if i not in used)
    return current==dict(expected,usedServant=used)


def config_id(cfg):
    return hashlib.sha256(json.dumps(cfg,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def disable_clear_ap(cfg):
    if cfg.get('clearAP')!=1:return cfg
    _request('bond_ap_off',dict(expected=config_id(cfg)))
    actual=bbc_idle()
    if actual!=dict(cfg,clearAP=0):
        raise RuntimeError('关闭清空 AP 后 BBC 配置核对失败，未启动战斗。')
    return actual


def scripts_ready():
    message='分段切换脚本需要新版 BBC 助战版。请保存脚本，从托盘退出旧 BBC，再由手帐启动。'
    try:reply=_request('bond_script_status')
    except RuntimeError as exc:raise RuntimeError(message) from exc
    if reply.get('version')!=1 or reply.get('capable') is not True:raise RuntimeError(message)
    if reply.get('idle') is not True:
        raise RuntimeError('BBC 仍在使用临时脚本或站位，请等待还原后再试。')


def _touch_script(stop,token,dev):
    # Team editing can take several minutes. If the planner exits, the companion
    # restores its original script after the device has stayed idle long enough.
    while not stop.wait(35):
        if getattr(dev,'bbc_active',False) is True:continue
        try:_request('bond_script_touch',dict(token=token))
        except RuntimeError:pass


@contextlib.contextmanager
def temporary_script(dev,base_cfg,cfg):
    """Temporarily use one strategy, including support selection and any nested team leases."""
    import scriptbank
    if cfg==base_cfg:
        yield base_cfg
        return
    def runtime(data):
        return {k:v for k,v in data.items() if not scriptbank.action(k)}
    if runtime(cfg)!=runtime(base_cfg):
        raise RuntimeError('分段脚本不能更改 BBC 的设备、补给或安全设置。')
    values={k:v for k,v in cfg.items() if scriptbank.action(k)}
    scripts_ready()
    if dev.cancelled():raise RuntimeError('已请求暂停。')
    if bbc_idle()!=base_cfg:raise RuntimeError('BBC 原脚本已变化，取消分段切换。')
    token=secrets.token_hex(16)
    previous=dev.expected
    bound=False
    stop_lease=threading.Event()
    try:
        _request('bond_script_bind',dict(token=token,expected=config_id(base_cfg),values=values))
        bound=True
        if bbc_idle()!=cfg:raise RuntimeError('BBC 临时脚本回读不一致，未启动。')
        dev.expected=cfg
        threading.Thread(target=_touch_script,args=(stop_lease,token,dev),daemon=True).start()
        dev.log('已核对本段 BBC 战斗脚本、站位与助战设置。')
        if dev.cancelled():raise RuntimeError('已请求暂停。')
        yield cfg
    finally:
        stop_lease.set()
        dev.expected=previous
        if getattr(dev,'bbc_active',False) is True:
            dev.log('尚未确认 BBC 空闲，保留临时设置，由助战版在空闲后还原。')
        else:
            try:
                try:_request('bond_script_release',dict(token=token))
                except RuntimeError:
                    if bound:raise
                    scripts_ready()
                if bbc_idle()!=base_cfg:raise RuntimeError('配置变化')
            except RuntimeError as exc:
                raise RuntimeError('未确认 BBC 原脚本已还原。请核对第一标签页，确认 BBC 空闲后再继续。') from exc
            if bound:dev.log('BBC 已恢复切换前的脚本。')


@contextlib.contextmanager
def temporary_team(dev,config,changes):
    if not changes:
        yield config
        return
    slots_ready()
    if dev.cancelled():raise RuntimeError('已请求暂停。')
    if bbc_idle()!=config:raise RuntimeError('BBC 脚本已变化，取消临时编成。')
    token=secrets.token_hex(16)
    current=dict(config,**changes)
    previous=dev.expected
    bound=False
    try:
        _request('bond_slots_bind',dict(token=token,expected=config_id(config),values=changes))
        bound=True
        if bbc_idle()!=current:raise RuntimeError('BBC 临时编成回读不一致，未启动。')
        dev.expected=current
        dev.log('已核对 BBC 临时编成，第 '+'、'.join(str(int(k[8])+1) for k in changes)+' 位按本段使用。')
        if dev.cancelled():raise RuntimeError('已请求暂停。')
        yield current
    finally:
        dev.expected=previous
        if getattr(dev,'bbc_active',False) is True:
            dev.log('尚未确认 BBC 空闲，保留临时设置，由助战版在空闲后还原。')
        else:
            try:
                # 未收到绑定确认时仍尝试释放，兼容回复丢失。若 BBC 已拒绝并保持原样，保留最初的报错。
                try:
                    _request('bond_slots_release',dict(token=token))
                except RuntimeError:
                    if bound:raise
                    slots_ready()
                if bbc_idle()!=config:raise RuntimeError('配置变化')
            except RuntimeError as e:
                raise RuntimeError('未能确认 BBC 已还原，请检查第一标签页的从者和脚本后再继续。') from e
            if bound:dev.log('BBC 已还原本段临时站位。')
