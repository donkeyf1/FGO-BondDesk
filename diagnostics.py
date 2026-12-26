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
_PHOTO = re.compile(r'game-(\d{8})-\d{6}-[0-9a-f]{8}\.png')
_ACTIONS = set('prepare run state pause settings install install-state cancel-install diagnose choose '
               'ensure-bbc launch-bbc detect-device read-slots folder-files folder-state receipts '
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
    return _plain(_dir() / 'keep-frame')


def _clear_frames():
    for f in _files(_PHOTO):
        f.unlink(missing_ok=True)


def _expire():
    cutoff = (dt.date.today() - dt.timedelta(days=6)).strftime('%Y%m%d')
    for pattern in (_LOG, _PHOTO, _CROP):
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
    entry.update(values)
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
        task = dict(enabled=_capture(), details=_details(), recent=[], labels=dict(task=secrets.token_hex(4), mode=mode),
                    formations={lo:v[0] for lo,v in bundle.get('_bindings',{}).items() if type(v[0]) is int},
                    steps=[(s['start'], s['end']) for s in bundle['steps']], page=None, frame=None)
        _THREAD.task = task
    _position(task, first)
    _write('任务开始', first=first, last=last, crownDialog=mode!='check' and bundle.get('_own_only',True),
           ownOnly=bool(bundle.get('_own_only',True)), early=bool(bundle.get('_end_on_cap')),
           manageEmbers=(bundle.get('_embers') or {}).get('mode') in ('store','sell','both'),
           autoMaster=bundle.get('_auto_master',False), allowItems=bundle.get('_allow_items',False), **_environment())


@_guard
def message(msg):
    task = getattr(_THREAD, 'task', None)
    if not task:
        return
    m = re.match(r'(?:准备第|第)\s*(\d+)\s*(?:局|至)', str(msg))
    if m:
        _position(task, int(m[1]))
    _write('步骤', message=_text(msg))


@_guard
def recognition(image, page, mode):
    # 只复用运行中的取帧，不额外启动或查询设备。只在报错时保留可识别的界面局部。
    task = getattr(_THREAD, 'task', None)
    if not task:
        return
    current = (page or 'unknown', mode)
    if task['enabled'] or task['details']:
        task['frame'] = (image, page, time.monotonic())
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
        for old in _files(_CROP)[:-6]:old.unlink(missing_ok=True)
        return name


@_guard
def detail(area,**values):
    if area not in ('bbc','support','filter','preview','capacity','config'):return
    allowed={'ready','available','started','connected','working','retry','errorCode','x','y',
             'rare','role','offset','thumb','expected','actual','score','matched','mlb','ocr','buttons','full',
             'ownOnly','ap','restart','compatible','step','candidates','current','kind'}
    clean={k:v for k,v in values.items() if k in allowed and type(v) in (bool,int,float) and abs(v)<10000000}
    _write('诊断',area=area,**clean)


def _save_frame(task):
    if not task.get('frame'):
        return None
    a, page, ts = task['frame']
    if time.monotonic() - ts > 30 or a.shape != (720, 1280, 3):
        return None
    if not page:
        # 未识别为编队页时，只接受已识别的筛选窗口、战斗或结算画面，避免保存其他应用。
        import filters, resultvision
        if not filters.sv_dialog(a) and resultvision.detect_frame(a).get('kind') not in ('battle','loot','victory','repeat','support_lost','defeat'):
            return None
    import cv2
    ok, image = cv2.imencode('.png', a)
    if not ok or image.nbytes > _PHOTO_MAX:
        return None
    with _LOCK:
        if not _capture():
            return None
        _clear_frames()
        name = time.strftime('game-%Y%m%d-%H%M%S-') + secrets.token_hex(4) + '.png'
        with (_dir() / name).open('xb') as stream:
            stream.write(image.tobytes())
        return name


@_guard
def error(op, exc):
    operation = op if isinstance(op, str) and op in _ACTIONS else '本机接口'
    reason = _text(exc) if type(exc) in (RuntimeError, ValueError) else type(exc).__name__
    fields = _environment()
    task=getattr(_THREAD,'task',None)
    if task:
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
        image = None
        if failure and paused and not cancelled and task['enabled']:
            try:
                image = _save_frame(task)
            except Exception:
                pass
        _write('手动停止' if cancelled else '任务暂停' if paused else '任务结束', screenshot=bool(image), detailImage=crop)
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
    images = _files(_PHOTO)
    return images[-1] if images else None


def _export(attach, expected):
    # 只打包由本模块生成的文件，不递归遍历资料、配置或用户指定目录。
    output = io.BytesIO()
    logs = sorted(_files(_LOG), key=lambda p:p.stat().st_mtime_ns, reverse=True)
    if not logs:
        raise ValueError('还没有报错或周回记录。')
    image = None
    if attach:
        image = _latest()
        if not _capture() or not image or expected != image.name or image.stat().st_size > _PHOTO_MAX:
            raise ValueError('最近截图已变化，请重新核对后勾选。')
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        total = 0
        crops=set()
        for item in logs:
            size = item.stat().st_size
            if size > _MAX or size + total > _EXPORT:
                break
            payload=item.read_bytes()
            crops.update(x.decode('ascii') for x in re.findall(rb'"detailImage"\s*:\s*"(view-\d{8}-\d{6}-[0-9a-f]{8}\.png)"',payload))
            z.writestr(item.name, payload)
            total += size
        if not total:
            raise ValueError('没有可导出的运行记录。')
        saved=[]
        if _details():
            for f in _files(_CROP)[-6:]:
                if f.name in crops and f.stat().st_size<=_PHOTO_MAX:
                    z.writestr(f.name,f.read_bytes())
                    saved.append(f.name)
        z.writestr('说明.txt', (
            f'羁绊手帐 {dc.VERSION}\n按时间查看 events 文件，每行一条记录。previous 为当日较早记录。\n'
            '任务标记仅用于本次周回排查。stage 表示方案阶段，run 表示最近处理的局号。\n'
            'trace 仅含模块、行号和函数名。请先核对内容再分享。\n'
            + f'含 {len(saved)} 张报错局部图。detailImage 对应同一任务，recent 是报错前页面和间隔毫秒。分享前请检查。\n'
            + ('另附最近一张游戏截图，画面可能含玩家信息。' if attach else '未附完整截图。')).encode('utf-8-sig'))
        if image:
            z.writestr(image.name, image.read_bytes())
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
            marker = _dir() / 'keep-frame'
            if flag and not _capture():
                with marker.open('xb') as f:
                    f.write(b'1')
            elif not flag:
                marker.unlink(missing_ok=True)
                _clear_frames()
        elif op == 'diag-export':
            return _export(request.get('attach') is True, request.get('image'))
        elif op != 'diag-info':
            raise ValueError('未知的诊断请求。')
        image = _latest()
        return dict(details=_details(), count=len(_files(_CROP)), enabled=_capture(), image=image.name if image else '', logs=bool(_files(_LOG)))
