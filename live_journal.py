"""测试器本地时间线与主程序只读观察，两个进程不共享任务状态。"""
from collections import deque
from contextlib import contextmanager
from pathlib import Path
import datetime as dt
import json
import re
import time

import cv2
import bridge
import diagnostics as diag
import live_inspect

ACTIONS={
    'watch':('跟踪手帐周回日志','读取当前手帐和 BBC 的状态变化。可与周回同时运行。点停止只结束观察。',False),
    'recent':('回看最近一次周回','按局号和模块查看手帐最近一次任务的最多 500 条事件，无需连接模拟器。',False),
    'monitor':('连续观察游戏画面','在 BBC 空闲时观察游戏。你可以手动切换页面，测试器每两秒识别一次并记录变化。',False),
    'sync_data':('检查账号同步与资源','只检查手帐选定目录中的最新国服记录，报告识别到的字段和数量，不修改进度。',False),
}
LOCAL={'watch','recent','sync_data'}

def page_name(p):
    return live_inspect.PAGES.get(p, '其他页面' if not p or p=='unknown' else str(p)[:30])

def _short(s):
    return str(s).replace('\r',' ').replace('\n',' ')[:500]

def describe(e):
    name=e.get('event')
    if name=='画面识别':
        return '画面 · '+page_name(e.get('page'))+' · '+str(e.get('capture',''))
    if name=='手帐操作':
        return '操作 · '+diag._action_text(e)+' · '+str(e.get('source',''))
    if name=='BBC种火':
        from bbc_embers import _STAGES, _NAMES
        s=e.get('snapshot') or {}
        return ('BBC · '+_NAMES.get(s.get('kind'),'种火')+' · '+_STAGES.get(s.get('stage'),'核对状态')
                +f" · 已操作 {s.get('steps',0)} 次 · 收到 {s.get('batches',0)} 批回执")
    if name=='BBC状态':
        return 'BBC · '+diag._brief(e)
    if name in ('BBC指令','BBC通信异常'):
        flag={True:'已接受',False:'未接受'}.get(e.get('accepted'),'未收到回应')
        return f"BBC · {e.get('command','')} · {flag}"
    if name=='诊断':
        area={'training':'强化','bbc':'BBC','support':'助战','filter':'筛选','preview':'礼装预览',
              'capacity':'库存','config':'配置'}.get(e.get('area'),'其他')
        fields={'ready':'就绪','available':'可用','started':'启动','connected':'连接','working':'执行',
                'retry':'重试','errorCode':'错误码','x':'X','y':'Y','rare':'稀有度','role':'职阶','offset':'偏移',
                'thumb':'滑块','expected':'预期','actual':'实际','score':'分数','matched':'匹配','mlb':'满破',
                'ocr':'文字复核','buttons':'按钮数','full':'已满','ownOnly':'自有','ap':'补给','restart':'重启',
                'compatible':'兼容','step':'步骤','candidates':'候选','current':'当前','kind':'类型'}
        parts=[f'{label} {e[key]}' for key,label in fields.items() if type(e.get(key)) in (bool,int,float)]
        return '诊断 · '+area+' · '+'，'.join(parts)
    if name=='任务开始':
        return f"任务开始 · 第 {e.get('first')}–{e.get('last')} 局 · 满仓处理 {e.get('manageEmbers')} · 提前满绊 {e.get('early')}"
    text=e.get('message') or e.get('reason') or ''
    if name in ('卡顿','报错','任务暂停','异常恢复','步骤','手动停止','任务结束','提示','接口错误'):
        snapshot=e.get('bbcState')
        extra=' · '+diag._brief(dict(event='BBC状态',snapshot=snapshot)) if isinstance(snapshot,dict) else ''
        return name+(' · '+diag._text(text) if text else '')+extra
    return _short(name or '事件')

