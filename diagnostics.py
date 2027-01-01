"""本机报错记录。只记录固定字段和脱敏提示，不保存原始请求、脚本或账号内容。"""
import base64
import datetime as dt
import functools
import hashlib
import io
import json
from pathlib import Path
import re
import secrets
import threading
import time
import traceback
import zipfile

import deskcfg as dc
import widget_events

_LOCK = threading.RLock()
_THREAD = threading.local()
_MAX = 768 * 1024     # 每天最多两段，导出保留最近的 3 MiB
_EXPORT = 3 * 1024 * 1024
_PHOTO_MAX = 4 * 1024 * 1024
_PICTURE_BYTES = 128 * 1024 * 1024
_PICTURE_COUNT = 256
_LOG = re.compile(r'events-(\d{8})(?:-previous)?\.jsonl')
_CROP = re.compile(r'view-(\d{8})-\d{6}-[0-9a-f]{8}\.png')
_RECOVERY = re.compile(r'recovery-(\d{8})-\d{6}-[0-9a-f]{8}\.png')
_PHOTO = re.compile(r'game-(\d{8})-\d{6}-[0-9a-f]{8}\.png')
_IMAGE = re.compile(r'(?:game|view|recovery)-\d{8}-\d{6}-[0-9a-f]{8}\.png')
_ACTIONS = set('prepare run state pause settings install install-state cancel-install diagnose choose '
               'ensure-bbc launch-bbc detect-device read-slots folder-files folder-state folder-source receipts '
               'register version scripts script-list start-up'.split())


def _guard(f):
    """日志失败不得中断换队、回滚、记录战果或暂停 BBC。"""
    @functools.wraps(f)
    def safe(*args, **kwargs):
        try:
            return f(*args, **kwargs)
        except Exception:
            return None
    return safe


def _dir():
    path = dc.USER / 'diagnostics'
    path.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or path.is_junction() or path.resolve().parent != dc.USER.resolve():
        raise ValueError('请核对日志目录。')
    return path


def _plain(p):
    return not p.is_symlink() and p.is_file() and p.stat().st_nlink == 1


def _files(pattern):
    return sorted(p for p in _dir().iterdir() if pattern.fullmatch(p.name) and _plain(p))


def _details():
    return not (_dir()/'no-detail').exists()


def _capture():
    return not (_dir() / 'no-frame').exists()


def _clear_frames():
    for f in _photos():
        f.unlink(missing_ok=True)


def _priorities():
    """只用日志里的文件名做权重索引。清理候选必须另外通过目录和普通文件检查。"""
    score = {}
    order = 0
    for log in sorted(_files(_LOG), key=lambda p: (p.name[7:15], 'previous' not in p.name)):
        if log.stat().st_size > _MAX:
            continue
        with log.open('rb') as lines:
            for line in lines:
                if b'.png' not in line:
                    continue
                try:
                    item = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(item, dict):
                    continue
                order += 1
                event = item.get('event')
                # 同级按时间保留最近的介入前后画面，避免新故障现场被更早的报错挤走。
                rank = 3 if event in ('报错','任务暂停','异常恢复') else 1
                frames = item.get('frames')
                for i, frame in enumerate(frames if isinstance(frames, list) else []):
                    if not isinstance(frame, dict) or not isinstance(frame.get('file'), str):
                        continue
                    name = frame['file']
                    point = bool(frame.get('marks'))
                    score[name] = max(score.get(name, ()), (max(rank, 2 if point else 1), order, point, -i))
                if isinstance(item.get('detailImage'), str):
                    score[item['detailImage']] = (3, order, False, 0)
    return score


@_guard
def _trim_images(latest=()):
    """超限时腾出一小段余量，先清无关联图和旧观察帧。只管理本机诊断目录。"""
    folder = _dir()
    images = {p: p.stat() for p in _files(_IMAGE)}
    if len(images) <= _PICTURE_COUNT and sum(s.st_size for s in images.values()) <= _PICTURE_BYTES:
        return
    score = _priorities()
    def priority(p):
        return (p.name in latest, score.get(p.name, ()), images[p].st_mtime_ns)
    room = _PICTURE_BYTES - _PICTURE_BYTES//8
    slots = _PICTURE_COUNT - _PICTURE_COUNT//8
    for p in sorted(images, key=priority, reverse=True):
        n = images[p].st_size
        if slots and n <= room:
            room -= n
            slots -= 1
            continue
        try:
            if _dir() == folder and p.parent == folder and _plain(p) and p.stat() == images[p]:
                p.unlink(missing_ok=True)
        except OSError:
            continue


def _expire(trim=True):
    cutoff = (dt.date.today() - dt.timedelta(days=6)).strftime('%Y%m%d')
    for pattern in (_LOG, _PHOTO, _CROP, _RECOVERY):
        for f in _files(pattern):
            if pattern.fullmatch(f.name)[1] < cutoff:
                f.unlink(missing_ok=True)
    if trim:
        _trim_images()


@_guard
def cleanup():
    with _LOCK:
        _expire()


def _text(value):
    # 不记录玩家自定义的关卡名、脚本路径、BBC 弹窗标题、命令输出或凭据。
    if isinstance(value, (dict, list, tuple, bytes, bytearray)):
        return '[未记录原始数据]'
    s = str(value)[:1800]
    if s.startswith('换段准备'):
        phase=s.split('·',1)[-1].strip()
        known={'确认牵绊等级提升奖励','确认已结算的经验页','领取已结算的报酬',
               '确认已结算的牵绊页','战利品下一步','关闭连续出击提示','上次执行的关卡','地图上次挑战标记'}
        return '换段准备 · '+phase if phase in known else '换段准备'
    if 'BBC 弹窗需处理' in s:
        return 'BBC 弹窗需处理'
    if 'BBC 未进入运行状态' in s:
        return 'BBC 未进入运行状态，请核对脚本和阵容。'
    if any(k in s for k in ('{', '["', "['", 'servant_0_name', 'userSvt', 'cacheData', 'round1_turn')):
        return '[未记录原始数据]'
    if not re.search(r'[\u4e00-\u9fff]', s):
        return '[非手帐提示，详见异常类别和堆栈]'
    s = re.sub(r'(?i)(?:https?://|[a-z]:[\\/]|\\\\|/(?:home|users|tmp)/)[^\n，。]*', '[路径]', s)
    s = re.sub(r'(?i)[^，。\n]*\.(?:json|zip|ini|exe|db|csv|txt)\b', '[文件]', s)
    s = re.sub(r'(?i)(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?|localhost(?::\d+)?|emulator-\d+|[^\s，]+@[^\s，]+', '[地址]', s)
    s = re.sub(r'(?i)(?:authorization|cookie|token|password|secret|session|profile|user(?:id|name)?|uid|account|'
               r'账号|帐号|密码|令牌|昵称|用户(?:名|ID)?|玩家(?:名|ID)?|设备名|好友码|x-plan-key)[\s:=："\x27]+[^，。\n]*', '[已隐藏]', s)
    s = re.sub(r'[\da-zA-Z+/=_-]{18,}|\d{8,}', '[标识]', s)
    return ' '.join(s.split())[:480]


