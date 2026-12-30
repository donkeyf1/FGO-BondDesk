"""本机 BBC 第一标签页。读取配置、临时同步站位、设置连续出击局数及启停，不修改补给。"""

import json
import hashlib,contextlib,secrets
import socket
import emulators as em
import threading
import time
import task_wake

__all__ = ["bbc_idle", "set_count", "start_batch", "stop", "state", "settings"]

_ENDPOINT = ("127.0.0.1", 25001)
_TIMEOUT = 3.0
_SERIAL = ''
_LOCK = threading.RLock()

class ReadInterrupted(RuntimeError):
    """本机通道短时中断。仅可重试只读请求。"""

class DeviceUnavailable(RuntimeError):
    """状态查询已返回，但 BBC 未就绪或设备暂时离线。"""


class _Busy(RuntimeError):
    pass


class _Different(RuntimeError):
    pass


_RELEASE_REASONS={
    'busy':'BBC 仍在运行或收尾', 'absent':'临时记录已释放或不存在',
    'owner':'临时记录已更换', 'changed':'临时配置已变更',
    'page':'第一标签页已更换', 'reset':'界面复位未通过',
    'nested':'临时站位还未释放',
}


class _ReleaseRejected(RuntimeError):
    def __init__(self,reason):
        self.code=reason if isinstance(reason,str) and reason in _RELEASE_REASONS else 'unknown'
        super().__init__(_RELEASE_REASONS.get(self.code,'联动端未确认还原'))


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
    import diagnostics
    reply=None
    try:
        reply=task_wake.bbc(command,lambda:_exchange(command,count))
        return reply
    finally:
        diagnostics.bbc_status(command,reply)


def _exchange(command, count=None):
    if command in ("get_status", "get_config", "get_settings", "get_ui_status", "get_popups",
                   "start_battle", "stop_battle","bond_assist_status","bond_assist_select","bond_assist_stop",
                 "bond_compat","bond_devices","bond_slots_status","bond_script_status") and count is None:
        args = {}
    elif command in ("bond_ember_start","bond_ember_status","bond_ember_stop","bond_ember_drag","bond_ember_prepare","bond_ap_off","bond_slots_bind","bond_slots_touch","bond_slots_release","bond_script_bind","bond_script_touch","bond_script_release") and type(count) is dict:
        args=count
    elif command=="popup_response" and isinstance(count,str) and count and len(count)<64:
        args={"popup_id":count,"action":"ok"}
    elif command == "set_battle_type" and count is None:
        args = {"battle_type": 0}
    elif command == "set_run_times" and _valid_count(count):
        args = {"times": count}
    elif (command=='connect_adb' and isinstance(count,str) and count.startswith('127.0.0.1:')
          and em.serial(count)==count):
        # BBC 会把这个字段传给其自带的 adb，禁止转发任意主机、参数或混入空白的地址。
        args={'ip':count}
    else:
        raise ValueError("不支持该 BBC 操作或参数。")
    payload = json.dumps({"cmd": command, "args": args}, separators=(",", ":")).encode("utf-8")
    timeout=15 if command in ("connect_adb","bond_ember_drag","bond_ember_prepare","bond_slots_bind","bond_slots_release","bond_script_bind","bond_script_release") else _TIMEOUT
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
        if command in ('bond_slots_release','bond_script_release'):
            raise _ReleaseRejected(reply.get('reason') if isinstance(reply,dict) else None)
        if (command=="get_settings" and isinstance(reply,dict) and reply.get("success") is False
                and reply.get("error")=="'NoneType' object has no attribute 'BATTLE_TYPE'"):
            raise BattleModeUninitialized("BBC 连续出击模式尚未初始化。请确认 BBC 的第一个战斗标签页可用。")
        if command=='bond_ap_off':
            raise RuntimeError('未能关闭 BBC 清空 AP。请结束编辑，旧助战版请保存后从托盘退出并由手帐重新启动，或手动关闭清空 AP。')
        if command=='bond_slots_bind':
            raise RuntimeError('BBC 未接受本段编成，请核对第一标签页的脚本、从者和设备状态。')
        if command=='bond_script_bind':
            reason=reply.get('error') if isinstance(reply,dict) else None
            hint={
                'stale or busy':'第一标签页仍在运行或设置已变化，请核对当前脚本和弹窗。',
                'editing':'请先结束 BBC 的脚本编辑。',
                'invalid strategy':'请检查助战位和脚本的特殊按键设置。',
                'unknown servant':'请检查脚本中的从者名称与 BBC 国服资料是否一致。',
                'readback':'切换后的配置回读不一致，请核对第一标签页的从者和助战条件。',
            }.get(reason) if isinstance(reason,str) else None
            raise RuntimeError('BBC 未接受本段脚本。'+(hint or '请检查脚本版本、从者名称，并确认 BBC 第一标签页没有正在编辑或运行的任务。'))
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


