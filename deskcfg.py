"""桌面版的用户设置。发布文件和每个 Windows 用户的数据分开存储。"""
import json, os, threading, sys, re
from pathlib import Path

ROOT=Path(__file__).resolve().parent
WEB=ROOT/'web'
USER=Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'AppData/Local')))/'BondDesk'
STATE=USER/'records'
SETTINGS=USER/'preferences.json'
VERSION='1.0.0-beta.17'
mutex=threading.Lock()
def load():
    if SETTINGS.exists():
        try:
            data=json.loads(SETTINGS.read_text('utf-8'))
            if isinstance(data,dict):
                return {k:s for k,s in data.items() if k in ('maa','adb','folder') and isinstance(s,str) and s}
        except (ValueError,OSError):pass
    return {}
cfg=load()

def path(k):
    if k=='adb' and auto_path and (not cfg.get(k) or not valid('adb',Path(cfg[k]))):return auto_path
    return Path(cfg[k]) if k in cfg else USER/'not-configured'/k

def valid(k,p):
    if not p.is_absolute() or str(p).startswith('\\\\'):return False
    if k=='folder':return p.is_dir()
    if k=='adb':return p.name.lower()=='adb.exe' and p.is_file()
    if k=='maa':
        return all((p/d).exists() for d in ('agent/custom/servant_list.json','BBchannel/servant_info_CH.json',
                'resource/cn/image','resource/base/image/servant_face','BBchannel/assets/battle/CH'))
    return False

def status(scan=False):
    if scan:
        try:match=discover()
        except Exception:match=dict(serial='',note='请检查 MuMu 是否运行。')
    m=path('maa')
    items={k:dict(label=path(k).name if cfg.get(k) else '',ok=bool(cfg.get(k) and valid(k,path(k)))) for k in ('maa','adb','folder')}
    if auto_path and path('adb')==auto_path:items['adb']=dict(ok=valid('adb',auto_path),label='adb.exe',auto=True)
    return dict(items=items,version=VERSION,device=match if scan else None,ocr=bool(items['maa']['ok'] and
           all((m/t).exists() for t in ('python/python.exe','resource/base/model/OCR/keys.txt','resource/base/model/OCR/rec.onnx'))))

def choose(k,clear=False):
    if k not in ('folder','maa','adb'):raise ValueError('未知设置项。')
    if not mutex.acquire(False):raise ValueError('已有选择窗口打开。')
    try:
        updated=cfg.copy()
        if clear:
            updated.pop(k,None)
        else:
            import tkinter as tk
            from tkinter import filedialog
            win=tk.Tk()
            win.withdraw()
            win.attributes('-topmost',True)
            try:
                if k=='adb':
                    selected=filedialog.askopenfilename(parent=win,title='选择可信的 MuMu adb.exe',
                                filetypes=[('Android 调试桥','adb.exe')])
                else:
                    title='选择本地登录数据目录' if k=='folder' else '选择包含 BBchannel 和 resource 的 MaaFgo 根目录'
                    selected=filedialog.askdirectory(parent=win,mustexist=True,title=title)
            finally:win.destroy()
            if not selected:return dict(status(),cancelled=True)
            p=Path(selected)
            if k=='maa' and p.name.lower()=='bbchannel':p=p.parent
            if not valid(k,p):
                raise ValueError({'adb':'请选择 MuMu 自带的 adb.exe。','maa':'目录缺少 MaaFgo 资源或 BBchannel。','folder':'请选择本地文件夹。'}[k])
            updated[k]=str(p)
        USER.mkdir(parents=True,exist_ok=True)
        tmp=SETTINGS.with_suffix('.tmp')
        tmp.write_text(json.dumps(updated,ensure_ascii=False),'utf-8')
        tmp.replace(SETTINGS)
        cfg.clear()
        cfg.update(updated)
        return status()
    finally:mutex.release()

def configure():
    import cevision as ce, resultvision, navigation as n, device, lantern
    data=status()['items']
    if not data['adb']['ok'] or not data['maa']['ok']:
        raise ValueError('请先在「设置」中选择 MaaFgo 目录与 MuMu 的 adb.exe。')
    m=path('maa')
    device.ADB=path('adb')
    ce.MAA=resultvision.MAA=lantern.BASE=m
    n.CN=m/'resource/cn/image'
    n.BASE=m/'resource/base/image'
    device.faces.cache_clear()
    n.image.cache_clear()
    n.faces.cache_clear()