class Trace:
    def __init__(self,log,show,evidence=None):
        self.log,self.show=log,show
        self.evidence=evidence
        self.index=0
        self.last=None
        self.previous=None
        self.last_shown=0
        self.last_status=None
        self.failed_capture=False

    def _record(self,method,*args):
        from live_connection import record
        record(self.evidence,self.log,method,*args)

    def capture_failed(self,attempts):
        self.failed_capture=True
        summary=[a.summary() for a in attempts]
        self._record('detail',dict(attempts=summary))
        prior=(f'最近成功取帧 #{self.index} 仅供对照。' if self.index else '尚未取得正式测试帧。')
        self._record('incident','取帧中断','此次未取得可用画面。'+prior+'，'.join(summary))

    def recognition_failed(self):
        self._record('incident','识别异常',f'取帧 #{self.index} 后页面分类中断。')

    @contextmanager
    def during(self):
        thread=diag._THREAD
        original=vars(thread).copy()
        # 不写入主程序的任务、截图或诊断目录。
        thread.listener=self.event
        thread.task=dict(enabled=False,details=False,labels={},steps=[],recent=[],buffer=[],page=None,frame=None)
        try:yield
        finally:
            vars(thread).clear()
            vars(thread).update(original)

    def event(self,e):
        if e['event']=='画面识别':return
        line=describe(e)
        if e['event']=='BBC状态':
            if self.last_status==line:return
            self.last_status=line
            s=e.get('snapshot') or {}
            status={}
            for key,label in [('ready','bbcReady'),('device_running','bbcRunning'),('device_available','bbcAvailable')]:
                if type(s.get(key)) is bool:status[label]=s[key]
            for key,label in [('popup_queue_size','popupCount'),('run_times','runTimes'),('battle_type_index','battleType')]:
                if type(s.get(key)) is int and 0<=s[key]<1000000:status[label]=s[key]
            if s.get('assist') in ('idle','working','failed','done'):status['assistState']=s['assist']
            if status:self._record('detail',status)
        if e['event'] in ('卡顿','报错','任务暂停','BBC通信异常'):
            self._record('incident',e['event'],line)
        self.log(line)

    def frame(self,frame,mode,elapsed):
        self.index+=1
        _,a,page=frame
        now=time.monotonic()
        self.failed_capture=False
        self.last=frame
        # 完整帧逐次交给记录器，与 UI 三秒节流及预览数量无关。
        self._record('frame',frame,self.index,mode,elapsed)
        self.log(f'取帧 #{self.index} · {page_name(page)} · {mode} · {a.shape[1]}×{a.shape[0]} · {elapsed*1000:.0f} ms')
        if self.index>1 and (page!=self.previous or now-self.last_shown>=3):
            self.show(frame)
            self.last_shown=now
        elif self.index==1:
            self.last_shown=now
        self.previous=page

    def before_input(self,args):
        self._record('input',self.index,args)
        if self.last is None:return
        pt=[int(v) for v in args[3:7]]
        _,a,page=self.last
        img=a.copy()
        start=tuple(pt[:2])
        end=tuple(pt[2:4]) if len(pt)==4 else start
        for width,c in ((7,(255,255,255)),(4,(65,62,235))):
            cv2.circle(img,start,24,c,width,cv2.LINE_AA)
            if start!=end:cv2.arrowedLine(img,start,end,c,width,cv2.LINE_AA,tipLength=.12)
        self.log('标注 · '+('滑动起止位置' if start!=end else '点击位置')+f' · 对应取帧 #{self.index}')
        # 标注副本与原始 PNG 不同，预览端必须重新编码以保留点击圈或滑动箭头。
        self.show((None,img,page))

def journal_files():
    root=diag.dc.USER/'diagnostics'
    if not root.is_dir() or root.is_symlink() or root.is_junction():return []
    def key(p):
        return (p.name[7:15],int('-previous' not in p.name))
    return sorted((p for p in root.iterdir() if diag._LOG.fullmatch(p.name) and diag._plain(p)),key=key)

class Tail:
    def __init__(self):
        self.offset={}
    def update(self):
        paths=journal_files()[-4:]
        current={}
        for path in paths:
            try:
                with path.open('rb') as stream:
                    import os
                    st=os.fstat(stream.fileno())
                    identity=(st.st_dev,st.st_ino) if st.st_ino else (path.name,st.st_ctime_ns)
                    offset=self.offset.get(identity,0)
                    stream.seek(offset if offset<=st.st_size else 0)
                    while stream.tell()<st.st_size:
                        pos=stream.tell()
                        raw=stream.readline()
                        if not raw.endswith(b'\n'):
                            stream.seek(pos)
                            break
                        try:
                            if len(raw)>100000:continue
                            event=json.loads(raw)
                        except (UnicodeError,ValueError):continue
                        if isinstance(event,dict) and isinstance(event.get('event'),str):yield event
                    current[identity]=stream.tell()
            except (OSError,ValueError):continue
        self.offset=current

