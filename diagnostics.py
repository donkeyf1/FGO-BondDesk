"""本机报错记录。只记录固定字段和脱敏提示，不保存原始请求、脚本或账号内容。"""
import base64
import datetime as dt
import functools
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

_LOCK = threading.RLock()
_THREAD = threading.local()
_MAX = 768 * 1024     # 每天最多两段，导出保留最近的 3 MiB
_EXPORT = 3 * 1024 * 1024
_PHOTO_MAX = 4 * 1024 * 1024
_LOG = re.compile(r'events-(\d{8})(?:-previous)?\.jsonl')
_CROP = re.compile(r'view-(\d{8})-\d{6}-[0-9a-f]{8}\.png')
_RECOVERY = re.compile(r'recovery-(\d{8})-\d{6}-[0-9a-f]{8}\.png')
_PHOTO = re.compile(r'game-(\d{8})-\d{6}-[0-9a-f]{8}\.png')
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


def _expire():
    cutoff = (dt.date.today() - dt.timedelta(days=6)).strftime('%Y%m%d')
    for pattern in (_LOG, _PHOTO, _CROP, _RECOVERY):
        for f in _files(pattern):
            if pattern.fullmatch(f.name)[1] < cutoff:
                f.unlink(missing_ok=True)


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
    entry = dict(time=now.isoformat(timespec='milliseconds'), version=dc.VERSION, event=event)
    state = getattr(_THREAD, 'task', None)
    if state:
        entry.update(state['labels'])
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
            _expire()
        elif not _plain(path):
            return
        elif path.stat().st_size + len(line) > _MAX:
            prev = path.with_name(path.stem + '-previous.jsonl')
            if prev.exists() and not _plain(prev):
                return
            path.replace(prev)
        with path.open('ab') as stream:
            stream.write(line)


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
                    steps=[(s['start'], s['end']) for s in bundle['steps']], page=None, frame=None)
        _THREAD.task = task
    _position(task, first)
    _write('任务开始', first=first, last=last, crownDialog=mode!='check' and bundle.get('_own_only',True),
           ownOnly=bool(bundle.get('_own_only',True)), early=bool(bundle.get('_end_on_cap')),
           manageEmbers=(bundle.get('_embers') or {}).get('mode') in ('store','sell','both','train'),
           trainingTargets=len(bundle.get('_training') or []),trainLimit=(bundle.get('_embers') or {}).get('trainLimit',0),
           stoneLimit=(bundle.get('_stone') or {}).get('limit',0),
           autoMaster=bundle.get('_auto_master',False), allowItems=bundle.get('_allow_items',False), **_environment())


_PHASES = frozenset(('启动核对', '编队脚本', '回关与助战', '调位与换人', '礼装调整', '保存编队',
                     '御主装备', '出击准备', '战斗与结算', '提前满绊', '梦火开放', '梦火前补刷',
                     '满仓处理', '支援恢复', '闪退恢复'))


@_guard
def phase(name):
    """固定的模块名只写入当前任务日志，不采集计划内容。"""
    task = getattr(_THREAD, 'task', None)
    if task and name in _PHASES and task['labels'].get('module') != name:
        task['labels']['module'] = name
        _write('步骤', message='进入模块 · ' + name)


@_guard
def message(msg):
    task = getattr(_THREAD, 'task', None)
    if not task:
        return
    m = re.match(r'(?:准备第|第)\s*(\d+)\s*(?:局|至)', str(msg))
    if m:
        _position(task, int(m[1]))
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
            if reply.get('device_running') is True and task.get('bbc',{}).get('assist')=='working':
                val['assist']='working'
        else:
            if reply.get('state') not in ('working','failed','done','idle'):return
            val=dict(task.get('bbc',{}),assist=reply['state'])
        changed=task.get('bbc')!=val
        task['bbc']=val
        if command=='get_status':task['bbcTime']=time.monotonic()
        if changed:_write('BBC状态',snapshot=val)
    elif command=='bond_ember_status' and isinstance(reply,dict):
        row={k:reply[k] for k in ('kind','state','stage','detail','batches','full','used','steps')
             if k in reply and re.fullmatch(r'[a-zA-Z0-9_]{1,48}',str(reply[k]))}
        if row!=task.get('bbcEmbers'):_write('BBC种火',snapshot=row)
        task['bbcEmbers']=row
    elif command in ('start_battle','stop_battle','bond_ember_start','bond_ember_stop','set_battle_type','set_run_times','bond_assist_select',
                     'bond_assist_stop','bond_ember_drag','bond_ember_prepare','bond_slots_bind','bond_slots_release',
                     'bond_script_bind','bond_script_release','bond_ap_off','popup_response'):
        _write('BBC指令',command=command,accepted=isinstance(reply,dict) and reply.get('success') is True)
    elif reply is None and command in ('get_status','bond_assist_status','get_settings','get_config'):
        _write('BBC通信异常',command=command)


@_guard
def stall(reason,seconds):
    task=getattr(_THREAD,'task',None)
    if not task:return
    now=time.monotonic()
    # Long static scenes should produce one case, not a folder full of duplicate captures.
    last=task.get('lastStall')
    if last and now-last[0]<90 and last[1]==task['labels'].get('run'):return
    task['lastStall']=(now,task['labels'].get('run'))
    _write('卡顿',message=_text(reason),seconds=int(seconds),frames=_frames(task) or [])


