"""Build a private companion from the player's matching local BBC. Keep originals untouched."""
import hashlib,os,shutil,socket,subprocess,tempfile,time
from pathlib import Path
import deskcfg
VERSIONS={
    'abf9356a74bc515bd68ceed6df721d7771ed4efa6be7541c4d1698a16e40322d':'3.90',
    '7b0664dd3213cb761b16f0e87d798229a45125367d21478b25f497ad4d67a736':'3.96',
}
SERVER='3d0f7837a3d2a92665cd37d9f8f28a2d6cac79a8d2580bd9c1c5c6cf958ce9b9'
# Runs under BBC's embedded Python 3.6, on its existing loopback dispatcher only.
EXTENSION=r'''
import threading as _bd_thread
import time as _bd_time
_bd_lock=_bd_thread.Lock()
_bd_status={'state':'idle','detail':''}
_bd_session=None
def _bd_info():
    return dict(_bd_status,success=True,version=1,continueBond=True,bbcVersion=globals().get('_bd_build',''))

def _bd_compat():
    # Import the ordinary BBC constants before reading settings. Never call a
    # battle constructor, select an assist, or write a setting for this check.
    ensure_imports()
    from FGObattle import Battle as B, exist
    support=callable(exist) and all(callable(getattr(B,k,None)) for k in
                                  ('reset','chooseRightClass','chooseAssist'))
    return dict(_bd_info(),supportApi=support,settingsApi=bool(CT.BATTLE_TYPE))

def _bd_restore(session):
    global _bd_session
    if _bd_session is not session:return
    page,settings,value=session
    if settings.get('fullFriendshipStop')==0:
        settings['fullFriendshipStop']=value
    _bd_session=None

def _bd_finish():
    with _bd_lock:
        if _bd_session:
            if _bd_session[0].device.running:
                return {'success':False,'error':'battle active'}
            _bd_restore(_bd_session)
        return {'success':True}

def _bd_watch(session):
    # Restore on idle even when the planner is closed unexpectedly.
    seen=False
    end=_bd_time.monotonic()+15
    while True:
        _bd_time.sleep(.2)
        with _bd_lock:
            if _bd_session is not session:return
            if session[0].device.running:seen=True
            elif seen or _bd_time.monotonic()>=end:
                _bd_restore(session)
                return

def _bd_continue():
    global _bd_session
    if not _bd_lock.acquire(False):return {'success':False,'error':'busy'}
    try:
        page=get_bb_page()
        if (_bd_session or not page or page.device.running or not page.device.available
                or page.stopping or not popup_event_queue.empty()):
            return {'success':False,'error':'not ready'}
        cfg=page.SS
        if cfg.get('fullFriendshipStop')!=1:
            return {'success':False,'error':'settings changed'}
        session=(page,cfg,cfg['fullFriendshipStop'])
        _bd_session=session
        try:
            cfg['fullFriendshipStop']=0
            if page.SS.get('fullFriendshipStop')!=0:
                _bd_restore(session)
                return {'success':False,'error':'not writable'}
            _bd_thread.Thread(target=_bd_watch,args=(session,),daemon=True).start()
            reply=_bd_original()
            if not reply.get('success') and not page.device.running:_bd_restore(session)
            return reply
        except Exception:
            if not page.device.running:_bd_restore(session)
            raise
    finally:_bd_lock.release()
def _bd_pick():
    if not _bd_lock.acquire(False):return {'success':False,'error':'busy'}
    page=get_bb_page()
    if _bd_session or page is None or page.device.running or not page.device.available or page.stopping or not popup_event_queue.empty():
        _bd_lock.release()
        return {'success':False,'error':'not ready'}
    _bd_status.update(state='working',detail='')
    def select():
        dev=page.device
        owns=False
        step='init'
        state='failed'
        detail=''
        cancel=_bd_thread.Timer(90,lambda:dev.stop() if owns and dev.running else None)
        cancel.daemon=True
        try:
            ensure_imports()
            from FGObattle import Battle as B, exist
            if dev.running or page.stopping:raise RuntimeError()
            b=B(page,1,battleType=CT.BATTLE_TYPE[0])
            step='prepare'
            if dev.running or page.stopping:raise RuntimeError()
            dev.taskName='FGObattle'
            owns=True
            dev.prepare()
            cancel.start()
            b.reset()
            step='screen'
            dev.updateScreen()
            if not exist(b.listUpdateBtn,b.screen,dev):raise RuntimeError()
            step='class'
            b.chooseRightClass()
            if not dev.running:raise RuntimeError()
            step='support'
            b.chooseAssist()
            if not dev.running:raise RuntimeError()
            state='done'
        except Exception as exc:
            detail=step+' / '+type(exc).__name__
        finally:
            cancel.cancel()
            if cancel.is_alive():cancel.join(3)
            if owns:
                try:dev.stop()
                except Exception:state,detail='failed','stop'
            _bd_status.update(state=state,detail=detail)
            _bd_lock.release()
    try:_bd_thread.Thread(target=select,daemon=True).start()
    except Exception:
        _bd_status.update(state='failed',detail='worker')
        _bd_lock.release()
        raise
    return {'success':True}
def _bd_abort():
    page=get_bb_page()
    if _bd_status['state']=='working' and page and page.device.running:
        page.device.stop()
    return _bd_info()
def _bd_start():
    if not _bd_lock.acquire(False):return {'success':False,'error':'selecting support'}
    try:
        if _bd_session:return {'success':False,'error':'previous battle active'}
        return _bd_original()
    finally:_bd_lock.release()
_bd_original=CommandDispatcher.HANDLERS['start_battle']
CommandDispatcher.HANDLERS.update(bond_assist_status=_bd_info,bond_assist_select=_bd_pick,bond_assist_stop=_bd_abort,start_battle=_bd_start,
                                  bond_continue_start=_bd_continue,bond_continue_finish=_bd_finish,bond_compat=_bd_compat)
'''
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def identify(maa):
    src=maa/'BBchannel/dist/BBchannel64'
    if not all((src/name).is_file() for name in ('BBchannel.exe','bbc_tcp_server.py')):
        raise ValueError('缺少 BBC x64 或本机通信组件，请选择包含 BBchannel 的 MaaFgo MXU 目录。')
    exe=digest(src/'BBchannel.exe')
    if exe not in VERSIONS:
        raise ValueError('此 BBC 启动程序尚未适配。当前支持 MaaFgo MXU 的 BBC 3.90 和 3.96 x64 指定构建。')
    if digest(src/'bbc_tcp_server.py')!=SERVER:
        raise ValueError('BBC 本机通信组件与已适配版本不一致，请核对原版文件。')
    return exe,VERSIONS[exe]