def line(e):
    stamp=str(e.get('time',''))[11:23]
    stage=f" 第{e['stage']}段" if type(e.get('stage')) is int else ''
    run=f" 第{e['run']}局" if type(e.get('run')) is int else ''
    mod=e.get('module')
    module=' · '+mod if mod in diag._PHASES else ''
    return f'手帐 {stamp}{stage}{run}{module} · '+_short(describe(e))

def recent(events,count):
    latest=None
    buffer=deque(maxlen=count)
    for e in events:
        if not e.get('task'):continue
        if e.get('task')!=latest:
            latest=e['task']
            buffer.clear()
        buffer.append(e)
    return list(buffer)

def _sleep(cancel,secs):
    end=time.monotonic()+secs
    while not cancel() and end>time.monotonic():
        time.sleep(max(0,min(.12,end-time.monotonic())))

_RELATED={'报错','任务暂停','卡顿','异常恢复','接口错误','BBC通信异常'}

def replay(events,count):
    """面板只回看末尾，反馈记录额外关联最近任务中更早的故障。"""
    task=None
    past=[]
    end=deque()
    for event in events:
        if not event.get('task'):continue
        if event['task']!=task:
            task=event['task']
            past.clear()
            end.clear()
        if len(end)==count:
            older=end.popleft()
            if older.get('event') in _RELATED:past.append(older)
        end.append(event)
    return past,list(end)

def local(mode,log,cancel,evidence=None):
    if mode=='sync_data':
        import local_data
        files=local_data.Captures()
        total=len(files.files())
        log(f'同步 · 配置目录内可选登录记录 {total} 份（最多列出 100 份）')
        if not total:raise RuntimeError('未找到国服登录记录，请在手帐检查同步目录。')
        info=files.latest()
        stamp=dt.datetime.fromtimestamp(info['stamp']).strftime('%Y-%m-%d %H:%M')
        log('同步 · 最近记录 '+stamp+' · 账号一致性与文件完整性检查通过')
        data=info['data']
        log(f"同步 · 从者 {len(data['userSvt'])} 条，羁绊 {len(data['userSvtCollection'])} 条，冠位 {len(data['userSvtGrand'])} 条")
        resources=info.get('resources') or {}
        g=(resources.get('userGame') or [{}])[0]
        for key,name in [('lv','御主等级'),('actMax','AP 上限'),('stone','圣晶石')]:
            log('同步 · '+name+('字段可读' if type(g.get(key)) is int else '字段缺失'))
        log(f"同步 · 可读取 {len(resources.get('userItem',[]))} 种果实记录。未写入手帐。")
        return
    tail=Tail()
    once=mode=='recent'
    def include(event):
        if not evidence or event.get('event') not in _RELATED:return
        import live_watch
        from live_connection import record
        images,missing=(live_watch.collect(event) if evidence.picture_enabled else ([],0))
        record(evidence,log,'external',line(event),event['event'],images,missing)
    previous,rows=replay(tail.update(),500 if once else 18)
    if previous and evidence:
        for item in previous:
            if cancel():return
            include(item)
        log(f'反馈 · 另已关联最近任务中更早的 {len(previous)} 条异常记录。')
    if rows:
        log(f'回看 · 最近任务的 {len(rows)} 条记录')
        for e in rows:
            include(e)
            log(line(e))
    else:log('回看 · 本机近期没有手帐任务记录。')
    if once:return
    log('跟踪 · 正在等候新日志，每 3 秒只读查询 BBC 状态。不占用任务锁，仅关联手帐已有诊断画面。')
    prev=None
    check=heartbeat=0
    while not cancel():
        for e in tail.update():
            if e.get('task') or e.get('event') in ('报错','任务暂停','卡顿'):
                include(e)
                log(line(e))
        now=time.monotonic()
        if now>=check:
            try:
                state=bridge._request('get_status')
                settings=state.get('battle_settings') or {}
                snap={key:state.get(key) for key in ('ready','device_available','device_running','popup_queue_size')}
                snap.update({k:settings.get(k) for k in ('battle_type_index','run_times') if k in settings})
                status=describe(dict(event='BBC状态',snapshot=snap))
            except (RuntimeError,ValueError,OSError,AttributeError):
                status='BBC · 暂时未连接，继续等待手帐日志。'
            if status!=prev or now>=heartbeat:
                log(status)
                prev=status
                heartbeat=now+30
            check=now+3
        _sleep(cancel,.65)
    log('跟踪 · 已停止观察，未改变主程序和 BBC 运行状态。')

