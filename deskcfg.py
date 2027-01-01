"""桌面版的用户设置。发布文件和每个 Windows 用户的数据分开存储。"""
import json, os, threading, sys, re
from pathlib import Path
import components, emulators as em
import build_identity
installer=components.Installer()

ROOT=Path(__file__).resolve().parent
WEB=ROOT/'web'
USER=Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'AppData/Local')))/'BondDesk'
STATE=USER/'records'
SETTINGS=USER/'preferences.json'
VERSION='1.1.4'
BUILD=build_identity.current(ROOT)
mutex=threading.Lock()
def load():
    if SETTINGS.exists():
        try:
            data=json.loads(SETTINGS.read_text('utf-8'))
            if isinstance(data,dict):
                return {k:s for k,s in data.items() if k in ('maa','bbc','adb','folder') and isinstance(s,str) and s}
        except (ValueError,OSError):pass
    return {}
cfg=load()

def layout():
    return components.layout(cfg.copy(),USER)

def path(k):
    if k in ('bbc','maa'):return layout().bbc if k=='bbc' else layout().resources
    if k=='adb' and auto_path and (not cfg.get(k) or not valid('adb',Path(cfg[k]))):return auto_path
    return Path(cfg[k]) if k in cfg else USER/'not-configured'/k

def valid(k,p):
    if not p.is_absolute() or str(p).startswith('\\\\'):return False
    if k=='folder':return p.is_dir()
    if k=='adb':return p.name.lower()=='adb.exe' and p.is_file()
    if k=='maa':return not components.missing_resources(p)
    if k=='bbc':return not components.missing_bbc(p)
    return False

def status(scan=False):
    import bbc_assist as b
    match=None
    if scan:
        try:match=discover()
        except Exception:match=dict(serial='',note='请检查模拟器是否运行。')
    m=layout()
    info=dict(version=VERSION,build=BUILD,device=match,ocr=False,comm='',bbcVersion='',bbcError='',
              installer=installer.state,archive=components.ZIP_NAME)
    items={}
    for k in ('folder','adb','bbc','maa'):
        try:
            p=path(k)
            items[k]=dict(label=p.name if cfg.get(k) or p.is_dir() else '',ok=valid(k,p))
        except OSError:items[k]=dict(label='',ok=False)
    if auto_path and path('adb')==auto_path:items['adb'].update(label='adb.exe',auto=True)
    items['resources']=items['maa'].copy()
    try:
        info['ocr']=components.has_ocr(m.resources)
        if items['bbc']['ok']:
            _,info['bbcVersion'],_,sha=b.resolve(m)
            info['comm']=b.SERVERS[sha]
        elif items['bbc']['label']:
            info['bbcError']='BBC 缺少 '+components.missing_bbc(m.bbc)[0]+'，请安装完整包后再覆盖更新。'
        if not items['resources']['ok'] and items['maa']['label']:
            info['resourceError']='缺少 '+components.missing_resources(m.resources)[0]+'，请重新选择或获取资源。'
    except ValueError as e:info['bbcError']=str(e)
    except OSError:info['bbcError']='无法读取 BBC 或通信组件，请检查权限。'
    items['maa']['ok']=bool(items['resources']['ok'] and items['bbc']['ok'] and info['comm'])
    return dict(info,items=items)

def _save(updated):
    USER.mkdir(parents=True,exist_ok=True)
    tmp=SETTINGS.with_suffix('.tmp')
    tmp.write_text(json.dumps(updated,ensure_ascii=False),'utf-8')
    tmp.replace(SETTINGS)
    cfg.update(updated)
    for k in tuple(cfg):
        if k not in updated:cfg.pop(k,None)

def _resources(updated,p):
    # 迁移旧版隐含的 BBchannel 目录，避免切换纯资源目录时丢失脚本来源。
    if not updated.get('bbc') and not (p/'BBchannel/dist/BBchannel64/BBchannel.exe').is_file():
        old=layout().bbc
        if (old/'dist/BBchannel64/BBchannel.exe').is_file():updated['bbc']=str(old)
    updated['maa']=str(p)
    return updated

def save_resources(p):
    with mutex:_save(_resources(cfg.copy(),p))

