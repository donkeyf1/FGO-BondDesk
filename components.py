"""独立 BBC 与识别资源分别定位。只读取已选择的组件，不修改原版。"""
from dataclasses import dataclass
from pathlib import Path
from functools import lru_cache
import hashlib, os, re, shutil, tempfile, threading, time, zipfile
import urllib.request
from http.client import HTTPException

TAG='v2.0.66'
ZIP_NAME=f'MaaFgo-win-x86_64-{TAG}-MXU.zip'
ZIP_URL='https://github.com/xlxyvergil/MaaFgo/releases/download/'+TAG+'/'+ZIP_NAME
ZIP_SIZE=492081584
ZIP_SHA='c5567d3db3005f0aad0b6bcc48df8886351943dbd1d13bc45f01aa3193bb58ec'
BBC_IMAGES='assist assist1 reconnect fight_menu x run_again friend_apply_1 fight_end relationship_up fight_menu_button attack jbup jbMax'.split()
CN_IMAGES=('助战选择界面标记','battle/开始任务','event/卡片上回挑战','event/地图上次挑战标记','支援不存在',
    '退出','断网重连','close_botton','battle/scene_defeat','battle/撤退','battle/连续出击_继续',
    'battle/关闭好友申请','battle/scene_postbattle','battle/下一步','battle/scene_command_selection')
BASE_DIRS=('NarrowFigures','servant_face','lizhuang/满破')

@dataclass(frozen=True)
class Layout:
    resources: Path
    bbc: Path
    def __fspath__(self):return str(self.resources)
    def __truediv__(self,name):
        p=Path(name)
        if p.parts and p.parts[0].casefold()=='bbchannel':
            return self.bbc.joinpath(*p.parts[1:])
        return self.resources/p

def bbc_home(p):
    p=Path(p)
    for candidate in (p,p/'BBchannel',p.parent if p.name.lower()=='dist' else p,
                      p.parent.parent if p.name.lower()=='bbchannel64' else p):
        if (candidate/'dist/BBchannel64/BBchannel.exe').is_file() or (candidate/'servant_info_CH.json').is_file():
            return candidate
    raise ValueError('找不到 BBC。请选择包含 dist、assets 的 BBchannel 文件夹，或它的上级目录。')

def resource_home(p):
    p=Path(p)
    for candidate in (p,p.parent if p.name.lower() in ('resource','bbcdll','bbchannel') else p):
        if (candidate/'resource').is_dir() and (candidate/'agent/custom/servant_list.json').is_file():
            return candidate
    raise ValueError('未找到识别资源。请选择解压后包含 resource 和 agent 的 MXU 目录，或使用「获取资源」。')

def layout(cfg,user):
    m=Path(cfg['maa']) if cfg.get('maa') else user/'components'/TAG
    b=Path(cfg['bbc']) if cfg.get('bbc') else m/'BBchannel'
    return Layout(m,b)

def missing_bbc(p):
    files=['dist/BBchannel64/BBchannel.exe','servant_info_CH.json']
    files.extend('assets/battle/CH/'+n+'.png' for n in BBC_IMAGES)
    return [n for n in files if not (p/n).is_file()]

def missing_resources(p):
    files=['agent/custom/servant_list.json']
    cn=p/'resource/cn/image'
    files.extend('resource/cn/image/'+n+'.png' for n in CN_IMAGES)
    missing=[n for n in files if not (p/n).is_file()]
    for folder in BASE_DIRS:
        base=p/'resource/base/image'/folder
        if not next(base.glob('*.png'),None):missing.append(folder)
    for pattern in ['AP_replenishment*_UI.png','grand/grand_ap_insufficient*.png']:
        if not next(cn.glob(pattern),None):missing.append(pattern)
    return missing

def verify_images(layout):
    # 启动前逐张解码关键图片。体积大的从者、礼装图库由各识别器在读取时检查。
    from frameio import template,TemplateError
    cn=layout.resources/'resource/cn/image'
    bbc=layout.bbc/'assets/battle/CH'
    for n in CN_IMAGES:template(cn/(n+'.png'))
    for pattern in ('AP_replenishment*_UI.png','grand/grand_ap_insufficient*.png'):
        paths=list(cn.glob(pattern))
        if not paths:raise TemplateError('缺少 AP 提示图片，请重新获取识别资源。')
        for p in paths:template(p)
    for n in BBC_IMAGES:template(bbc/(n+'.png'),'BBC')

def has_ocr(p):
    return all((p/t).is_file() for t in ('python/python.exe','resource/base/model/OCR/keys.txt','resource/base/model/OCR/rec.onnx'))