def prepare(maa=None,base=None):
    maa=maa or deskcfg.path('maa')
    bbc=maa/'BBchannel'
    src=bbc/'dist/BBchannel64'
    exe,version=identify(maa)
    dest=base or bbc/'dist'
    stamp=hashlib.sha256((str(src.resolve())+exe+SERVER+EXTENSION).encode()).hexdigest()[:12]
    target=dest/('BondDesk-'+stamp)
    custom=(src/'bbc_tcp_server.py').read_bytes()+f"\n_bd_build={version!r}\n".encode()+EXTENSION.encode()
    if not target.is_dir():
        dest.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest) as temp:
            tmp=Path(temp)/'bundle'
            shutil.copytree(src,tmp,ignore=shutil.ignore_patterns('*.log','*.log.*','__pycache__','*.dmp','*.png.tmp','*.bak'))
            (tmp/'bbc_tcp_server.py').write_bytes(custom)
            tmp.rename(target)
    if digest(target/'BBchannel.exe')!=exe or (target/'bbc_tcp_server.py').read_bytes()!=custom:
        raise ValueError('本地 BBC 助战副本有变化，未启动。')
    return target/'BBchannel.exe',bbc

def launch():
    import bridge
    _,version=identify(deskcfg.path('maa'))
    def connected():
        s=bridge._request('bond_compat')
        return (s.get('bbcVersion')==version and s.get('continueBond') is True
                and s.get('supportApi') is True and s.get('settingsApi') is True
                and bridge._request('get_status').get('ready') is True)
    try:
        with socket.create_connection(('127.0.0.1',25001),timeout=.6):
            try:
                if connected():return {'note':f'已连接 BBC {version} 助战版。'}
            except RuntimeError:pass
            raise ValueError('请先保存配置并退出当前 BBC（含托盘），再启动新版助战版。')
    except OSError:pass
    exe,bbc=prepare()
    proc=subprocess.Popen([str(exe)],cwd=str(bbc),close_fds=True)
    until=time.monotonic()+20
    while time.monotonic()<until:
        if proc.poll() is not None:raise ValueError('BBC 助战版启动失败。请检查是否已有其他 BBC 实例。')
        time.sleep(.6)
        try:
            if connected():
                return {'note':f'已连接 BBC {version} 助战版，请确认第一标签页的设备、阵容和补给。'}
        except RuntimeError:pass
    raise ValueError('BBC 助战版已请求启动，尚未核实连接。请检查首次提示和第一标签页后再次点启动。')