def choose(k,clear=False):
    if k not in ('folder','maa','adb','bbc','archive'):raise ValueError('未知设置项。')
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
                    selected=filedialog.askopenfilename(parent=win,title='选择可信的模拟器 adb.exe',
                                filetypes=[('Android 调试桥','adb.exe')])
                elif k=='archive':
                    selected=filedialog.askopenfilename(parent=win,title='导入 '+components.ZIP_NAME,filetypes=[('原版 MXU 包','*.zip')])
                else:
                    title={'folder':'选择本地登录数据目录','maa':'选择包含 resource 和 agent 的 MXU 目录','bbc':'选择独立 BBchannel 或包含它的文件夹'}[k]
                    selected=filedialog.askdirectory(parent=win,mustexist=True,title=title)
            finally:win.destroy()
            if not selected:return dict(status(),cancelled=True)
            p=Path(selected)
            if not p.is_absolute() or str(p).startswith('\\'):raise ValueError('请选择本机的可信文件。')
            if k=='archive':
                if not p.is_file() or p.suffix.lower()!='.zip':raise ValueError('请选原版 ZIP 文件。')
                return dict(installer=installer.start(USER,save_resources,p))
            if k=='maa':
                p=components.resource_home(p)
                if not valid(k,p):raise ValueError('MXU 缺少 '+components.missing_resources(p)[0]+'，可改用获取资源。')
                _resources(updated,p)
            elif k=='bbc':
                p=components.bbc_home(p)
                if not valid(k,p):raise ValueError('请先解压 BBC 完整包，再覆盖增量包。缺少 '+components.missing_bbc(p)[0])
                if not valid('maa',layout().resources) and valid('maa',p.parent):updated['maa']=str(p.parent)
            elif not valid(k,p):
                raise ValueError('请选择模拟器自带的 adb.exe。' if k=='adb' else '请选择本地文件夹。')
            updated[k]=str(p)
        _save(updated)
        return status()
    finally:mutex.release()

def configure():
    import cevision as ce, resultvision, navigation as n, device, lantern
    info=status()
    data=info['items']
    if not data['adb']['ok'] or not data['maa']['ok']:
        raise ValueError(info['bbcError'] or info.get('resourceError') or '请先在「设置」中检查 BBC、识别资源和模拟器 ADB。')
    m=layout()
    components.verify_images(m)
    resultvision._templates.cache_clear()
    device.ADB=path('adb')
    ce.MAA=resultvision.MAA=lantern.BASE=m
    n.CN=m/'resource/cn/image'
    n.BASE=m/'resource/base/image'
    device.faces.cache_clear()
    n.image.cache_clear()
    n.faces.cache_clear()