class PopupPending(RuntimeError):
    pass


def _differences(current,expected):
    # Do not include raw script fields, values, local paths, or request tokens.
    delta={k for k in set(current)|set(expected)
           if k not in current or k not in expected or current[k]!=expected[k]}
    labels={'assistIdx':'助战位','usedServant':'技能引用位置','fullFriendshipStop':'满绊停止',
            'ignoreFriendship':'忽略满绊位','master_equip':'御主服',
            'snapshotDevice':'截图设备','operateDevice':'操作设备'}
    labels.update({f'servant_{i}_name':f'第 {i+1} 位从者' for i in range(6)})
    parts=[v for k,v in labels.items() if k in delta]
    if len(delta)>len(parts):parts.append(f'其他配置 {len(delta)-len(parts)} 项')
    return '、'.join(parts) or '无'


def restored(dev,expected):
    # BBC stopped asynchronously. Its stop notification can arrive after release.
    sent=set()
    for attempt in range(3):
        try:
            current=bbc_idle()
            if current!=expected:raise _Different(_differences(current,expected))
            return
        except PopupPending:
            if attempt==2 or dev.cancelled() is True:raise
            status=state()
            if status.get('device_running') is not False:raise
            for p in status.get('popups',[]):
                key=p.get('id')
                if key in sent:continue
                kind=p.get('type')
                title=str(p.get('title',''))
                known=any(t in title for t in ('脚本停止','脚本已停止','脚本结束','从者已满','从者数超出上限'))
                dev.log(f'BBC 还原等待弹窗，类型 {kind}，停机通知 {known}，队列 {status.get("popup_queue_size")}。')
                if not known or kind not in ('showinfo','showwarning') or not isinstance(key,str) or not key:raise
                sent.add(key)
                try:_request('popup_response',key)
                except RuntimeError:pass  # 已自动关闭时只重查状态
            time.sleep(.35)


def bbc_idle(selected=None) -> dict:
    # 停机通知与停止请求并不同步。等待 BBC 自行收起暂态弹窗，并重新核对设备。
    for attempt in range(21):
        try:return _read_idle(selected)
        except PopupPending:
            if attempt==20:raise
            if attempt in (0,8,19):
                import diagnostics
                info=state()
                items=info.get('popups') or []
                kinds=','.join(str(p.get('type',''))[:22] for p in items[:3])
                titles=','.join(str(p.get('title',''))[:30] for p in items[:3])
                diagnostics.message(f'等待 BBC 弹窗处理，队列 {info.get("popup_queue_size")}，类型 {kinds}，标题 {titles}。')
            time.sleep(.4)


def _read_idle(selected=None) -> dict:
    """只读核对 BBC 第一个标签页的设备和战斗配置，返回当前配置字典。"""
    with _LOCK:
        status = _request("get_status")
        if status.get("ready") is not True:
            raise RuntimeError("BBC 尚未就绪。")
        if status.get("device_available") is not True:
            raise RuntimeError("BBC 尚未连接可用的模拟器。")
        if status.get("device_running") is not False:
            raise _Busy("BBC 正在执行任务或无法确认空闲，请等待任务结束。")
        pending = status.get("popup_queue_size")
        if type(pending) is not int or pending != 0:
            raise PopupPending("BBC 存在弹窗或无法确认弹窗状态，请检查 BBC 窗口。")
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
        raise DeviceUnavailable("BBC 设备未就绪。")
    if type(status.get("device_running")) is not bool:
        raise RuntimeError("BBC 运行状态未知。")
    if status.get("popup_queue_size"):
        if not status['device_running']:
            status["popups"] = _request("get_popups").get("popups", [])
        else:
            # 原生通知可能在任务变为空闲之前已自行消失。只读事件队列，不响应弹窗。
            import resume_retry
            try:
                items=_request("get_popups").get('popups')
                status['retryNotice']=resume_retry.notice(items)
                status['retryBlocked']=status['retryNotice']=='blocked'
            except (OSError,RuntimeError,AttributeError,TypeError):
                status['retryBlocked']=True
    return status


def apple_hint(settings):
    # 只传递四种苹果的枚举，不能由手帐的估算框改变 BBC 补给或启用碎石。
    name=settings.get('apple_type') if isinstance(settings,dict) else None
    return name if name in ('gold','silver','blue','copper') else None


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
    return reply

def cap_available():
    try:return slots_ready().get('capColumn') is True
    except RuntimeError as e:
        # Companions older than the roster API cannot set an ignore list.
        if e.__cause__ and '未能完成 bond_slots_status' in str(e.__cause__):return False
        raise

