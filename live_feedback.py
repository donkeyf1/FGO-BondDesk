"""独立测试器的本机反馈记录。取帧和日志先写入每个窗口的独立目录，预览只保留小队列。"""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import tempfile
import threading
import time
import uuid
import zipfile

import cv2
import numpy as np
import deskcfg
import live_report

_SESSION=re.compile(r'\d{8}-\d{6}-[0-9a-f]{10}')
_PIC=re.compile(r'frames/([0-9a-f]{64})\.png')
_FIELDS=set(('mode active src dst targetId targetCE start end support bbcVersion bbcReady bbcAvailable '
             'bbcRunning bbcCompatible assistReady ocr resources adb snapshot operate sameDevice foreground '
             'capture master addFriend fullFriendshipStop runTimes battleType popupCount assistState').split())
_LIMIT=12*1024*1024
_NO_SPACE=512*1024*1024
_PNG=b'\x89PNG\r\n\x1a\n'
_FAILURE=re.compile('失败|异常|超时|无法|未能|已暂停|已中断|未通过|卡顿|卡住|不匹配|不一致|未识别|未找到|重试|未命中|未定位|报错|出错|ERROR|FAIL')
_PROTECT=re.compile(r'(?i)(?:\bsk-[\w\-]{5,}|\bBearer\s+\S+|(?:api[ _-]?key|token|cookie|secret|session|password|authorization|uid|userId|profile|用户名|密码|密钥|令牌|账号|好友码)[\s:=："\'=]+[^，。\n]+|(?:https?://|[A-Z]:[\\/]|\\\\|/(?:home|users|tmp)/)[^\n，。]*|[a-z0-9_+=/\-]{24,}|\d{9,}|[\w.]+@[\w.-]+\.\w+)')
_STYLE={'good','action','frame','device','error',''}
_MISSING='现场没有可用游戏画面。请查看对应连接、截图和错误信息。'


def clean(value,n=1800):
    if not isinstance(value,(str,float,int,bool)):return ''
    text=str(value)[:n*2]
    if any(x in text for x in ('userSvt','servant_0_name','round1_turn','cacheData','toplogin','"sealed"')):
        return '[已隐藏原始配置或登录数据]'
    return _PROTECT.sub('[已隐藏]',text).replace('\x00','')[:n]


def _detail(data):
    if type(data) is not dict:return {}
    result={}
    for k in _FIELDS:
        v=data.get(k)
        if type(v) in (bool,int):result[k]=v
        elif type(v) is str:result[k]=clean(v,100)
    if type(data.get('team')) is list:
        result['team']=[{k:(v if k=='id' and type(v) is int else clean(v,90)) for k,v in row.items()
                         if k in ('id','name','ce','grand')} for row in data['team'][:6] if type(row) is dict]
    if type(data.get('attempts')) is list:result['attempts']=[clean(s,150) for s in data['attempts'][:12]]
    return result


def _stamp():
    return dt.datetime.now().isoformat(timespec='milliseconds')


def _root():
    base=deskcfg.USER/'tester'
    root=base/'feedback'
    for p in (base,root):
        if p.is_symlink() or p.is_junction():raise ValueError('反馈目录不可用。')
    return root


def _dir(path):
    return path.is_dir() and not path.is_symlink() and not path.is_junction()


def _file(path):
    return not path.is_symlink() and path.is_file() and path.stat().st_nlink==1


def _folder(session):
    if not _SESSION.fullmatch(session):raise ValueError('测试记录编号无效。')
    path=_root()/session
    if not _dir(path) or not _file(path/'events.jsonl'):raise ValueError('测试记录目录不可用。')
    return path


def sessions():
    root=_root()
    if not _dir(root):return []
    names=[]
    for p in root.iterdir():
        try:
            if _SESSION.fullmatch(p.name) and _dir(p) and _file(p/'events.jsonl'):names.append(p.name)
        except OSError:continue
    return sorted(names,reverse=True)

def last_module(key):
    with (_folder(key)/'events.jsonl').open('rb') as stream:
        stream.seek(max(0,os.fstat(stream.fileno()).st_size-32768))
        for raw in reversed(stream.readlines()):
            try:row=json.loads(raw)
            except (ValueError,RecursionError):continue
            if type(row) is dict and type(row.get('module')) is str:
                return clean(row['module'],22)
    return '历史记录'