def file_hash(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def import_zip(archive,base,progress):
    """只接受固定官方制品。白名单提取后再切换，绝不合并至玩家原目录。"""
    with archive.open('rb') as fp:
        if os.fstat(fp.fileno()).st_size!=ZIP_SIZE or hashlib.file_digest(fp,'sha256').hexdigest()!=ZIP_SHA:
            raise ValueError('校验失败。离线导入仅支持 '+ZIP_NAME+' 原始压缩包。其他版本可解压后选目录。')
        fp.seek(0)
        with zipfile.ZipFile(fp) as z, tempfile.TemporaryDirectory(dir=base) as d:
            dest=Path(d)/'kit'
            selected=[]
            for entry in z.infolist():
                rel=entry.filename.replace('\\','/')
                key=rel.casefold()
                if entry.is_dir() or not (key.startswith(('python/','resource/base/model/ocr/','resource/base/image/servant_face/',
                        'resource/base/image/narrowfigures/','resource/base/image/lizhuang/满破/','resource/cn/image/','bbcdll/'))
                        or key=='agent/custom/servant_list.json'):continue
                if ':' in rel or any(part in ('','..','.') for part in rel.split('/')):raise ValueError('压缩包目录异常。')
                selected.append((entry,dest/rel))
            for i,(entry,target) in enumerate(selected):
                if i%100==0:progress('正在解压识别与通信组件',80+int(18*i/len(selected)))
                target.parent.mkdir(parents=True,exist_ok=True)
                with z.open(entry) as src,target.open('xb') as out:shutil.copyfileobj(src,out)
            if missing_resources(dest) or not has_ocr(dest) or not (dest/'bbcdll/bbc_tcp_server.py').is_file():
                raise ValueError('资源不完整，原设置未改变。')
            progress('正在启用本地组件',99)
            final=base/TAG
            if final.exists():final=base/(TAG+'-'+os.urandom(4).hex())
            dest.rename(final)
            return final

def download(base,progress):
    partial=base/(ZIP_NAME+'.part')
    if partial.is_symlink():raise ValueError('缓存文件异常，请改用离线导入。')
    for attempt in range(4):
        start=partial.stat().st_size if partial.exists() else 0
        if start==ZIP_SIZE:
            if file_hash(partial)==ZIP_SHA:return partial
            start=0
        if start>ZIP_SIZE:start=0
        headers={'User-Agent':'FGO-BondDesk','Accept-Encoding':'identity'}
        if start:headers['Range']=f'bytes={start}-'
        try:
            with urllib.request.urlopen(urllib.request.Request(ZIP_URL,headers=headers),timeout=25) as r:
                if r.status==200:start=0
                elif r.status!=206 or r.headers.get('Content-Range')!=f'bytes {start}-{ZIP_SIZE-1}/{ZIP_SIZE}':
                    raise ValueError('下载响应不完整，请使用离线导入。')
                with partial.open('ab' if start else 'wb') as fp:
                    while True:
                        progress('正在下载官方组件包，可中止后续传',int(start*78/ZIP_SIZE))
                        data=r.read(256*1024)
                        if not data:break
                        start+=len(data)
                        if start>ZIP_SIZE:raise ValueError('下载大小异常，已中止。')
                        fp.write(data)
            if start==ZIP_SIZE:
                progress('正在核对 SHA-256',79)
                if file_hash(partial)==ZIP_SHA:return partial
                raise ValueError('校验失败，未启用下载内容。请重新获取或改用离线导入。')
        except (OSError,HTTPException):
            if attempt==3:break
            time.sleep(1+attempt)
    raise ValueError('下载中断。可重试续传，或从发布页下载原版压缩包后离线导入。')

class Installer:
    def __init__(self):
        self.cancel=threading.Event()
        self.lock=threading.Lock()
        self.state={'busy':False,'msg':'','percent':0}
    def progress(self,msg,percent):
        if self.cancel.is_set():raise ValueError('已取消，现有设置保持不变。')
        self.state=dict(busy=True,msg=msg,percent=percent)
    def start(self,user,save,archive=None):
        if not self.lock.acquire(False):raise ValueError('资源任务正在进行。')
        self.cancel.clear()
        self.progress('准备导入本机资源' if archive else '正在连接 GitHub',0)
        def task():
            try:
                base=user/'components'
                base.mkdir(exist_ok=True,parents=True)
                if shutil.disk_usage(base).free<1600*1024*1024:raise ValueError('请为识别组件预留至少 1.6 GB 空间。')
                src=archive or download(base,self.progress)
                self.progress('正在检查资源包',79)
                path=import_zip(src,base,self.progress)
                self.progress('正在保存资源目录',99)
                save(path)
                if not archive:
                    try:src.unlink()
                    except OSError:pass
                self.state=dict(busy=False,msg='资源已就绪，原版 BBC 未改动。',percent=100)
            except Exception as e:
                self.state=dict(busy=False,error=True,percent=0,msg=str(e) if isinstance(e,ValueError) else '导入失败，请确认网络、压缩包、写入权限和磁盘空间。')
            finally:self.lock.release()
        threading.Thread(target=task,daemon=True).start()
        return self.state