def same_config(current,expected):
    if current==expected:return True
    used=list(expected.get('usedServant') or [])
    used.extend(i for i in range(3) if i not in used)
    return current==dict(expected,usedServant=used)


def reconnect_assist(dev,expected):
    """仅在选人之前的 ADB 准备失败后，重建 BBC 自己的同一条本机连接。"""
    with _LOCK:
        if dev.cancelled() or dev.bbc_active is not False:return False
        failure=_request('bond_assist_status')
        if (failure.get('state')!='failed' or
                failure.get('detail')!='prepare / AdbShellError'):return False
        endpoints=_request('bond_devices')
        snap=endpoints.get('snapshot')
        if (not isinstance(snap,dict) or snap!=endpoints.get('operate')
                or em.mode(snap)!='ADB'):return False
        addr=em.address(snap.get('serial'))
        if not addr.startswith('127.0.0.1:'):return False
        # guard() 同时核实 BBC 空闲、连接实例和游戏前台，绝不按默认端口重连。
        before=dev.guard()
        if not same_config(before,expected) or dev.cancelled():return False
        dev.log('BBC 选助战前的 ADB 会话已失效，向 BBC 请求重连原设备。')
        if dev.cancelled():return False
        _request('connect_adb',addr)
        if dev.cancelled():return False
        after=dev.guard()
        if not same_config(after,before) or _request('bond_devices')!=endpoints:
            raise RuntimeError('BBC 重连后设备或脚本已变化，未选择助战。')
        return True


