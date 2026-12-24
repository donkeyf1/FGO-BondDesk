"""仅读取用户选中的登录结果文件，提取计算所需字段。"""
import base64
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from urllib.parse import unquote
from device import require

import deskcfg as dc
DATA=dc.STATE/'sync'
FIELDS={
    'userSvtCollection': 'svtId status friendship friendshipRank friendshipExceedCount maxLimitCount costumeIds',
    'userSvt': 'svtId status lv limitCount transformVal dispLimitCount2 dispLimitCount',
    'userSvtGrand': 'svtId',
    'userSvtStorage': 'svtId status'
}
mutex=threading.RLock()

def load(path, default=None):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default

def write(path, data):
    with mutex:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp=path.with_suffix('.tmp')
        with tmp.open('w', encoding='utf-8') as f:
            json.dump(data,f,ensure_ascii=False,separators=(',',':'))
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(path)

def capture_roots():
    """仅检查用户选中的目录及常见的 PaperMoon 国服结果目录，不跟随链接。"""
    base=dc.path('folder')
    if not dc.valid('folder',base):return []
    root=base.resolve()
    roots=[root]
    for parts in [('CN',),('results','CN'),('results',)]:
        current=root
        for name in parts:
            child=current/name
            if not child.is_dir() or child.is_symlink() or child.resolve().parent!=current:break
            current=child.resolve()
        else:
            if current not in roots:roots.append(current)
    return roots

def clean_capture(path):
    require(not path.is_symlink() and path.resolve().parent in capture_roots(), '登录数据路径异常。')
    stat=path.stat()
    require(10 < stat.st_size <= 48*1024*1024,'登录数据文件大小异常。')
    source=path.read_text('utf-8-sig').strip()
    if source[0] not in '[{':
        source=base64.urlsafe_b64decode(''.join(unquote(source).split())+'===')
    doc=json.loads(source)
    if isinstance(doc,list) and len(doc)==1:doc=doc[0]
    body=doc.get('cache',{}).get('replaced') or doc.get('mstData') or doc
    game=body.get('userGame') or [{}]
    rows=body['userSvtCollection']
    uid=str(game[0].get('userId') or rows[0]['userId'])
    require(uid.isdigit() and int(uid)>0 and all(str(r.get('userId',uid))==uid for r in rows),
            '登录数据的账号不唯一。')
    profile=hashlib.sha256(('CN-fgo-rotation-v1/'+uid).encode()).hexdigest()[:24]
    stamp=int(game[0].get('lasttime') or stat.st_mtime)
    require(1400000000<stamp<time.time()+600,'登录时间异常。')
    data={}
    for key,allowed in FIELDS.items():
        fields=allowed.split()
        data[key]=[{k:r[k] for k in fields if k in r} for r in body.get(key, [])]
    require(data['userSvt'] and any(str(r.get('friendship','')).isdecimal() for r in rows),
            '登录数据缺少从者或羁绊点数。')
    require(path.stat().st_size==stat.st_size and path.stat().st_mtime_ns==stat.st_mtime_ns,'文件正在写入。')
    return dict(stamp=stamp,profile=profile,data=data)

class Captures:
    def __init__(self):
        self.lock=threading.RLock()
        self.cache=None
        self.signature=None
    def files(self):
        registered={}
        try:
            for directory in capture_roots():
                for f in directory.iterdir():
                    if not f.name.lower().startswith('toplogin') or f.suffix.lower() not in ('.txt','.json'):continue
                    try:
                        if f.is_symlink() or not f.is_file() or f.resolve().parent!=directory:continue
                        stat=f.stat()
                    except FileNotFoundError:continue
                    uid=hashlib.sha256((str(f)+':'+str(stat.st_mtime_ns)+':'+str(stat.st_size)).encode('utf-8')).hexdigest()[:24]
                    registered[uid]=(stat.st_mtime_ns,uid,f)
        except OSError:raise RuntimeError('所选目录不可用，请检查访问权限。') from None
        return sorted(registered.values(),reverse=True)[:100]
    def index(self):
        return [dict(key=k,date=t//1000000000) for t,k,_ in self.files()]
    def latest(self,file=''):
        with self.lock:
            files=self.files()
            if not files:return None
            item=files[0] if not file else next((row for row in files if row[1]==file),None)
            require(item,'所选记录已经变化，请刷新列表。')
            stamp,k,path=item
            if self.signature!=(k,path):
                try:
                    require(time.time()-stamp/1000000000>=2,'文件尚未写完。')
                    fresh=clean_capture(path)
                except Exception:raise RuntimeError('文件尚未写完或不是有效的登录数据，已保留原账号。') from None
                self.cache=fresh
                self.signature=(k,path)
            return self.cache
    def summary(self,full=False,file=''):
        snap=self.latest(file)
        if not snap:return None
        result={k:snap[k] for k in ('profile','stamp')}
        result['verified']=confirmed(snap['profile'])
        if full:result['data']=snap['data']
        return result


def ledger(profile):
    require(len(profile)==24 and all(x in '0123456789abcdef' for x in profile),'请先同步本机登录数据。')
    return DATA/('梦火-'+profile+'.json')

def confirmed(profile):
    if not profile:return []
    return [v for v in load(ledger(profile),{}).values() if v['state']=='done']

def feed_record(profile,sid,level):
    return load(ledger(profile),{}).get(f'{sid}-{level}',{})

def record(profile,sid,level,state,plan,at):
    with mutex:
        path=ledger(profile)
        data=load(path,{})
        k=f'{sid}-{level}'
        old=data.get(k,{})
        if old.get('state')=='done':return
        if state=='sending':
            require(not old,'有一笔梦火尚未核实，不能重复使用。')
        data[k]=dict(id=int(sid),level=int(level),state=state,plan=plan,afterRun=at,stamp=int(time.time()))
        write(path,data)