def process_paths():
    """只枚举当前可见进程的可执行文件，不读取命令行或脚本。"""
    if os.name!='nt':return []
    import ctypes as c
    from ctypes import wintypes as w
    k=c.WinDLL('kernel32',use_last_error=True)
    ids=(w.DWORD*8192)(); size=w.DWORD()
    if not c.WinDLL('psapi').EnumProcesses(ids,c.sizeof(ids),c.byref(size)):return []
    k.OpenProcess.restype=w.HANDLE
    k.CloseHandle.argtypes=[w.HANDLE]
    k.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,c.POINTER(w.DWORD)]
    for pid in ids[:size.value//4]:
        h=k.OpenProcess(0x1000,False,pid)
        if not h:continue
        try:
            buf=c.create_unicode_buffer(2048);n=w.DWORD(len(buf))
            if not k.QueryFullProcessImageNameW(h,0,buf,c.byref(n)):continue
            exe=Path(buf.value)
        finally:k.CloseHandle(h)
        yield exe

def bbc_open():
    return any(exe.name.lower() in ('bbchannel.exe','bbchannel64.exe') for exe in process_paths())

def mumu_tools():
    found=[]
    for exe in process_paths():
        if exe.name.lower() in ('dnplayer.exe','ldplayer.exe','ldconsole.exe','dnconsole.exe','ldmultiplayer.exe'):
            adb=exe.parent/'adb.exe'
            manager=next((exe.parent/n for n in ('ldconsole.exe','dnconsole.exe') if (exe.parent/n).is_file()),None)
            if valid('adb',adb) and (adb,manager) not in found:found.append((adb,manager))
            continue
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

auto_path=None

def devices(connect=False):
    try:
        return em.Devices(path('adb'),_run,mumu_tools,online,connect)
    except Exception:
        raise RuntimeError('ADB 未能列出在线设备，请确认模拟器已开启本机调试并选择配套的 adb.exe。') from None

def focused(s):
    try:
        lines=_run([path('adb'),'-s',s,'shell','dumpsys','window']).splitlines()
        return any('mCurrentFocus=' in l and 'com.bilibili.fatego/' in l for l in lines)
    except Exception:return False

def discover(probe=False,allow_exit=False):
    global auto_path
    tools=mumu_tools()
    if not valid('adb',path('adb')) and tools:auto_path=tools[0][0]
    if not valid('adb',path('adb')):return dict(serial='',note='请启动 MuMu 或雷电，或手动选择 adb.exe。')
    if not probe:
        managers={m for p,m in tools if m and m.name.lower()=='mumumanager.exe'}
        ports={s:i for m in managers for s,i in online(m).items()}
        if len(ports)==1 and all(m in managers for _,m in tools):
            s=next(iter(ports))
            return dict(serial=s,note='发现 MuMu '+str(ports[s])+' 号实例，连接后核对 BBC。')
        return dict(serial='',note='点击「检查连接」核对 BBC 与模拟器。')
    import bridge
    devs=devices(True)
    try:live=bridge._request('bond_devices')
    except RuntimeError as err:
        # 旧助战版只接受可核实的本机 ADB。通信异常不能当成设备缺省。
        if '未能完成 bond_devices' in str(err):
            live=bridge.legacy_endpoints(bridge._request('get_config').get('config'))
        elif isinstance(err.__cause__,ConnectionRefusedError):live=None
        else:raise
    if live and not (live.get('snapshot') or live.get('operate')):
        return dict(serial='',note='BBC 已打开，设备还未就绪。请等待或在第一个标签页连接设备。')
    s=devs.pick(focused,live)
    if not s:return dict(serial='',note='无法唯一确定实例，请在 BBC 第一标签页选择设备并将国服 FGO 切到前台。')
    if not focused(devs.transport(s)):
        if allow_exit and live:
            import relaunch
            class Query:
                def run(self,*args):return _run([path('adb'),'-s',devs.transport(s),*args]).encode()
                def cancelled(self):return False
            if relaunch.missing(Query()):
                return dict(serial=s,note='BBC 设备已核对，启动后将恢复已退出的国服游戏。')
        return dict(serial='',note='请在对应实例中将国服 FGO 切到前台。')
    return dict(serial=s,note='已核对 BBC 截图、操作设备与 FGO 前台。' if live else '已找到前台游戏，请启动 BBC 助战版。')

def detect(allow_exit=False):
    try:return discover(True,True) if allow_exit else discover(True)
    except RuntimeError as e:return dict(serial='',note=str(e))
    except Exception:return dict(serial='',note='无法自动确认设备，请检查模拟器状态。')

def diagnose(chosen=''):
    """允许导出的字段全部由程序产生。无外部文本、路径、端口、标记、脚本和窗口信息。"""
    import bridge,bbc_assist as b,frameio
    data=status(True)
    selected=em.serial(chosen)
    if chosen and not selected:raise ValueError('请输入有效的本机 ADB 地址或开启自动识别。')
    fields=[('手帐',VERSION)]
    def yn(v):return '通过' if v else '未就绪'
    flags=data['items']
    fields.extend([('BBC 目录',yn(flags['bbc']['ok'])),('适配版本',data['bbcVersion'] or '未匹配'),
                   ('通信组件',data['comm'] or '未匹配'),('识别资源',yn(flags['resources']['ok'])),
                   ('文字识别文件',yn(data['ocr'])),('调试桥',yn(flags['adb']['ok']))])
    template_error=''
    if flags['resources']['ok'] and flags['bbc']['ok']:
        try:components.verify_images(layout())
        except frameio.TemplateError as e:template_error=str(e)
        fields.append(('关键识别图片解码',yn(not template_error)))
    ready=False
    advice='请从手帐启动 BBC 助战版。'
    try:
        state=bridge._request('get_status')
        fields.append(('联动接口','已连接'))
        idle=state.get('device_running') is False
        available=state.get('ready') is True and state.get('device_available') is True
        fields.extend([('BBC 设备',yn(available)),('BBC 空闲',yn(idle))])
        advice='请保存脚本，完全退出旧 BBC，再从手帐启动当前助战版。'
        compat=bridge._request('bond_compat')
        if data['comm']:
            ready=b.compatible(layout(),compat)
        fields.append(('助战版与所选目录一致',yn(ready)))
        if ready and available and idle and flags['adb']['ok']:
            ready=False
            live=bridge._request('bond_devices')
            fields.extend([('截图模式',em.mode(live.get('snapshot'))),('操作模式',em.mode(live.get('operate')))])
            devs=devices(True)
            s=devs.verify(live,selected)
            s=devs.transport(selected or s)
            fields.append(('截图、操作和手帐同实例','通过'))
            fg=focused(s)
            fields.append(('国服前台',yn(fg)))
            advice='请把国服 FGO 切到前台再检查，未读取其他应用画面。'
            if fg:
                def read_frame(*args):
                    if grab.attempts and not focused(s):
                        raise RuntimeError('国服已离开前台，停止截图重试。')
                    return frameio.adb_read(path('adb'),s,*args)
                grab=frameio.Capture(read_frame)
                try:
                    grab.get()
                except RuntimeError as e:
                    advice=str(e)
                else:
                    advice='请核对 BBC 第一标签页的国服战斗配置和弹窗。'
                    try:
                        import engine
                        engine.validate(bridge.bbc_idle(selected or em.serial(s)))
                        ready=True
                        advice='连接检查通过，实测截图正常。请在周回页核对脚本与队伍。'
                    except RuntimeError as e:advice=str(e)
                    fields.append(('战斗配置只读检查',yn(ready)))
                for i,attempt in enumerate(grab.attempts,1):
                    fields.append((f'手帐实测截图 {i}',attempt.summary()))
            else:fields.append(('手帐实测截图','已跳过，游戏未在前台'))
        elif ready:
            ready=False
            advice='请等待 BBC 空闲后检查。' if not idle else '请在 BBC 的第一个战斗标签页连接设备。'
    except RuntimeError as e:
        ready=False
        if any(word in str(e) for word in ('设备（','实例','ADB 未能','BBC 通信超时')):advice=str(e)
        fields.append(('连接检查','未通过'))
    except Exception:
        ready=False
        fields.append(('设备查询','未通过'))
    missing=[]
    if not flags['bbc']['ok']:missing.append('BBC 完整包')
    if not flags['resources']['ok']:missing.append('识别资源')
    if flags['bbc']['ok'] and not data['comm']:missing.append('BBC 版本与通信组件')
    if not flags['adb']['ok']:missing.append('模拟器 ADB')
    if missing:
        ready=False
        advice=data.get('bbcError') or data.get('resourceError') or ('请依次检查'+'、'.join(missing)+'。')
    if template_error:
        ready=False
        missing.append('关键识别图片')
        advice=template_error
    # 仅允许固定的诊断分类，不能拼入任何路径、设备名、脚本或来自接口的报错。
    if not ready:
        failure='安装或连接'
        for word,category in (('实例','设备不一致或无法核实'),('横屏','画面尺寸'),('截图失败','手帐取图失败'),('截图','截图设备'),('操作设备','操作设备'),
                              ('前台','游戏未在前台'),('ADB','模拟器连接'),('退出旧','助战版版本或目录'),
                              ('配置','战斗配置'),('弹窗','BBC 弹窗')):
            if word in advice:
                failure=category
                break
        fields.append(('建议排查','、'.join(missing) if missing else failure))
    fields.append(('检查结果',yn(ready)))
    return dict(ok=ready,note=advice,report='\r\n'.join(k+'  '+v for k,v in fields)+'\r\n')