def _trace(exc):
    # 不用 format_exc()，不输出绝对文件名、源代码、局部变量或未经处理的异常参数。
    chain = []
    while exc and len(chain) < 4:
        frames = traceback.extract_tb(exc.__traceback__)[-10:]
        chain.append(dict(type=type(exc).__name__, frames=[
            f'{Path(f.filename).name}:{f.lineno} {f.name}' for f in frames]))
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return chain


def _environment():
    adb = str(dc.path('adb')).casefold()
    simulator = 'MuMu' if 'mumu' in adb or 'nx_device' in adb else (
        '雷电' if any(k in adb for k in ('ldplayer','leidian','dnplayer')) else '本机 ADB')
    bbc = '未核实'
    try:
        version = dc.status(scan=False).get('bbcVersion', '')
        if re.fullmatch(r'\d[\d.]{1,19}', version):
            bbc = version
    except Exception:
        pass
    return dict(bbc=bbc, emulator=simulator)


def _write(event, **values):
    now = dt.datetime.now()
    entry = dict(time=now.isoformat(timespec='milliseconds'), version=dc.VERSION, build=dc.BUILD, event=event)
    state = getattr(_THREAD, 'task', None)
    if state:
        entry.update(state['labels'])
        if event in ('报错','任务暂停','异常恢复','卡顿','BBC通信异常','手动停止','任务结束'):
            if state.get('checkpoint'):entry['checkpoint']=state['checkpoint']
            if state.get('moduleAt') is not None:
                entry['moduleMs']=max(0,round((time.monotonic()-state['moduleAt'])*1000))
        if state.get('bbc') and event in ('报错','任务暂停','异常恢复','卡顿','BBC通信异常'):
            entry['bbcState']=dict(state['bbc'])
            if 'bbcTime' in state:entry['bbcAgeMs']=max(0,round(1000*(time.monotonic()-state['bbcTime'])))
    entry.update(values)
    # 测试器订阅只在当前线程生效，避免模拟操作出现在玩家真实的周回记录中。
    listener = getattr(_THREAD, 'listener', None)
    if listener is not None:
        listener(entry)
        return
    line = (json.dumps(entry, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')
    with _LOCK:
        path = _dir() / now.strftime('events-%Y%m%d.jsonl')
        if not path.exists():
            _expire(trim=False)
        elif not _plain(path):
            return
        elif path.stat().st_size + len(line) > _MAX:
            prev = path.with_name(path.stem + '-previous.jsonl')
            if prev.exists() and not _plain(prev):
                return
            path.replace(prev)
        with path.open('ab') as stream:
            stream.write(line)
        if values.get('frames') or values.get('detailImage'):
            _trim_images([f.get('file') for f in values.get('frames', [])] + [values.get('detailImage')])


def _position(task, n):
    for i, (lo, hi) in enumerate(task['steps'], 1):
        if lo <= n <= hi:
            task['labels'].update(stage=i, run=n, stageEnd=hi)
            task['labels'].pop('formation', None)
            if lo in task['formations']:
                task['labels']['formation'] = task['formations'][lo]
            break


@_guard
def start(mode, bundle, first, last):
    with _LOCK:
        task = dict(enabled=_capture(), details=_details(), recent=[], buffer=[], labels=dict(task=secrets.token_hex(4), mode=mode),
                    formations={lo:v[0] for lo,v in bundle.get('_bindings',{}).items() if type(v[0]) is int},
                    steps=[(s['start'], s['end']) for s in bundle['steps']], runEnd=last, page=None, frame=None)
        _THREAD.task = task
    _position(task, first)
    _write('任务开始', first=first, last=last, crownDialog=mode!='check' and bundle.get('_own_only',True),
           ownOnly=bool(bundle.get('_own_only',True)), early=bool(bundle.get('_end_on_cap')),
           manageEmbers=(bundle.get('_embers') or {}).get('mode') in ('store','sell','both','train'),
           trainingTargets=len(bundle.get('_training') or []),emberLimit=(bundle.get('_embers') or {}).get('limit',0),
           stoneLimit=(bundle.get('_stone') or {}).get('limit',0),
           autoMaster=bundle.get('_auto_master',False), allowItems=bundle.get('_allow_items',False), **_environment())


_PHASES = frozenset(('启动核对', '编队脚本', '回关与助战', '调位与换人', '礼装调整', '保存编队',
                     '御主装备', '出击准备', '茶壶开关', '战斗与结算', '提前满绊', '梦火开放', '梦火前补刷',
                     '满仓处理', '支援恢复', '闪退恢复'))


def recovery_progress():
    """Only structured, local progress. Never forward log text, paths or exceptions."""
    task=getattr(_THREAD,'task',None) or {}
    info=task.get('labels') or {}
    parts=[]
    if info.get('module') in _PHASES:parts.append('手帐当前模块为'+info['module'])
    if task.get('previousModule') in _PHASES:parts.append('前一模块为'+task['previousModule'])
    if type(info.get('run')) is int:parts.append('任务定位到第 %d 局'%info['run'])
    if type(task.get('runEnd')) is int:parts.append('本次范围到第 %d 局'%task['runEnd'])
    point=task.get('checkpoint') or {}
    kind=point.get('kind')
    if kind in ('settled','extra','cut') and type(point.get('credited')) is int and type(point.get('following')) is int:
        done={'settled':'第 %d 局已结算','extra':'已记录第 %d 局对应的补刷','cut':'第 %d 局所在阶段已提前结束'}[kind]
        parts.append((done+'，下一局为第 %d 局，不重复记账')%(point['credited'],point['following']))
    facts=task.get('recoveryFacts',())
    if facts:parts.append('最近已核实的步骤为'+'、'.join(facts))
    return '。'.join(parts)


@_guard
def ds_begin(scene,cause=None):
    """同一断点多轮询问共用一个编号，随本地任务推进结束。"""
    task=getattr(_THREAD,'task',None)
    if not task:return
    if task['labels'].get('recoveryId'):
        _write('DS复查',message=_text(f'{scene} · {cause or "根据新画面继续定位"}'))
        return
    import sys
    frames=traceback.extract_stack(limit=16)
    source=next((f'{Path(f.filename).name}:{f.lineno}' for f in reversed(frames)
                 if re.fullmatch(r'[a-z_]+\.py',Path(f.filename).name)
                 and Path(f.filename).name not in ('diagnostics.py','ds_recovery.py','widget_events.py')),'手帐')
    exc=sys.exc_info()[1]
    if not cause and exc and isinstance(exc,RuntimeError) and str(exc):
        cause=str(exc)
    if not cause:
        cause={'支援失效回关':'支援角色已失效，需返回原关卡','闪退重登回关':'游戏中断重登后未返回目标关卡',
               '中断战斗':'检测到中断战斗，需返回原战斗','网络重连':'网络异常未自动恢复',
               '结算回关':'战后页面未能按正常路径回到原关卡'}.get(scene,scene+'未能按预期推进，需重新定位')
    task['labels']['recoveryId']=secrets.token_hex(6)
    task['dsTime']=time.monotonic()
    widget_events.observe(event='ai')
    task['dsClicks']=0
    _write('DS介入',scene=_text(scene),source=source,message=_text(cause),trace=_trace(exc) if exc else [])


@_guard
def ds_end(outcome,message):
    task=getattr(_THREAD,'task',None)
    if not task or not task['labels'].get('recoveryId'):return
    if outcome=='resolved':widget_events.observe(event='resolved')
    try:
        if task.get('frame') and task['enabled']:
            image,_,at=task['frame']
            if at>=task['dsTime'] and time.monotonic()-at<30:
                incident('恢复后现场 · '+message,image)
        _write('DS结束',outcome=outcome,message=_text(message),elapsedMs=round((time.monotonic()-task['dsTime'])*1000))
    finally:
        task['labels'].pop('recoveryId',None)
        task.pop('dsPending',None)


@_guard
def phase(name):
    """固定的模块名只写入当前任务日志，不采集计划内容。"""
    task = getattr(_THREAD, 'task', None)
    if name not in _PHASES:return
    if task and task['labels'].get('module') != name:
        ds_end('resolved','本地流程已进入'+name)
        now=time.monotonic()
        previous=task['labels'].get('module')
        task['previousModule']=previous
        elapsed=round((now-task.get('moduleAt',now))*1000)
        task['moduleAt']=now
        task['labels']['module'] = name
        widget_events.pulse(module=name)
        _write('步骤', message='进入模块 · ' + name, previousModule=previous, previousMs=max(0,elapsed))


@_guard
def recovery_step(action,x,y,result):
    if action not in ('retry','close','notice','next','entry','node','map','chapter','exit','back_menu','confirm_grand_entry'):return
    if type(x)!=int or type(y)!=int or not 0<=x<1280 or not 0<=y<720:return
    labels={'changed':'页面已变化，等待本地识别','still':'画面未变化','duplicate':'已阻止重复点击'}
    if result in labels and getattr(_THREAD,'task',None):
        _write('恢复验证',action=action,xy=[x,y],result=result,
               message=f'恢复动作 {action} ({x}, {y}) · {labels[result]}')


@_guard
def progress(number, following, kind):
    task=getattr(_THREAD,'task',None)
    if not task or kind not in ('settled','extra','cut'):return
    ds_end('resolved',f'本地已核实第 {number} 局进度')
    checkpoint=dict(credited=number,following=following,kind=kind)
    task['checkpoint']=checkpoint
    task.pop('recoveryFacts',None)
    label={'settled':'正常结算','extra':'补刷结算','cut':'提前收段'}[kind]
    _write('进度已保存',checkpoint=checkpoint,message=f'{label} · 第 {number} 局 · 下一局 {following}')


_RECOVERY_FACTS=(
    ('已核对本段 BBC 战斗脚本','核对本段 BBC 脚本'),
    ('已识别唯一且稳定的「上次执行」标记','定位上次执行的关卡'),
    ('已回到该关卡的助战列表','返回助战列表'),
    ('BBC 已选完助战并停止','选定助战并停止 BBC'),
    ('已核实自有固定从者','核对固定从者'),
    ('已逐位核实从者和礼装','核对从者和礼装'),
    ('已核对御主服','核对御主服'),
    ('已核实从者满仓，BBC 已停止','确认满仓并停止 BBC'),
    ('BBC 种火处理完成','完成本次种火处理'),
    ('已重登并找回原关卡','重新登录并找回关卡'),
)


@_guard
def message(msg):
    task = getattr(_THREAD, 'task', None)
    if not task:
        return
    m = re.match(r'(?:准备第|第)\s*(\d+)\s*(?:局|至)', str(msg))
    if m:
        _position(task, int(m[1]))
    # 只转发以下固定描述，绝不转发日志原文、设备路径、玩家昵称或密钥。
    if isinstance(msg,str):
        for prefix,fact in _RECOVERY_FACTS:
            if msg.startswith(prefix):
                facts=task.get('recoveryFacts',[])
                task['recoveryFacts']=([v for v in facts if v!=fact]+[fact])[-3:]
                break
    _write('步骤', message=_text(msg))


# Keep observations local to one run. Never issue new ADB or BBC queries to populate the timeline.
@_guard
def operation(args, sent, elapsed):
    task=getattr(_THREAD,'task',None)
    if not task or args[:2]!=('shell','input'):return
    action=args[2]
    if action=='motionevent':
        action=args[3]
        if action not in ('DOWN','MOVE','UP'):return
        coords=args[4:6]
    elif action in ('tap','swipe'):
        coords=args[3:7] if action=='swipe' else args[3:5]
    else:return
    point=list(map(int,coords))
    if len(point)!=(4 if action=='swipe' else 2) or any(not 0<=v<(720 if i%2 else 1280) for i,v in enumerate(point)):return
    task['serial']=task.get('serial',0)+1
    import sys
    caller=sys._getframe(3)
    src=Path(caller.f_code.co_filename).name
    source=(src+':'+str(caller.f_lineno)) if re.fullmatch(r'[a-z_]+\.py',src) else '手帐'
    tag=dict(seq=task['serial'],action=action,xy=point,sent=bool(sent),durationMs=round(elapsed*1000),source=source)
    if task.get('page'):tag['screen']=task['page'][0]
    if task['enabled'] and task.get('buffer') and time.monotonic()-task['buffer'][-1][2]<=3:
        task['pressed']=(task.get('pressed',[])+[(task['buffer'][-1],tag)])[-4:]
    _write('手帐操作',**tag)
    if task['labels'].get('recoveryId') and sent and action in ('tap','swipe','UP'):
        task['dsPending']=task['serial']


@_guard
def bbc_status(command,reply=None):
    task=getattr(_THREAD,'task',None)
    if not task:return
    if command in ('get_status','bond_assist_status') and isinstance(reply,dict):
        if command=='get_status':
            val={k:reply[k] for k in ('ready','device_available','device_running') if type(reply.get(k)) is bool}
            settings=reply.get('battle_settings')
            for obj,key in ((reply,'popup_queue_size'),(settings,'run_times'),(settings,'battle_type_index')):
                x=obj.get(key) if isinstance(obj,dict) else None
                if type(x) in (int,str) and re.fullmatch(r'[0-9]{1,6}',str(x)):val[key]=int(x)
            if not val:return
            widget_events.observe(bbc='未就绪' if val.get('ready') is False else
                                  '设备离线' if val.get('device_available') is False else
                                  '运行中' if val.get('device_running') else '已连接')
            if reply.get('device_running') is True and task.get('bbc',{}).get('assist')=='working':
                val['assist']='working'
        else:
            if reply.get('state') not in ('working','failed','done','idle'):return
            val=dict(task.get('bbc',{}),assist=reply['state'])
            val.pop('assistDetail',None)
            if (reply['state']=='failed' and isinstance(reply.get('detail'),str)
                    and re.fullmatch(r'(init|prepare|screen|class|support|stop|worker)( / [A-Za-z_]{1,50})?',reply['detail'])):
                val['assistDetail']=reply['detail']
        changed=task.get('bbc')!=val
        task['bbc']=val
        if command=='get_status':task['bbcTime']=time.monotonic()
        if changed:_write('BBC状态',snapshot=val)
    elif command=='get_popups' and isinstance(reply,dict):
        for item in (reply.get('popups') or [])[:5]:
            if not isinstance(item,dict):continue
            body=' '.join(str(item.get(k,'') or '')[:500] for k in ('title','message'))
            keys=('队伍配置错误','正在结束任务','自动连接失败','助战排序不符合','脚本停止','其他任务运行中',
                  '技能','操作序列','宝具','已满','闪退','界面','回合','出击','战斗','初始化','阵容','截图','助战','失败')
            why='、'.join(k for k in keys if k in body) or '其他提示'
            if task.get('popupHint')!=why:
                task['popupHint']=why
                _write('BBC弹窗',message=why)
    elif command=='bond_ember_status' and isinstance(reply,dict):
        row={k:reply[k] for k in ('kind','state','stage','detail','batches','full','used','steps')
             if k in reply and re.fullmatch(r'[a-zA-Z0-9_]{1,48}',str(reply[k]))}
        if row!=task.get('bbcEmbers'):_write('BBC种火',snapshot=row)
        task['bbcEmbers']=row
    elif command in ('connect_adb','start_battle','stop_battle','bond_ember_start','bond_ember_stop','set_battle_type','set_run_times','bond_assist_select',
                     'bond_assist_stop','bond_ember_drag','bond_ember_prepare','bond_slots_bind','bond_slots_release',
                     'bond_script_bind','bond_script_release','bond_ap_off','popup_response'):
        _write('BBC指令',command=command,accepted=isinstance(reply,dict) and reply.get('success') is True)
    elif reply is None and command in ('get_status','bond_assist_status','get_settings','get_config'):
        widget_events.observe(bbc='通信异常')
        _write('BBC通信异常',command=command)


@_guard
def stall(reason,seconds):
    task=getattr(_THREAD,'task',None)
    if not task:return
    widget_events.pulse(warning=f'已等待 {int(seconds)} 秒 · {_text(reason)}。手帐继续观察。')
    now=time.monotonic()
    # Long static scenes should produce one case, not a folder full of duplicate captures.
    last=task.get('lastStall')
    if last and now-last[0]<90 and last[1]==task['labels'].get('run'):return
    task['lastStall']=(now,task['labels'].get('run'))
    widget_events.observe(event='stall')
    _write('卡顿',message=_text(reason),seconds=int(seconds),frames=_frames(task) or [])


class BBCStallWatch:
    """BBC 执行期间只在本机判断进度。战斗中的人物待机动画不算进度。"""
    def __init__(self):
        self.key = self.ref = self.battle = None
        self.next_sample = 0

    @_guard
    def observe(self, image, key, now, stage, delay):
        if getattr(image, 'shape', ()) != (720, 1280, 3):
            return
        if key != self.key:
            self.key, self.ref, self.battle, self.next_sample = key, None, None, 0
        if now < self.next_sample:
            return
        self.next_sample = now + 1
        import cv2
        import resume_retry
        combat=key=='battle' or (isinstance(key,(list,tuple)) and key and key[0]=='battle')
        battle=resume_retry.progress(image) if combat else None
        small=None if battle is not None else cv2.resize(image[65:680, 45:1235], (80, 44), interpolation=cv2.INTER_AREA)
        changed=(not resume_retry.same_progress(self.battle,battle) if battle is not None
                 else self.ref is None or cv2.absdiff(small,self.ref).mean()>12)
        if changed:
            widget_events.pulse()
            self.battle=battle
            self.ref, self.since, self.reported = small, now, False
        elif not self.reported and now - self.since >= delay:
            stall(stage, now - self.since)
            self.reported = True


@_guard
def _still(task,image,page,now,device):
    if getattr(device,'bbc_active',False) is True or image.shape!=(720,1280,3):
        task.pop('still',None)
        return
    old=task.get('still')
    if old and now-old[1]<1:return
    import cv2
    thumb=cv2.resize(image[55:680,40:1240],(80,44),interpolation=cv2.INTER_AREA)
    if not old or old[2]!=page or now-old[1]>12 or cv2.absdiff(thumb,old[3]).mean()>12:
        widget_events.pulse()
        task['still']=[now,now,page,thumb,False]
    else:
        old[1]=now
        if not old[4] and now-old[0]>=30:
            old[4]=True
            stall('手帐等待的游戏页面持续无变化',now-old[0])

@_guard
def recognition(image, page, mode, device=None):
    # 只复用运行中的取帧，不额外启动或查询设备。只在报错时保留可识别的界面局部。
    task = getattr(_THREAD, 'task', None)
    if not task:
        return
    current = (page or 'unknown', mode)
    widget_events.observe(device='已连接')
    if task['enabled'] or task['details']:
        task['frame'] = (image, page, time.monotonic())
    if task['enabled']:
        task['device']=device
        if task.get('dsPending') and task.get('dsClicks',0)<12:
            n=task.pop('dsPending')
            task['dsClicks']+=1
            incident(f'操作 #{n} 后首帧',image)
        frames=task['buffer']
        frame=(*task['frame'],mode)
        if frames and frames[-1][1]==page and frame[2]-task.get('sample',0)<.85:
            frames[-1]=frame
        else:
            task['sample']=frame[2]
            task['buffer']=(frames+[frame])[-5:]
    _still(task,image,current[0],time.monotonic(),device)
    if task['page'] != current:
        task['recent']=(task['recent']+[dict(page=current[0],capture=mode,at=time.monotonic())])[-8:]
        task['page'] = current
        _write('画面识别', page=current[0], capture=mode, width=image.shape[1], height=image.shape[0])


@_guard
def remember_full(a):
    task=getattr(_THREAD,'task',None)
    if task and task.get('details') and a.shape==(720,1280,3):
        task['overflow']=(time.monotonic(),a[120:610,201:1079].copy())


@_guard
def ember_failure(kind,stage,image,device):
    task=getattr(_THREAD,'task',None)
    if not task or kind not in ('train','store','sell'):return
    task.pop('overflow',None)  # The capacity prompt is no longer the failing page.
    if not (task.get('enabled') or task.get('details')) or image.shape!=(720,1280,3):return
    import relaunch
    if relaunch.focus(device)!=relaunch.PKG:return
    if task.get('enabled'):
        name=_save_frame(task,'game',image)
        if name:
            task['emberFailFrame']=dict(file=name,page='ember_'+kind,ageMs=0,capture='game')
            _write('BBC种火',message='中断时的游戏画面',kind=kind,stage=_text(stage)[:48],
                   frames=[task['emberFailFrame']])
    if task.get('details') and kind=='train':
        import training
        if training.chosen(image) or training.popup(image):
            task['emberFailDetail']=(time.monotonic(), image[98:707,355:1270].copy())


@_guard
def _detail_image(task):
    # 仅保存已可靠定位的游戏区域，不包含模拟器外框、助战名单、桌面或账号页。
    if not task.get('details') or not task.get('frame'):return
    a,page,ts=task['frame']
    if time.monotonic()-ts>30 or a.shape!=(720,1280,3):return
    import cv2,filters,navigation
    if task.get('emberFailDetail') and time.monotonic()-task['emberFailDetail'][0]<30:
        region=task['emberFailDetail'][1]
    elif card:=navigation.bond_card_action(a):
        region=a[35:712,435:865] if card[0]==navigation.CE_SHOW else a[5:515,:880]
    elif filters.dialog(a) or filters.sv_dialog(a):
        region=a[30:688,173:1157]
    elif page in ('ce','reward','sv'):
        region=a[100:708,75:1240]
    elif page in ('edit','confirm'):
        region=a[215:665,10:1270]
    else:
        # 清理时可能已经关闭弹窗并返回地图。只取当前任务刚核实过的满仓区域。
        when,region=task.get('overflow',(0,None))
        if region is None or time.monotonic()-when>120:return
    ok,data=cv2.imencode('.png',region)
    if not ok or data.nbytes>_PHOTO_MAX:return
    with _LOCK:
        if not _details():return
        name=time.strftime('view-%Y%m%d-%H%M%S-')+task['labels']['task']+'.png'
        with (_dir()/name).open('xb') as stream:stream.write(data.tobytes())

        return name


@_guard
def detail(area,**values):
    if area not in ('training','bbc','support','filter','preview','capacity','config','quest'):return
    allowed={'ready','available','started','connected','working','retry','errorCode','x','y','rotation','reconnected',
             'rare','role','offset','thumb','expected','actual','score','matched','mlb','ocr','buttons','full',
             'ownOnly','ap','restart','compatible','step','candidates','current','kind'}
    clean={k:v for k,v in values.items() if k in allowed and type(v) in (bool,int,float) and abs(v)<10000000}
    _write('诊断',area=area,**clean)


@_guard
def error(op, exc):
    operation = op if isinstance(op, str) and op in _ACTIONS else '本机接口'
    reason = _text(exc) if type(exc) in (RuntimeError, ValueError) else type(exc).__name__
    fields = _environment()
    task=getattr(_THREAD,'task',None)
    if task:
        fields['frames']=_frames(task) or []
        frame=task.pop('emberFailFrame',None)
        if frame and not any(p.get('file')==frame['file'] for p in fields['frames']):
            fields['frames'].insert(0,frame)
        task['reported']=bool(fields['frames'])
        fields['recent']=[dict(page=r['page'],capture=r['capture'],ageMs=int((time.monotonic()-r['at'])*1000)) for r in task['recent']]
    cause = exc
    for _ in range(4):
        if cause is None:
            break
        if type(cause).__name__ == 'CaptureError':
            fields['attempts'] = [_text(a.summary()) for a in cause.attempts]
        cause = cause.__cause__
    _write('报错', operation=operation, message=reason, trace=_trace(exc), **fields)


@_guard
def finish(paused, cancelled=False, *, failure=True):
    task = getattr(_THREAD, 'task', None)
    if not task:
        return
    try:
        if cancelled:ds_end('stopped','用户已停止任务')
        elif paused:ds_end('paused','恢复后仍需核实，任务暂停')
        else:ds_end('resolved','本地任务已正常结束')
        crop=_detail_image(task) if failure and paused and not cancelled else None
        pictures=[] if cancelled or not paused or not failure or task.get('reported') else (_frames(task) or [])
        _write('手动停止' if cancelled else '任务暂停' if paused else '任务结束', screenshot=bool(pictures or task.get('reported')),frames=pictures,detailImage=crop)
    finally:
        del _THREAD.task


@_guard
def result(op, data):
    # diagnose 的 report 本身仅由固定分类和数字组成，不读取其 note 字段。
    if op == 'diagnose':
        _write('连接检查', passed=data['ok'], report=_text(data['report']))
    elif op == 'install-state' and not data.get('busy') and data.get('percent') != 100:
        if data.get('msg'):
            _write('组件导入', message=_text(data['msg']))
    elif op == 'detect-device' and not data.get('serial'):
        _write('未识别设备', message=_text(data.get('note','')))


def _latest():
    return max(_photos(),key=lambda p:p.stat().st_mtime_ns,default=None)


def _photos():
    return _files(_PHOTO)+_files(_RECOVERY)


def _revision():
    return hashlib.sha256('|'.join(f'{f.name}:{f.stat().st_mtime_ns}:{f.stat().st_size}' for f in _photos()).encode()).hexdigest()


@_guard
def _save_frame(task, prefix, a, digest=None):
    """同一任务、同一天、同一图种的完全相同画面只写一次。原事件仍各自保留标记和时间。"""
    import cv2
    if prefix not in ('game','recovery'):
        return
    stamp = time.strftime('%Y%m%d-%H%M%S-')
    key = (prefix, stamp[:8], digest or hashlib.sha256(a.tobytes()).digest())
    cache = task.setdefault('pictures', {}) if task else {}
    with _LOCK:
        if not _capture():
            return
        folder = _dir()
        if key in cache:
            name, stat = cache[key]
            p = folder / name
            if _plain(p):
                now = p.stat()
                if (now.st_size, now.st_mtime_ns, now.st_ino) == stat:
                    return name
        ok, data = cv2.imencode('.png', a, [cv2.IMWRITE_PNG_COMPRESSION, 2])
        if not ok or data.nbytes > _PHOTO_MAX:
            return
        name = prefix + '-' + stamp + secrets.token_hex(4) + '.png'
        p = folder / name
        with p.open('xb') as stream:
            stream.write(data.tobytes())
        now = p.stat()
        if len(cache) >= _PICTURE_COUNT:
            cache.pop(next(iter(cache)))
        cache[key] = name, (now.st_size, now.st_mtime_ns, now.st_ino)
        return name


@_guard
def _frames(task):
    if not task or not task['enabled'] or not _capture():return []
    now=time.monotonic()
    result=[]
    known={}
    pressed=task.get('pressed',[])
    frames=task.get('buffer',[])+[frame for frame,_ in pressed]
    for a,page,ts,mode in sorted(frames,key=lambda x:x[2],reverse=True):
        if now-ts>30 or a.shape!=(720,1280,3):continue
        if not page:
            import filters,resultvision
            if not filters.sv_dialog(a) and not filters.dialog(a) and resultvision.detect_frame(a).get('kind') not in ('battle','loot','victory','repeat','support_lost','defeat','bond','ap','friend','fight','disconnect'):
                # Unknown recent screen is eligible only when the game is still in focus.
                if now-ts>3 or not task.get('device'):continue
                import relaunch
                try:
                    if relaunch.focus(task['device'])!=relaunch.PKG:continue
                except Exception:continue
        digest=hashlib.sha256(a.tobytes()).digest()
        marks=[m for frame,m in pressed if frame[0] is a and frame[2]==ts]
        if digest in known:
            found=known[digest]
            for m in marks:
                if m not in found.setdefault('marks',[]):found['marks'].append(m)
            continue
        name=_save_frame(task,'game',a,digest)
        if not name:continue
        pic=dict(file=name,page=page or 'unknown',ageMs=round(1000*(now-ts)),capture=mode)
        if marks:pic['marks']=marks
        known[digest]=pic
        result.append(pic)
    return result


@_guard
def incident(title,a):
    with _LOCK:
        task=getattr(_THREAD,'task',None)
        name=_save_frame(task,'recovery',a) if getattr(a,'shape',None)==(720,1280,3) else None
        if not name:
            _write('异常恢复',message=_text(title),frames=[])
            return
        recent=_frames(task) if task and task.get('pressed') and not task['labels'].get('recoveryId') else []
        _write('异常恢复',message=_text(title),frames=[dict(file=name,page='recovery',ageMs=0)]+(recent or []))
        return name


def _action_text(e):
    point=e.get('xy',[])
    if not isinstance(point,list) or len(point) not in (2,4) or not all(type(x)==int for x in point):return '位置未知'
    name={'tap':'点击','swipe':'滑动','DOWN':'按下','MOVE':'拖动','UP':'抬起'}.get(e.get('action'),'输入')
    pos=' → '.join(f'({x}, {y})' for x,y in zip(point[::2],point[1::2]))
    status='已发送' if e.get('sent') else '发送结果未知'
    return f"#{e.get('seq')} {name} {pos} · {status} · {e.get('durationMs')} ms"


def _overlay(marks):
    import html
    paths=[]
    labels=[]
    for m in marks:
        pt=m.get('xy')
        if (not isinstance(pt,list) or len(pt) not in (2,4) or type(m.get('seq'))!=int or
                not all(type(x)==int and 0<=x<(1280 if i%2==0 else 720) for i,x in enumerate(pt))):continue
        x,y=pt[:2]
        color='#ff3857' if m.get('sent') else '#f9ad00'
        paths.append(f'<circle cx="{x}" cy="{y}" r="22" stroke="white" stroke-width="10" fill="none"/><circle cx="{x}" cy="{y}" r="22" stroke="{color}" stroke-width="6" fill="none"/>')
        if len(pt)==4:
            u,v=pt[2:]
            paths.append(f'<line x1="{x}" y1="{y}" x2="{u}" y2="{v}" stroke="{color}" stroke-width="7"/><circle cx="{u}" cy="{v}" r="12" fill="{color}" stroke="white" stroke-width="4"/>')
        tx,ty=min(x+27,1150),max(y-24,39)
        paths.append(f'<text x="{tx}" y="{ty}" font-size="34" font-weight="bold" stroke="#111" stroke-width="7" paint-order="stroke" fill="white">#{m["seq"]}</text>')
        labels.append(html.escape(_action_text(m)))
    if not paths:return '',''
    return '<svg viewBox="0 0 1280 720" aria-hidden="true">'+''.join(paths)+'</svg>','<br>'+'<br>'.join(labels)


def _brief(e):
    if e.get('previousModule') and type(e.get('previousMs')) is int:
        return f"{e.get('message','')}（{e['previousModule']} 用时 {e['previousMs']/1000:.2f} 秒）"
    if e.get('event')=='手帐操作':return _action_text(e)+' · '+str(e.get('source',''))
    if e.get('event')=='BBC状态':
        b=e.get('snapshot') or {}
        show=lambda k: {True:'是',False:'否'}.get(b.get(k),'未知')
        return (f"运行 {show('device_running')} · 就绪 {show('ready')} · 设备可用 {show('device_available')} · "
                f"剩余 {b.get('run_times','—')} 局 · 模式编号 {b.get('battle_type_index','—')} · "
                f"弹窗 {b.get('popup_queue_size','—')} · 选助战 {b.get('assist','—')}")
    if e.get('event')=='画面识别':return f"{e.get('page')} · {e.get('capture')} · {e.get('width')}×{e.get('height')}"
    if e.get('message'):return str(e['message'])
    return ' · '.join(str(k)+'='+str(v) for k,v in e.items() if k not in ('time','version','build','task','mode','run','stage','formation','stageEnd','event','frames','trace','bbcState'))


def _timeline(r):
    import html
    def esc(s):return html.escape(str(s))
    parts=[]
    cp=r.get('checkpoint')
    if isinstance(cp,dict):
        parts.append('<p>最近已保存第 '+esc(cp.get('credited'))+' 局，下一计划局号 '+esc(cp.get('following'))+'。</p>')
    if type(r.get('moduleMs')) is int:
        parts.append(f"<p>本步骤已运行 {r['moduleMs']/1000:.2f} 秒。</p>")
    if 'bbcState' in r:
        age=str(r['bbcAgeMs'])+' ms 前' if 'bbcAgeMs' in r else '仅有助战状态'
        parts.append('<p><b>BBC 快照</b>　'+esc(age)+'　'+esc(_brief(dict(event='BBC状态',snapshot=r['bbcState'])))+'</p>')
    else:parts.append('<p>尚未取得 BBC 状态。</p>')
    parts.append('<details open><summary>操作时间线</summary><table>')
    for item in r['before']+[r]+r['after']:
        cls=' class="now"' if item is r else ''
        parts.append(f'<tr{cls}><td>'+esc(str(item.get('time',''))[11:])+'</td><td>'+esc(item.get('event',''))+'</td><td>'+esc(_brief(item))+'</td></tr>')
    parts.append('</table></details>')
    return ''.join(parts)


def _index(z,events,added,attach):
    import html
    from collections import defaultdict,deque
    before=defaultdict(lambda:deque(maxlen=32))
    following=defaultdict(list)
    cases=[]
    last={}
    for e in sorted(events,key=lambda e:e.get('time','')):
        key=e.get('task','')
        kind=e.get('event')
        if key:
            for case in following[key]:
                case['after'].append(e)
            following[key]=[c for c in following[key] if len(c['after'])<12]
        if kind in ('报错','异常恢复','页面异常','任务暂停','卡顿'):
            if kind=='任务暂停' and key in last:
                prev=last.pop(key)
                prev['detailImage']=e.get('detailImage')
                if not prev.get('frames'):prev['frames']=e.get('frames',[])
                continue
            rec={**e,'before':list(before[key]),'after':[]}
            if key:following[key].append(rec)
            if kind=='报错' and key:last[key]=rec
            cases.append(rec)
        if kind in ('步骤','诊断','画面识别','任务开始','异常恢复','卡顿','手帐操作','BBC状态','BBC种火','BBC指令','BBC通信异常','进度已保存','恢复验证'):
            before[key].append(e)
    def esc(s):return html.escape(str(s))
    body=['<meta charset="utf-8"><title>手帐故障索引</title><style>body{font:16px/1.6 system-ui;background:#f0f5f8;color:#17334b;max-width:1100px;margin:2em auto}section{padding:1em;margin:1em;background:white;border-radius:12px}img{display:block;width:100%}figure{display:inline-block;vertical-align:top;margin:6px;width:min(480px,96%)}figure a{position:relative;display:block}svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}figcaption,td{font-size:14px;overflow-wrap:anywhere}summary{cursor:pointer;color:#12695d;font-weight:bold;margin:10px 0}table{width:100%;border-collapse:collapse}td{border-bottom:1px solid #dce5ed;padding:6px}td:first-child,td:nth-child(2){white-space:nowrap}.now{background:#fff0d7;font-weight:bold}pre{white-space:pre-wrap;overflow-wrap:anywhere}b{color:#12695d}</style><h1>手帐故障索引</h1>请先解压整个 ZIP。最新事件在前，点击缩略图查看原图。卡顿和恢复记录不代表停机。圆圈标注手帐发起操作的位置，滑动终点为实心点。点击图片查看未标注原图。BBC 自身点击不在记录范围内。']
    for r in reversed(cases):
        head=' · '.join(str(r.get(k,'—')) for k in ('time','event','version','build','task'))
        body.append('<section><b>'+esc(head)+'</b><h3>'+esc(r.get('message',r.get('kind','待核实进度')))+'</h3>')
        body.append(esc('　'.join(t+str(r.get(k,'—')) for t,k in [('局号 ','run'),('阶段 ','stage'),('编队 ','formation'),('模块 ','module'),('操作 ','operation')])))
        if r.get('event')=='卡顿':body.append('<p>持续约 '+esc(r.get('seconds','—'))+' 秒</p>')
        pics=list(r.get('frames',[]))
        if r.get('detailImage'):pics.append(dict(file=r['detailImage'],page='局部图'))
        r['included']=[]
        for pic in pics:
            f=pic.get('file')
            if f not in added:continue
            r['included'].append(f)
            label=esc(pic.get('page',''))+(' · 记录前 '+esc(pic['ageMs'])+' ms' if 'ageMs' in pic else '')
            overlay,notes=_overlay(pic.get('marks',[]))
            body.append(f'<figure><a href="{f}"><img loading="lazy" src="{f}">{overlay}</a><figcaption>{label}{notes}</figcaption></figure>')
        if not r['included']:body.append('<p>未附图。'+('没有可用游戏帧、文件已失效或此错误发生在取帧前。' if attach else '未启用截图或导出时未附图。')+'</p>')
        body.append(_timeline(r))
        body.append('<details><summary>异常堆栈和取帧信息</summary><pre>'+esc(json.dumps({k:v for k,v in r.items() if k not in ('before','after')},ensure_ascii=False,indent=2))+'</pre></details></section>')
    other=added-{name for r in cases for name in r['included']}
    if other:
        body.append('<section><h3>未关联的历史截图</h3>早期版本或日志轮换后仅保留的图片，请按时间核对。')
        body.extend(f'<p><a href="{name}">{name}</a></p>' for name in sorted(other))
        body.append('</section>')
    import ds_report
    if ds_report.write(z,events,added,attach,_overlay):
        body.insert(1,'<p><a href="DeepSeek恢复索引.html">查看 DeepSeek 介入的断点、点击位置和恢复结果</a></p>')
    z.writestr('故障索引.html',''.join(body))
    z.writestr('incidents.json',json.dumps(cases,ensure_ascii=False,indent=2))


def _export(attach, expected, revision=None):
    # 只打包由本模块生成的文件，不递归遍历资料、配置或用户指定目录。
    output = io.BytesIO()
    logs = sorted(_files(_LOG), key=lambda p:p.stat().st_mtime_ns, reverse=True)
    if not logs:
        raise ValueError('还没有报错或周回记录。')
    image = None
    if attach:
        image = _latest()
        if revision is not None and revision!=_revision():raise ValueError('报错图片已更新，请重新打开设置后导出。')
        if not _capture() or not image or expected != image.name or image.stat().st_size > _PHOTO_MAX:
            raise ValueError('最近截图已变化，请重新核对后勾选。')
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        total = 0
        crops=set()
        events=[]
        for item in logs:
            size = item.stat().st_size
            if size > _MAX:continue
            payload=item.read_bytes()
            for line in payload.splitlines():
                try:events.append(json.loads(line))
                except ValueError:pass
            crops.update(x.decode('ascii') for x in re.findall(rb'"detailImage"\s*:\s*"(view-\d{8}-\d{6}-[0-9a-f]{8}\.png)"',payload))
            z.writestr(item.name, payload)
            total += size
        if not total:
            raise ValueError('没有可导出的运行记录。')
        saved=[]
        if _details():
            for f in _files(_CROP):
                if f.name in crops and f.stat().st_size<=_PHOTO_MAX:
                    z.writestr(f.name,f.read_bytes())
                    saved.append(f.name)
        photos=[]
        if attach:
            for f in _photos():
                if f.stat().st_size<=_PHOTO_MAX:
                    z.write(f,f.name,compress_type=zipfile.ZIP_STORED)
                    photos.append(f.name)
        _index(z,events,set(photos+saved),attach)
        z.writestr('说明.txt', (
            f'羁绊手帐 {dc.VERSION} · 构建 {dc.BUILD}\n按时间查看 events 文件，每行一条记录。previous 为当日较早记录。\n'
            '任务标记仅用于本次周回排查。stage 表示方案阶段，run 表示最近处理的局号。\n'
            'trace 仅含模块、行号和函数名。请先核对内容再分享。\n'
            + f'含 {len(saved)} 张报错局部图。detailImage 对应同一任务，recent 是报错前页面和间隔毫秒。分享前请检查。\n'
            + (f'另附 {len(photos)} 张游戏画面，可能含玩家信息。解压后打开故障索引.html。' if attach else '未附完整截图。')).encode('utf-8-sig'))

    return dict(content=base64.b64encode(output.getvalue()).decode('ascii'))


def api(op, request):
    if op == 'diag-web':
        source = request.get('source')
        if source not in ('actions.js','app.js','engine.js','rewards.js','diagnostics.js','advanced.js','app-update.js',
                          'bootstrap.js','data-update.js','quests.js','scripts.js'):
            source = '页面'
        kind = request.get('kind')
        if kind not in ('TypeError','ReferenceError','SyntaxError','RangeError','Error','DOMException'):
            kind = '其它'
        coords = {}
        for name in ('line','column'):
            v = request.get(name)
            if type(v) is int and 0 < v < 10000000:
                coords[name] = v
        _write('页面异常', source=source, kind=kind, **coords)
        return {'ok':True}
    with _LOCK:
        _expire()
        if op == 'diag-set' and 'details' in request:
            flag=request['details']
            if type(flag) is not bool:raise ValueError('局部图设置无效。')
            marker=_dir()/'no-detail'
            if flag:marker.unlink(missing_ok=True)
            else:
                if not marker.exists():
                    with marker.open('xb') as stream:stream.write(b'1')
                for f in _files(_CROP):f.unlink(missing_ok=True)
        elif op == 'diag-set':
            flag = request.get('enabled')
            if type(flag) is not bool:
                raise ValueError('截图设置无效。')
            marker = _dir() / 'no-frame'
            if flag:marker.unlink(missing_ok=True)
            else:
                if not marker.exists():
                    with marker.open('xb') as f:f.write(b'1')
                _clear_frames()
        elif op == 'diag-export':
            return _export(request.get('attach') is True, request.get('image'),request.get('revision'))
        elif op != 'diag-info':
            raise ValueError('未知的诊断请求。')
        image = _latest()
        return dict(photos=len(_photos()),revision=_revision(),details=_details(), count=len(_files(_CROP)), enabled=_capture(), image=image.name if image else '', logs=bool(_files(_LOG)),
                    pictureBytes=sum(p.stat().st_size for p in _files(_IMAGE)), maxPictureBytes=_PICTURE_BYTES, maxPictures=_PICTURE_COUNT)