def monitor(dev,cfg,frame,log,cancel,show):
    last=None
    since=time.monotonic()
    beat=since
    while not cancel():
        now=time.monotonic()
        results=live_inspect.inspect_frame(frame,cfg,'page')
        if results!=last:
            log('识别 · '+' / '.join(results))
            last=results
            beat=since=now
        elif now-beat>=10:
            log(f'观察 · 页面分类保持 {now-since:.0f} 秒 · {results[0]}')
            beat=now
        _sleep(cancel,2)
        if cancel():break
        dev.guard()
        frame=dev.snap()
    log('观察 · 已结束，不写入周回统计。')


def evidence(events, job, seq, count):
    """建立显示中的截图序号与导出文件名的对应关系，不根据用户日志内容猜测文件名。"""
    result=[]
    for item in events:
        entry=dict(item)
        entry.pop('file',None)
        n=entry.get('image')
        if entry.get('task')==job and type(n) is int and seq-count<n<=seq:
            entry['file']=f'游戏画面-{n-seq+count:02}.png'
        result.append(entry)
    return result


def html_report(events,attach):
    import html
    from itertools import groupby
    def safe(x):return html.escape(str(x))
    page=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'; img-src 'self' file:">
<title>羁绊手帐 · 模块测试记录</title>
<style>
body{background:#edf4f5;color:#193342;margin:3% auto;max-width:1120px;padding:0 14px;font:15px/1.6 "Microsoft YaHei UI",sans-serif}
h1{font-size:24px;color:#115c55;margin:8px 0}p{color:#536d79}
details{background:white;margin:14px 0;border-radius:12px;overflow:hidden}
summary{background:#115c55;color:white;padding:12px 15px;cursor:pointer;font-weight:600}
article{display:grid;grid-template-columns:180px 1fr;gap:10px;border-bottom:1px solid #e8eeee;padding:9px 15px;overflow-wrap:anywhere;white-space:pre-wrap}
time{font-size:13px;color:#546d79;font-variant-numeric:tabular-nums}
img{display:block;margin:8px 0 0;max-width:100%;max-height:400px;border-radius:7px}
.error{background:#fff3f0;color:#9c341f}.action{color:#934100}.device{color:#1b5792}.good{color:#115c55;font-weight:600}.frame{color:#536d79}
@media(max-width:660px){article{display:block}time{display:block}}
</style><body><h1>羁绊手帐 · 模块测试记录</h1>''']
    page.append('<p>donkey　·　'+str(len(events))+' 条记录　·　各项计时从任务开始算起。点击标题可收起。'+
                ('点击图片可看原图。' if attach else '本次未附游戏画面。')+'</p>')
    for job,group in groupby(events,key=lambda x:x.get('task')):
        rows=list(group)
        first=rows[0]
        page.append(f'<details open><summary>{safe(first.get("module","测试"))}　·　{safe(first.get("time","")[:10])}　·　{len(rows)} 条</summary>')
        for e in rows:
            tag=safe(e.get('style',''))
            ts=safe(e.get('time','')[11:])
            elapsed=e.get('elapsedMs',0)/1000
            pic=e.get('file','')
            img=''
            if attach and re.fullmatch(r'游戏画面-[0-9]{2}\.png',pic):
                img=f'<a href="{pic}"><img loading="lazy" alt="{pic}" src="{pic}"></a>'
            page.append(f'<article class="{tag}"><time>{ts}　+{elapsed:.2f}s</time><div>{safe(e.get("message",""))}{img}</div></article>')
        page.append('</details>')
    return ''.join(page)+'</body></html>'