def config_id(cfg):
    return hashlib.sha256(json.dumps(cfg,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def disable_clear_ap(cfg):
    if cfg.get('clearAP')!=1:return cfg
    _request('bond_ap_off',dict(expected=config_id(cfg)))
    actual=bbc_idle()
    if actual!=dict(cfg,clearAP=0):
        raise RuntimeError('关闭清空 AP 后 BBC 配置核对失败，未启动战斗。')
    return actual


def _finish_override(dev,kind,token,expected,temporary,bound):
    """A release is idempotent only for its own token. Never replay a bind or start."""
    script=kind=='script'
    label='脚本' if script else '站位'
    failure=('未确认 BBC 原脚本已还原。请核对第一标签页，确认 BBC 空闲后再继续。' if script else
             '未能确认 BBC 已还原，请检查第一标签页的从者和脚本后再继续。')
    command='bond_'+kind+'_release'
    status='bond_'+kind+'_status'
    if not bound:
        # The bind may have succeeded even if its reply was lost. Do not take another lease.
        try:
            try:_request(command,dict(token=token))
            except RuntimeError:(scripts_ready if script else slots_ready)()
            restored(dev,expected)
        except RuntimeError as exc:
            raise RuntimeError(failure) from exc
        return
    deadline=time.monotonic()+135
    send=True
    acknowledged=False
    attempts=0
    previous=None
    last_error=None
    last_note=''
    for check in range(60):
        if check:
            if dev.cancelled() is True or time.monotonic()>=deadline:break
            time.sleep(min(.35*2**min(check-1,4),3))
            if dev.cancelled() is True:break
        if send:
            send=False
            attempts+=1
            try:
                _request(command,dict(token=token))
                acknowledged=True
            except RuntimeError as exc:
                last_error=exc
                reason=str(exc) if isinstance(exc,_ReleaseRejected) else ('通信中断' if isinstance(exc,ReadInterrupted) else '联动端未确认')
                dev.log(f'BBC {label}还原第 {attempts} 次未确认，{reason}。正在回读第一标签页。')
                if isinstance(exc,_ReleaseRejected) and exc.code in ('owner','page'):
                    raise RuntimeError(failure+reason+'。') from exc
        try:
            if acknowledged:
                restored(dev,expected)
            else:
                info=_request(status)
                if info.get('version')!=1 or type(info.get('idle')) is not bool:
                    raise RuntimeError('临时状态不明')
                if info['idle']:
                    # An empty lease alone is insufficient. Check the actual device and all fields.
                    restored(dev,expected)
                else:
                    live=bbc_idle()
                    if not (same_config(live,temporary) or same_config(live,expected)):
                        raise _Different(_differences(live,expected))
                    # Same token only, with a fresh idle device check before each retry.
                    send=attempts<7
                    note='临时配置仍在，差异为'+_differences(live,expected)
                    if send:note+='，准备重试'
                    else:note+='，等待助战版自行还原'
                    if note!=last_note:dev.log(f'BBC {label}还原等待中，{note}。')
                    last_note=note
                    continue
            if last_error is not None or check:
                dev.log(f'BBC {label}已恢复，设备空闲，临时状态已释放，原配置回读一致。继续当前进度。')
            return
        except RuntimeError as exc:
            last_error=exc
            if isinstance(exc,_Different):
                note='配置差异为'+str(exc)
                if previous==note:
                    dev.log(f'BBC {label}两次回读仍有差异，保留现场。{note}。')
                    break
                previous=note
            else:
                previous=None
                note=('仍在运行，仅观察，未重复启动' if isinstance(exc,_Busy) else
                      '还有未处理弹窗' if isinstance(exc,PopupPending) else
                      '通信中断' if isinstance(exc,ReadInterrupted) else '暂时无法核实设备和配置')
            if note!=last_note:dev.log(f'BBC {label}还原等待中，{note}。')
            last_note=note
            if isinstance(exc,PopupPending):break
    raise RuntimeError(failure+(' '+last_note+'。' if last_note else '')) from last_error


def scripts_ready():
    message='分段切换脚本需要新版 BBC 助战版。请保存脚本，从托盘退出旧 BBC，再由手帐启动。'
    try:reply=_request('bond_script_status')
    except RuntimeError as exc:raise RuntimeError(message) from exc
    if reply.get('version')!=1 or reply.get('capable') is not True:raise RuntimeError(message)
    if reply.get('idle') is not True:
        raise RuntimeError('BBC 仍在使用临时脚本或站位，请等待还原后再试。')


def _touch_override(stop,token,dev,command):
    # Loading, recovery or team editing can outlive the idle timeout. Only
    # renew this scope's token. Native operations account for their own time.
    while not stop.wait(35):
        if getattr(dev,'bbc_active',False) is True:continue
        try:_request(command,dict(token=token))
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
        threading.Thread(target=_touch_override,args=(stop_lease,token,dev,'bond_script_touch'),daemon=True).start()
        dev.log('已核对本段 BBC 战斗脚本、站位与助战设置。')
        if dev.cancelled():raise RuntimeError('已请求暂停。')
        yield cfg
    finally:
        stop_lease.set()
        dev.expected=previous
        if getattr(dev,'bbc_active',False) is True:
            dev.log('尚未确认 BBC 空闲，保留临时设置，由助战版在空闲后还原。')
        else:
            _finish_override(dev,'script',token,base_cfg,cfg,bound)
            if bound:dev.log('BBC 已恢复切换前的脚本。')


@contextlib.contextmanager
def temporary_team(dev,config,changes,*,cap_column=None):
    if not changes and cap_column is None:
        yield config
        return
    capabilities=slots_ready()
    extra={}
    if cap_column is not None:
        columns=cap_column if type(cap_column) is list else [cap_column]
        if (not 1<=len(columns)<=5 or any(type(c) is not int or not 1<=c<=5 for c in columns)
                or len(set(columns))!=len(columns) or not capabilities.get('capColumn')):
            raise RuntimeError('BBC 不支持本次满绊站位设置。')
        extra=dict(fullFriendshipStop=1,ignoreFriendship=''.join(str(i) for i in range(1,6) if i not in columns))
    if dev.cancelled():raise RuntimeError('已请求暂停。')
    if bbc_idle()!=config:raise RuntimeError('BBC 脚本已变化，取消临时编成。')
    token=secrets.token_hex(16)
    current=dict(config,**changes,**extra)
    previous=dev.expected
    bound=False
    stop_lease=threading.Event()
    try:
        args=dict(token=token,expected=config_id(config),values=changes)
        if cap_column is not None:args['cap_column']=cap_column
        _request('bond_slots_bind',args)
        bound=True
        if bbc_idle()!=current:raise RuntimeError('BBC 临时编成回读不一致，未启动。')
        dev.expected=current
        if capabilities.get('leasePulse') is True:
            threading.Thread(target=_touch_override,args=(stop_lease,token,dev,'bond_slots_touch'),daemon=True).start()
        if changes:dev.log('已核对 BBC 临时编成，第 '+'、'.join(str(int(k[8])+1) for k in changes)+' 位按本段使用。')
        if extra:
            labels='、'.join(map(str,columns))
            ignored='、'.join(extra['ignoreFriendship']) or '无'
            dev.log(f"BBC 满绊停止已开启，去掉助战后监测第 {labels} 位，忽略位置为 {ignored}。")
        if dev.cancelled():raise RuntimeError('已请求暂停。')
        yield current
    finally:
        stop_lease.set()
        dev.expected=previous
        if getattr(dev,'bbc_active',False) is True:
            dev.log('尚未确认 BBC 空闲，保留临时设置，由助战版在空闲后还原。')
        else:
            _finish_override(dev,'slots',token,config,current,bound)
            if bound:dev.log('BBC 已还原本段临时站位。')