def _png(blob):
    if not isinstance(blob,bytes) or not 40<len(blob)<=_LIMIT or not blob.startswith(_PNG):return False
    if blob[12:16]!=b'IHDR' or not blob.endswith(b'IEND\xaeB\x60\x82'):return False
    width,height=struct.unpack('>II',blob[16:24])
    return 0<width<=4096 and 0<height<=4096 and width*height<=8500000


def _build():
    files=[Path(sys.executable)] if getattr(sys,'frozen',False) else sorted(Path(__file__).parent.glob('live_*.py'))
    digest=hashlib.sha256()
    try:
        for f in files:
            with f.open('rb') as stream:
                for chunk in iter(lambda:stream.read(1<<20),b''):digest.update(chunk)
        return digest.hexdigest()[:16]
    except OSError:return '未知'


def _kind(line):
    if line.startswith(('用例 · ','分组 ','手帐 ','回看 · ','取帧 #','标注 · ','准备 · ','确认 · ','诊断 · ')):return ''
    if line.startswith('观察 · 页面分类保持'):return '页面停留'
    if '超时' in line:return '等待超时'
    if _FAILURE.search(line):return '异常线索'
    return ''


class Archive:
    """一个测试器窗口一份时间线。故障写盘不依赖 Tk 是否正在刷新。"""
    def __init__(self,warn=None):
        self.warn=warn or (lambda _:None)
        self.session=dt.datetime.now().strftime('%Y%m%d-%H%M%S-')+uuid.uuid4().hex[:10]
        self.lock=threading.RLock()
        self.job=0
        self.module='实机模块测试器'
        self.mode=''
        self.started=time.monotonic()
        self.last_event=self.started
        self.running=self.waiting=False
        self.seq=self.issues=self.lost=0
        self.last_file=self.last_preview=''
        self.last_index=None
        self.warned=set()
        self.picture_enabled=True
        self.ready=False
        self.folder=None
        self.recent_incident=None
        self.storage_check=0
        self.no_space=False
        self.keep=[]
        try:
            self.folder=_root()/self.session
            self.folder.mkdir(parents=True)
            (self.folder/'frames').mkdir()
            (self.folder/'events.jsonl').touch(exist_ok=False)
            self.ready=True
            self._append(f'羁绊手帐测试器 {deskcfg.VERSION} · 构建 {_build()} · {sys.platform} · Python {sys.version.split()[0]}','good')
        except (OSError,ValueError):
            self._problem('反馈目录不可写，暂用内存保留文字记录，未保存游戏画面。')

    def _problem(self,msg):
        if msg not in self.warned:
            self.warned.add(msg)
            self.warn(msg)

    def _append(self,msg,style='',**extra):
        self.seq+=1
        now=time.monotonic()
        e=dict(time=_stamp(),seq=self.seq,task=self.job,module=clean(self.module,100),
               elapsedMs=max(0,round((now-self.started)*1000)),style=style,message=clean(msg,4000),**extra)
        if self.ready:
            try:
                dest=self.folder/'events.jsonl'
                if not _dir(self.folder) or not _file(dest):raise OSError()
                with dest.open('a',encoding='utf-8') as f:
                    f.write(json.dumps(e,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')
                return
            except (OSError,ValueError):
                self._problem('反馈记录写入失败，部分记录仅在本次窗口可用，请及时导出。')
        self.keep.append(e)

    def interface(self,msg,failed=False):
        """界面输入问题单列，不能误挂到上一次游戏任务的截图。"""
        with self.lock:
            if failed:self.issues+=1
            self._append(msg,'error' if failed else 'good',interface=True,
                         **({'incident':'界面错误'} if failed else {}))

    def begin(self,job,module,mode='',pictures=True):
        with self.lock:
            self.module,self.job,self.mode=module,job,mode
            self.started=self.last_event=self.stationary=time.monotonic()
            self.picture_enabled=pictures
            self.running=True
            self.waiting=self.quiet=self.stalled=False
            self.last_file=self.last_preview=''
            self.last_index=self.thumb=self.page=self.recent_incident=None
            self.last_pixels=None
            self._append('开始 · '+module+('' if pictures else ' · 已关闭本项截图留存'),'good',phase='begin',mode=clean(mode,50))

    def detail(self,data):
        values=_detail(data)
        if values:
            with self.lock:
                self._append('测试参数 · '+'　'.join(k+' '+str(v) for k,v in values.items()),'device',details=values)

    def _image(self,png):
        if not self.picture_enabled:return ''
        try:
            if not self.ready or not _png(png):raise ValueError()
            now=time.monotonic()
            if now>=self.storage_check:
                self.no_space=shutil.disk_usage(self.folder).free<_NO_SPACE
                self.storage_check=now+2
            if self.no_space:raise OSError()
            key=hashlib.sha256(png).hexdigest()
            rel=f'frames/{key}.png'
            path=self.folder/rel
            if not _dir(self.folder) or not _dir(path.parent):raise OSError()
            if not path.exists():
                with path.open('xb') as f:f.write(png)
            elif not _file(path) or path.stat().st_size!=len(png):raise OSError()
            return rel
        except (OSError,ValueError):
            self.lost+=1
            self._problem('未能保存部分截图，请检查反馈目录权限和磁盘空间。低于 512 MB 时暂停写图。')
            return ''

    def _pic_event(self,title,png,**extra):
        if not self.picture_enabled:return ''
        file=self._image(png)
        if file:extra['file']=file
        else:extra['missing']=1
        self._append(title,'frame',**extra)
        return file

    def frame(self,frame_tuple,frame_index,mode,elapsed):
        raw,a,page=frame_tuple
        try:
            if self.picture_enabled and not _png(raw):
                raw=cv2.imencode('.png',a,[cv2.IMWRITE_PNG_COMPRESSION,2])[1].tobytes()
            thumb=cv2.resize(a,(80,45),interpolation=cv2.INTER_AREA)
        except (cv2.error,ValueError,AttributeError,TypeError):
            raw=thumb=None
        with self.lock:
            now=time.monotonic()
            self.last_event=now
            self.quiet=False
            if self.thumb is None or thumb is None or page!=self.page or cv2.absdiff(thumb,self.thumb).mean()>7:
                self.stationary=now
                self.stalled=False
                self.thumb,self.page=thumb,page
            self.last_index=frame_index
            self.last_preview=''
            self.last_pixels=a if self.picture_enabled else None
            self.last_file=self._image(raw)
            extra={'file':self.last_file} if self.last_file else ({'missing':1} if self.picture_enabled else {})
            self._append(f'原始取帧 #{frame_index} · {page or "未分类"} · {mode} · {elapsed*1000:.0f} ms',
                         'frame',frame=frame_index,**extra)
            if not self.waiting and not self.stalled and now-self.stationary>=12:
                self.stalled=True
                self.incident('页面停留','画面持续 12 秒无明显变化，请结合操作时间线判断是否卡住。')

    def preview(self,png):
        with self.lock:
            ref=(self.last_index,self.last_file)
            if not self.picture_enabled:return ref
            if self.last_file and _png(png):
                if self.last_file=='frames/'+hashlib.sha256(png).hexdigest()+'.png':return ref
                try:
                    if self.last_pixels is not None and np.array_equal(
                            self.last_pixels,cv2.imdecode(np.frombuffer(png,np.uint8),cv2.IMREAD_COLOR)):return ref
                except cv2.error:pass
            self.last_preview=self._pic_event('模块预览或识别标注',png,frame=self.last_index)
            if self.last_index is None and not self.last_file:self.last_file=self.last_preview
            return self.last_index,self.last_preview

    def input(self,frame_index,args):
        with self.lock:
            params=[int(v) for v in args[3:8]]
            cmd='滑动' if args[2]=='swipe' else '点击'
            self._append(f'操作前 · 取帧 #{frame_index} · {cmd} '+', '.join(map(str,params)),
                         'action',frame=frame_index,coordinates=params,**({'file':self.last_file} if self.last_file else {}))

    def incident(self,kind,message,ref=None):
        with self.lock:
            if not self.job:return
            index,file=ref if ref is not None else (self.last_index,self.last_file)
            key=(kind,message,index,file)
            if key==self.recent_incident and kind not in ('手动标记','执行错误'):return
            self.recent_incident=key
            self.issues+=1
            extra=dict(incident=clean(kind,40))
            if file:extra['file']=file
            if index is not None:extra['frame']=index
            if ref is None and self.last_preview and self.last_preview!=file:extra['preview']=self.last_preview
            if not file:
                message+=' · '+(_MISSING if self.picture_enabled else '本次已关闭画面留存。')
            self._append(message,'error',**extra)

    def log(self,msg):
        with self.lock:
            self.last_event=time.monotonic()
            self.quiet=False
            msg=str(msg)
            kind=_kind(msg) if not self.mode.startswith('offline_') else ''
            if kind:
                self.incident(kind,msg)
                return
            tag=('action' if msg.startswith(('标注','操作','确认')) else 'frame' if msg.startswith('取帧')
                 else 'device' if 'BBC' in msg else '')
            self._append(msg,tag)

    def external(self,text,kind,images,missing=0):
        with self.lock:
            self.last_file=self.last_preview=''
            self.last_index=None
            self.last_pixels=None
            for label,png in images:
                rel=self._pic_event(label,png)
                if rel:self.last_file=rel
            if missing:
                self._append(f'手帐有 {missing} 张关联图片未能读取。','error',missing=missing)
            if kind:self.incident(kind,text)
            else:self._append(text)
            # 关联图仅说明该条手帐事件。后续停止或人工标记没有实时取帧。
            self.last_file=''

    def pause(self,value):
        with self.lock:
            self.waiting=value
            self.last_event=self.stationary=time.monotonic()
            self.quiet=False

    def tick(self):
        if self.running and not self.waiting and not self.quiet and self.mode not in ('watch','recent','sync_data') and not self.mode.startswith('offline_'):
            with self.lock:
                if time.monotonic()-self.last_event>=15 and self.running and not self.waiting:
                    self.quiet=True
                    self.incident('等待超时','连续 15 秒未收到进度更新，已标记最近一次取帧，测试仍在运行。')

    def finish(self,result,failed=False,stopped=False):
        with self.lock:
            self.running=False
            if failed:self.incident('执行错误',result)
            elif stopped:self.incident('手动停止',result)
            self._append(result,'error' if failed else 'good',phase='end',outcome='error' if failed else 'stopped' if stopped else 'done')

    def export(self,dest,session,attach=True):
        with self.lock:
            current=session==self.session
            folder=None if current and not self.ready else _folder(session)
            rows=_read_rows(folder) if folder else []
            if current and self.keep:
                rows.extend((_copy(e) for e in self.keep))
                rows.sort(key=lambda r:r['seq'])
            running=current and self.running
        return _pack(dest,folder,rows,attach,running)


def _copy(row):
    result={k:clean(row.get(k),limit) for k,limit in
            [('message',4000),('module',100),('time',30),('mode',50),('incident',40)] if k in row}
    for k in ('seq','elapsedMs','task','missing','frame'):
        if type(row.get(k)) is int and row[k]>=0:result[k]=row[k]
    for k in ('file','preview'):
        if type(row.get(k)) is str and _PIC.fullmatch(row[k]):result[k]=row[k]
    if 'file' in row and 'file' not in result:result['missing']=1
    result['style']=row.get('style') if type(row.get('style')) is str and row['style'] in _STYLE else ''
    if row.get('phase') in ('begin','end'):result['phase']=row['phase']
    if row.get('outcome') in ('error','done','stopped'):result['outcome']=row['outcome']
    if 'details' in row:result['details']=_detail(row['details'])
    points=row.get('coordinates')
    if type(points) is list and len(points) in (2,5) and all(type(x) is int for x in points):result['coordinates']=points
    if row.get('interface') is True:
        result.update(task=0,module='测试器界面')
    return result


def _read_rows(folder):
    items=[]
    damaged=0
    with (folder/'events.jsonl').open('rb') as f:
        end=os.fstat(f.fileno()).st_size
        while f.tell()<end:
            raw=f.readline()
            try:
                if len(raw)>100000:raise ValueError()
                obj=json.loads(raw)
                if type(obj) is not dict or type(obj.get('task')) is not int or type(obj.get('seq')) is not int:
                    raise ValueError()
                items.append(_copy(obj))
            except (ValueError,TypeError,RecursionError):damaged+=1
    if damaged:
        items.append(dict(seq=len(items)+1,task=0,module='记录检查',style='error',
                          incident='日志不完整',message=f'{damaged} 行日志不完整，其余已保留。'))
    return items


def _attachment(folder,key):
    match=_PIC.fullmatch(key)
    if not match or folder is None:return
    path=folder/key
    try:
        if not _dir(path.parent) or not _file(path) or path.stat().st_size>_LIMIT:return
        data=path.read_bytes()
        if _png(data) and hashlib.sha256(data).hexdigest()==match[1]:return data
    except OSError:pass


def _pack(dest,folder,rows,attach,running):
    if not rows:raise ValueError('所选窗口没有可用记录。')
    last=next((e for e in reversed(rows) if e.get('task')),None)
    if last and not running and not any(e.get('phase')=='end' and e['task']==last['task'] for e in reversed(rows)):
        last_file=next((e['file'] for e in reversed(rows) if e['task']==last['task'] and e.get('file')),None)
        event={k:last[k] for k in ('module','task','time','elapsedMs') if k in last}
        event.update(seq=last['seq']+1,incident='缺少结束记录',style='error',
                     message='本次测试未写入结束记录，可能仍在运行或已意外中断。已保留最后一次记录。')
        if last_file:event['file']=last_file
        rows.append(event)
    dest=Path(dest)
    if dest.suffix.lower()!='.zip':raise ValueError('请选择 ZIP 文件。')
    with tempfile.NamedTemporaryFile(delete=False,dir=dest.parent,prefix='.bd-export-',suffix='.tmp') as f:
        tmp=Path(f.name)
    saved,absent=set(),set()
    try:
        with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=3,allowZip64=True) as z:
            for e in rows:
                for k in ('file','preview'):
                    rel=e.get(k)
                    if not rel:continue
                    if not attach:
                        del e[k]
                        continue
                    if rel not in saved and rel not in absent:
                        png=_attachment(folder,rel)
                        if png:
                            z.writestr(rel,png,compress_type=zipfile.ZIP_STORED)
                            saved.add(rel)
                        else:absent.add(rel)
                    if rel in absent:
                        del e[k]
                        if k=='file':
                            e['missing']=1
                            e.setdefault('incident','图片缺失')
            def jsonl(lines):
                return ''.join(json.dumps(e,ensure_ascii=False,separators=(',',':'))+'\n' for e in lines)
            issues=[e for e in rows if e.get('incident') or e.get('missing')]
            lines=[f"{e.get('time','')}  #{e['task']}  {e.get('module','')}  +{e.get('elapsedMs',0)/1000:.2f}s  "
                   +('【'+e['incident']+'】' if e.get('incident') else '')+e.get('message','')
                   +('  '+e['file'] if e.get('file') else '') for e in rows]
            z.writestr('实机测试记录.txt',('\n'.join(lines)+'\n').encode('utf-8-sig'))
            z.writestr('操作时间线.jsonl',jsonl(rows))
            z.writestr('异常索引.jsonl',jsonl(issues))
            z.writestr('打开测试报告.html',live_report.render(rows,attach,deskcfg.VERSION))
            z.writestr('反馈说明.txt',('请完整解压，在本地打开「打开测试报告.html」。\n'
                       f'收录 {len(rows)} 条记录，异常线索和人工标记 {len(issues)} 条，{len(saved)} 张不同图片。\n'
                       '同图只保存一份。时间线按窗口和测试项目记录，seq 为事件序号，frame 为单项测试的取帧序号。\n'
                       '异常线索包含已恢复的重试、页面停留和手动停止，不能仅凭标记断定故障。\n'
                       '画面来自测试器取帧和手帐已有诊断。BBC 内部动作及未采到的画面不能还原。\n'
                       +('导出时仍在运行，只包含导出前记录。\n' if running else '')
                       +('包内可能含游戏昵称、头像和道具信息，分享前请先检查。' if attach else '本次未附游戏画面。')).encode('utf-8-sig'))
        tmp.replace(dest)
    finally:tmp.unlink(missing_ok=True)
    return len(issues),len(saved),sum(e.get('missing',0) for e in rows)
