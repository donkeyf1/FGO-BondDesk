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
    'userSvt': 'svtId status lv limitCount exceedCount transformVal dispLimitCount2 dispLimitCount',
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

def resource_fields(body,uid):
    # 只转发可识别的数值，不向浏览器传送登录凭据、用户 ID 或其他道具。
    def number(v):
        if type(v) is int and 0<=v<=999999999:return v
        if type(v) is str and v.isascii() and v.isdigit() and len(v)<=9:return int(v)
    games=body.get('userGame')
    if not isinstance(games,list) or len(games)!=1 or not isinstance(games[0],dict):return {}
    if str(games[0].get('userId',uid))!=uid:return {}
    g=games[0]
    game={k:number(g[k]) for k in ('lv','actMax','stone','freeStone','chargeStone') if k in g}
    # 国服登录结果给的是自然回满时刻（Unix 秒），不是当前 AP。
    when=g.get('actRecoverAt')
    if type(when) is str and len(when)==10 and when.isascii() and when.isdigit():when=int(when)
    if type(when) is int and 1400000000<when<4102444800:game['actRecoverAt']=when
    items=body.get('userItem')
    resources=[]
    if isinstance(items,list):
        for row in items:
            if not isinstance(row,dict) or str(row.get('userId',uid))!=uid:continue
            item=number(row.get('itemId'))
            # 1000 为普通梦火，1001 大梦火不计入此次开放。
            if item in (100,101,102,104,1000):
                resources.append(dict(itemId=item,num=number(row.get('num'))))
    return dict(userGame=[game],userItem=resources)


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
    return dict(stamp=stamp,profile=profile,data=data,resources=resource_fields(body,uid))

class Captures:
    def __init__(self):
        self.lock=threading.RLock()
        self.cache=None
        self.signature=None
        # 仅缓存文件指纹对应的账号摘要和登录时间，不在内存中囤积整批抓包。
        self.metadata={}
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
    def _inventory(self):
        files=self.files()
        self.metadata={k:self.metadata[k] for _,k,_ in files if k in self.metadata}
        return files
    def _capture(self,key,path):
        snap=clean_capture(path)
        snap['captureName']=path.name
        self.metadata[key]=(snap['profile'],snap['stamp'])
        return snap
    def source(self,profile,stamp=0):
        """按需查询本账号的最新抓包与已载入底档。不会切换当前选档。"""
        result=dict(latestStamp=0,latestName='',captureName='')
        if not profile:return result
        with self.lock:
            for modified,key,path in self._inventory():
                if key not in self.metadata:
                    if time.time()-modified/10**9<2:continue
                    try:self._capture(key,path)
                    except (ValueError,IndexError,KeyError,TypeError,AttributeError):
                        self.metadata[key]=('',0)
                    except Exception:continue
                owner,login=self.metadata[key]
                if owner!=profile:continue
                if login>result['latestStamp']:
                    result.update(latestStamp=login,latestName=path.name)
                if login==stamp and not result['captureName']:
                    result['captureName']=path.name
            return result
    def latest(self,file=''):
        with self.lock:
            files=self._inventory()
            if not files:return None
            if file:
                files=[row for row in files if row[1]==file]
                require(files,'所选记录已经变化，请刷新列表。')
            # 文件复制会改变修改时间。用登录时间选新快照，同一批目录只解析一次。
            signature=tuple((k,path) for _,k,path in files)
            if self.signature==signature:return self.cache
            best=None
            for modified,key,path in files:
                # 正常写入的文件不会早于该次登录，避免每次轮询都读遍历史。
                if best and modified//10**9<=best['stamp']:break
                try:
                    require(time.time()-modified/10**9>=2,'文件尚未写完。')
                    fresh=self._capture(key,path)
                except Exception:
                    if best is not None:continue
                    raise RuntimeError('文件尚未写完或不是有效的登录数据，已保留原账号。') from None
                if not best or fresh['stamp']>best['stamp']:best=fresh
            self.cache=best
            self.signature=signature
            return best
    def summary(self,full=False,file=''):
        snap=self.latest(file)
        if not snap:return None
        result={k:snap[k] for k in ('profile','stamp')}
        result['captureName']=snap.get('captureName','')
        result['resources']=snap.get('resources',{})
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
    if state=='done':
        import widget_events
        widget_events.touch()