class BBCStallWatch:
    """BBC 执行期间只在本机记录静止画面。无网络、后台分析或操作入口。"""
    def __init__(self):
        self.key = self.ref = None
        self.next_sample = 0

    @_guard
    def observe(self, image, key, now, stage, delay):
        if getattr(image, 'shape', ()) != (720, 1280, 3):
            return
        if key != self.key:
            self.key, self.ref, self.next_sample = key, None, 0
        if now < self.next_sample:
            return
        self.next_sample = now + 1
        import cv2
        small = cv2.resize(image[65:680, 45:1235], (80, 44), interpolation=cv2.INTER_AREA)
        if self.ref is None or cv2.absdiff(small, self.ref).mean() > 12:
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
    if task['enabled'] or task['details']:
        task['frame'] = (image, page, time.monotonic())
    if task['enabled']:
        task['device']=device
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
def _detail_image(task):
    # 仅保存已可靠定位的游戏区域，不包含模拟器外框、助战名单、桌面或账号页。
    if not task.get('details') or not task.get('frame'):return
    a,page,ts=task['frame']
    if time.monotonic()-ts>30 or a.shape!=(720,1280,3):return
    import cv2,filters,navigation
    if card:=navigation.bond_card_action(a):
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
    allowed={'ready','available','started','connected','working','retry','errorCode','x','y',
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
    import hashlib
    return hashlib.sha256('|'.join(f.name for f in _photos()).encode()).hexdigest()


@_guard
def _frames(task):
    if not task or not task['enabled'] or not _capture():return []
    import cv2,hashlib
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
        ok,data=cv2.imencode('.png',a,[cv2.IMWRITE_PNG_COMPRESSION,2])
        if not ok or data.nbytes>_PHOTO_MAX:continue
        with _LOCK:
            if not _capture():return []
            name=time.strftime('game-%Y%m%d-%H%M%S-')+secrets.token_hex(4)+'.png'
            with (_dir()/name).open('xb') as stream:stream.write(data.tobytes())
        pic=dict(file=name,page=page or 'unknown',ageMs=round(1000*(now-ts)),capture=mode)
        if marks:pic['marks']=marks
        known[digest]=pic
        result.append(pic)
    return result


@_guard
def incident(title,a):
    import cv2
    with _LOCK:
        if not _capture():
            _write('异常恢复',message=_text(title),frames=[])
            return
        if a.shape!=(720,1280,3):return
        ok,data=cv2.imencode('.png',a)
        if not ok or data.nbytes>_PHOTO_MAX:return
        name=time.strftime('recovery-%Y%m%d-%H%M%S-')+secrets.token_hex(4)+'.png'
        with (_dir()/name).open('xb') as out:out.write(data.tobytes())
        recent=_frames(_THREAD.task) if getattr(_THREAD,'task',None) and _THREAD.task.get('pressed') else []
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
    if e.get('event')=='手帐操作':return _action_text(e)+' · '+str(e.get('source',''))
    if e.get('event')=='BBC状态':
        b=e.get('snapshot') or {}
        show=lambda k: {True:'是',False:'否'}.get(b.get(k),'未知')
        return (f"运行 {show('device_running')} · 就绪 {show('ready')} · 设备可用 {show('device_available')} · "
                f"剩余 {b.get('run_times','—')} 局 · 模式编号 {b.get('battle_type_index','—')} · "
                f"弹窗 {b.get('popup_queue_size','—')} · 选助战 {b.get('assist','—')}")
    if e.get('event')=='画面识别':return f"{e.get('page')} · {e.get('capture')} · {e.get('width')}×{e.get('height')}"
    if e.get('message'):return str(e['message'])
    return ' · '.join(str(k)+'='+str(v) for k,v in e.items() if k not in ('time','version','task','mode','run','stage','formation','stageEnd','event','frames','trace','bbcState'))


def _timeline(r):
    import html
    def esc(s):return html.escape(str(s))
    parts=[]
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
        if kind in ('步骤','诊断','画面识别','任务开始','异常恢复','卡顿','手帐操作','BBC状态','BBC种火','BBC指令','BBC通信异常'):
            before[key].append(e)
    def esc(s):return html.escape(str(s))
    body=['<meta charset="utf-8"><title>手帐故障索引</title><style>body{font:16px/1.6 system-ui;background:#f0f5f8;color:#17334b;max-width:1100px;margin:2em auto}section{padding:1em;margin:1em;background:white;border-radius:12px}img{display:block;width:100%}figure{display:inline-block;vertical-align:top;margin:6px;width:min(480px,96%)}figure a{position:relative;display:block}svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}figcaption,td{font-size:14px;overflow-wrap:anywhere}summary{cursor:pointer;color:#12695d;font-weight:bold;margin:10px 0}table{width:100%;border-collapse:collapse}td{border-bottom:1px solid #dce5ed;padding:6px}td:first-child,td:nth-child(2){white-space:nowrap}.now{background:#fff0d7;font-weight:bold}pre{white-space:pre-wrap;overflow-wrap:anywhere}b{color:#12695d}</style><h1>手帐故障索引</h1>请先解压整个 ZIP。最新事件在前，点击缩略图查看原图。卡顿和恢复记录不代表停机。圆圈标注手帐发起操作的位置，滑动终点为实心点。点击图片查看未标注原图。BBC 自身点击不在记录范围内。']
    for r in reversed(cases):
        head=' · '.join(str(r.get(k,'—')) for k in ('time','event','version','task'))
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
            f'羁绊手帐 {dc.VERSION}\n按时间查看 events 文件，每行一条记录。previous 为当日较早记录。\n'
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
        return dict(photos=len(_photos()),revision=_revision(),details=_details(), count=len(_files(_CROP)), enabled=_capture(), image=image.name if image else '', logs=bool(_files(_LOG)))