def mumu_tools():
    """优先从正在运行的 MuMu 进程定位安装目录，不在任意 PATH 或下载目录搜索。"""
    if os.name!='nt':return []
    import ctypes as c
    from ctypes import wintypes as w
    k=c.WinDLL('kernel32',use_last_error=True)
    ids=(w.DWORD*8192)(); size=w.DWORD()
    if not c.WinDLL('psapi').EnumProcesses(ids,c.sizeof(ids),c.byref(size)):return []
    k.OpenProcess.restype=w.HANDLE
    k.CloseHandle.argtypes=[w.HANDLE]
    k.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,c.POINTER(w.DWORD)]
    found=[]
    for pid in ids[:size.value//4]:
        h=k.OpenProcess(0x1000,False,pid)
        if not h:continue
        try:
            buf=c.create_unicode_buffer(2048);n=w.DWORD(len(buf))
            if not k.QueryFullProcessImageNameW(h,0,buf,c.byref(n)):continue
            exe=Path(buf.value)
            if exe.name.lower() not in ('mumunxdevice.exe','mumunxmain.exe','mumumanager.exe'):continue
            if exe.parent.name.lower()=='shell' and exe.parents[2].name.lower()=='nx_device':
                home=exe.parents[3];preferred=exe.parent/'adb.exe'
            elif exe.parent.name.lower()=='nx_main':
                home=exe.parents[1];preferred=None
            else:continue
            mgr=home/'nx_main/MuMuManager.exe'
            if not mgr.is_file() or not (home/'nx_main/MuMuNxMain.exe').is_file():continue
            for p in [preferred,home/'shell/adb.exe']:
                if p and valid('adb',p) and (p,mgr) not in found:
                    if preferred:found.insert(0,(p,mgr))
                    else:found.append((p,mgr))
        finally:k.CloseHandle(h)
    return found

def _run(argv,timeout=3):
    import subprocess
    p=subprocess.run([str(x) for x in argv],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
           timeout=timeout,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if p.returncode:raise ValueError('设备查询失败。')
    return p.stdout.decode('utf-8-sig','replace')

def online(mgr):
    if not mgr:return {}
    try:
        info=json.loads(_run([mgr,'info','-v','all']))
        rows=info if isinstance(info,list) else ([info] if 'adb_port' in info else info.values())
        return {'127.0.0.1:'+str(int(z['adb_port'])):int(z['index']) for z in rows
                if isinstance(z,dict) and z.get('is_android_started') in (1,True,'true')
                and 1<=int(z.get('adb_port') or 0)<=65535}
    except Exception:return {}

def device_hint():
    try:
        import bridge
        obj=bridge._request('get_config').get('config',{})
        a,b=[obj.get(k) for k in ('snapshotDevice','operateDevice')]
        if a==b and a and a[0]=='normal' and re.fullmatch(r'127\.0\.0\.1:\d{1,5}',a[1]):return a[1]
    except Exception:pass
    return ''

def pick_serial(ports,hint,foreground):
    # 仅对官方管理器标出的 0 号模拟器兼容旧地址。
    if hint=='127.0.0.1:7555' and hint not in ports:
        hint=next((s for s,i in ports.items() if i==0 and s=='127.0.0.1:16384'),hint)
    if hint in ports:return hint
    if hint and ports:return ''
    if len(ports)==1:return next(iter(ports))
    games=[s for s in ports if foreground(s)]
    return games[0] if len(games)==1 else ''

auto_path=None
def discover(probe=False):
    global auto_path
    tools=mumu_tools()
    if not valid('adb',path('adb')) and tools:
        auto_path=tools[0][0]
    adb=path('adb')
    if not valid('adb',adb):return dict(serial='',note='请先打开 MuMu，或手动选择 adb.exe。')
    mgr=tools[0][1] if tools else None
    ports=online(mgr)
    if not ports and probe:
        try:ports={s:-1 for s in re.findall(r'^(127\.0\.0\.1:\d{1,5})\s+device\b',_run([adb,'devices']),re.M)}
        except Exception:pass
    def focused(s):
        try:return any('mCurrentFocus=' in l and 'com.bilibili.fatego/' in l for l in _run([adb,'-s',s,'shell','dumpsys','window']).splitlines())
        except Exception:return False
    hint=device_hint() if len(ports)>1 or probe else ''
    s=pick_serial(ports,hint,focused) if probe or len(ports)==1 else ''
    if s and probe:
        try:
            if s not in re.findall(r'^(127\.0\.0\.1:\d{1,5})\s+device\b',_run([adb,'devices']),re.M):
                if ports[s]<0:raise ValueError()
                _run([adb,'connect',s],4)
            if not focused(s):return dict(serial='',note='请在 BBC 对应的 MuMu 实例中将国服 FGO 切到前台。')
        except Exception:return dict(serial='',note='无法连接 MuMu，请检查模拟器调试桥设置。')
    return dict(serial=s,note=('已自动识别 MuMu '+str(ports[s])+' 号实例' if ports.get(s,-1)>=0 else '已匹配在线设备') if s
                else ('请核对 BBC 选中的实例，或手动填写设备地址。' if ports else '等待 MuMu 启动'))

def detect():
    try:return discover(True)
    except Exception:return dict(serial='',note='无法自动确认 MuMu 设备，请检查模拟器状态。')


