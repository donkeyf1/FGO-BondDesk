"""Build a private companion from the player's matching local BBC. Keep originals untouched."""
import hashlib,os,shutil,subprocess,tempfile,time
from pathlib import Path
import deskcfg,scriptbank
VERSIONS={
    'abf9356a74bc515bd68ceed6df721d7771ed4efa6be7541c4d1698a16e40322d':'3.90',
    '7b0664dd3213cb761b16f0e87d798229a45125367d21478b25f497ad4d67a736':'3.96',
}
SERVER='3d0f7837a3d2a92665cd37d9f8f28a2d6cac79a8d2580bd9c1c5c6cf958ce9b9'
CURRENT='add23824fa229f7c01b8435f76f7406fe7ad9de11e1a3bb8e591f9f68275f757'
SERVERS={SERVER:'经典接口',CURRENT:'新版接口'}
ADAPTER={'_ctypes.pyd':'86524c33c89c4ff7417c0ade6b6787a0796cc9155b92638aa124b174cfe3c4ff',
         '_ctypes_orig.pyd':'72b7108ab9167f4cf780bac0c074c9be62ebaa43a9f5327f803c2c20a5f33d14'}
# Runs under BBC's embedded Python 3.6, on its existing loopback dispatcher only.
EXTENSION=r'''
import threading as _bd_thread
import time as _bd_time
_bd_lock=_bd_thread.Lock()
_bd_status={'state':'idle','detail':''}
_bd_session=None
def _bd_info():
    return dict(_bd_status,success=True,version=1,continueBond=True,bbcVersion=globals().get('_bd_build',''))

def _bd_devices():
    page=get_bb_page()
    if page is None:return {'success':False,'error':'not ready'}
    def endpoint(key):
        d=getattr(page.device,key,None)
        if d is None:d=getattr(page,key,None)
        if d is None:return {}
        kind=type(d).__name__
        if kind in ('Mumudevice','LDdevice'):
            return dict(kind=kind,index=getattr(d,'emulatorIndex',None),app=getattr(d,'appIndex',0))
        return dict(kind=kind,serial=str(getattr(d,'serialno',''))[:256])
    snapshot,operate=endpoint('snapshotDevice'),endpoint('operateDevice')
    if snapshot.get('kind')=='LDdevice' and operate.get('kind')=='Windows':
        player=getattr(page.device.snapshotDevice,'player',None)
        hwnd=getattr(player,'bndWnd',None)
        touch=page.device.operateDevice
        if hwnd and any(getattr(touch,k,None)==hwnd for k in ('hwnd','hWnd','handle','bndWnd')):
            operate=dict(snapshot)
    return dict(success=True,snapshot=snapshot,operate=operate)

def _bd_compat():
    # Import the ordinary BBC constants before reading settings. Never call a
    # battle constructor, select an assist, or write a setting for this check.
    ensure_imports()
    from FGObattle import Battle as B, exist
    support=callable(exist) and all(callable(getattr(B,k,None)) for k in
                                  ('reset','chooseRightClass','chooseAssist'))
    return dict(_bd_info(),supportApi=support,settingsApi=bool(CT.BATTLE_TYPE),
                adapter=globals().get('_bd_build_id',''),devicesApi=True)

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
                                  bond_continue_start=_bd_continue,bond_continue_finish=_bd_finish,bond_compat=_bd_compat,
                                  bond_devices=_bd_devices)
'''
LEGACY_EXTENSION=EXTENSION
EXTENSION+=r'''
# BBC 3.6 API. Swap only the in-memory team, never call saveJsons or load_config.
import copy as _bd_copy, json as _bd_json, hashlib as _bd_hash, os as _bd_os
_bd_roster=None
_bd_last_restored=None
def _bd_digest(cfg):
    return _bd_hash.sha256(_bd_json.dumps(cfg,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def _bd_roster_info():
    page=get_bb_page()
    return dict(success=True,version=1,idle=_bd_roster is None,
                capable=bool(page and callable(getattr(page,'reset',None)) and len(page.servantGroup)==6))

def _bd_revert(st):
    global _bd_roster,_bd_last_restored
    if _bd_roster is not st:return False
    page,token,orig,patch,values=st
    if page.device.running or _bd_session or _bd_status.get('state')=='working':return False
    # Leave a different manually loaded script untouched.
    if page.SS is not patch:
        _bd_roster=None
        return False
    if any(page.SS.get(k)!=v for k,v in values.items()):
        _bd_roster=None
        return False
    # Preserve unrelated edits and BBC's own usedServant bookkeeping.
    current=_bd_copy.deepcopy(page.SS)
    # 构造 Battle 时自动追加的前排索引不应留在空栏配置中。
    used=list(orig.get('usedServant') or [])
    used.extend(i for i in range(3) if i not in used)
    if current.get('usedServant')==used:
        if 'usedServant' in orig:current['usedServant']=orig['usedServant']
        else:current.pop('usedServant',None)
    for k in values:
        if k in orig:current[k]=orig[k]
        else:current.pop(k,None)
    page.SS=current
    try:
        page.reset()
        if any(page.SS.get(k)!=orig.get(k) for k in values):return False
        if any(bool(page.servantGroup[i].exist)!=bool(orig.get('servant_%d_name'%i)) for i in range(6) if 'servant_%d_name'%i in values):return False
        _bd_last_restored=token
        return True
    finally:_bd_roster=None

def _bd_team_watch(st):
    # Normal release is explicit. Recover an abandoned lease only after prolonged idle.
    idle=_bd_time.monotonic()
    while True:
        _bd_time.sleep(1)
        with _bd_lock:
            if st is not _bd_roster:return
            if st[0].device.running or _bd_session or _bd_status.get('state')=='working':
                idle=_bd_time.monotonic()
            elif _bd_time.monotonic()-idle>120:
                _bd_revert(st)
                return

def _bd_change(page,token,values):
    global _bd_roster
    orig=page.SS
    patch=_bd_copy.deepcopy(orig)
    patch.update(values)
    st=(page,token,orig,patch,values)
    before=BattleSettingsAPI.get_settings()
    if not before.get('success'):return False
    _bd_roster=st
    try:
        page.SS=patch
        page.reset()
        ok=(page.SS is patch and patch==dict(orig,**values) and
            all(page.servantGroup[i].exist for i in range(3)) and
            all(page.servantGroup[int(k[8])].exist and page.servantGroup[int(k[8])].servantName==v
                for k,v in values.items()) and BattleSettingsAPI.get_settings()==before)
        if not ok:
            _bd_revert(st)
            return False
        _bd_thread.Thread(target=_bd_team_watch,args=(st,),daemon=True).start()
        return True
    except Exception:
        if _bd_roster is st:_bd_revert(st)
        raise

def _bd_bind(token,expected,values):
    with _bd_lock:
        page=get_bb_page()
        if (not page or _bd_roster or _bd_session or page.device.running or not page.device.available
            or page.stopping or _bd_status.get('state')=='working' or not popup_event_queue.empty()
            or page.SS.get('server')!='CH' or expected!=_bd_digest(page.SS)):
            return {'success':False,'error':'stale or busy'}
        allowed={'servant_%d_name'%i for i in range(6) if i!=page.SS.get('assistIdx')}
        if (not isinstance(token,str) or len(token)!=32 or not isinstance(values,dict) or not values
                or not set(values).issubset(allowed)):return {'success':False,'error':'invalid slots'}
        base=_bd_os.path.dirname(_bd_os.path.dirname(_bd_os.path.dirname(_bd_os.path.abspath(__file__))))
        with open(_bd_os.path.join(base,'servant_info_CH.json'),encoding='utf-8-sig') as f:
            catalog=_bd_json.load(f)
        if any(not isinstance(name,str) or name not in catalog for name in values.values()):
            return {'success':False,'error':'unknown servant'}
        ensure_imports()
        return {'success':_bd_change(page,token,values)}

def _bd_release(token):
    with _bd_lock:
        if not isinstance(token,str) or len(token)!=32:return {'success':False}
        if _bd_roster is None:return {'success':token==_bd_last_restored}
        return {'success':_bd_roster[1]==token and _bd_revert(_bd_roster)}

CommandDispatcher.HANDLERS.update(bond_slots_status=_bd_roster_info,bond_slots_bind=_bd_bind,bond_slots_release=_bd_release)
'''
TEAM_EXTENSION=EXTENSION
EXTENSION+='\n_bd_fields='+repr(scriptbank.FIELDS)+'\n_bd_round_pattern='+repr(scriptbank.ROUND)+'\n'
EXTENSION+=r'''
# The script lease surrounds zero or more nested, shorter team leases.
# Only the strategy changes. Never invoke BBC's load_config or save_config.
import re as _bd_re
_bd_script=None
_bd_script_restored=None

def _bd_is_action(key):
    return key in _bd_fields or _bd_re.fullmatch(_bd_round_pattern,key) is not None

def _bd_script_info():
    page=get_bb_page()
    return dict(success=True,version=1,idle=_bd_script is None and _bd_roster is None,
                capable=bool(page and callable(getattr(page,'reset',None)) and len(page.servantGroup)==6))

def _bd_script_equal(current,expected):
    if current==expected:return True
    used=list(expected.get('usedServant') or [])
    used.extend(i for i in range(3) if i not in used)
    return current==dict(expected,usedServant=used)

_bd_restore_team=_bd_revert
def _bd_revert(st):
    # Team release creates a fresh SS to preserve unrelated manual edits.
    # Adopt it only when it was a confirmed release of this very script.
    ok=_bd_restore_team(st)
    if ok and _bd_script and st[2] is _bd_script['patch']:
        _bd_script['patch']=st[0].SS
    return ok

def _bd_script_revert(st,failed_init=False):
    global _bd_script,_bd_script_restored
    if st is not _bd_script:return False
    page=st['page']
    if _bd_roster or _bd_session or page.device.running or _bd_status.get('state')=='working':return False
    try:
        # Do not undo a user's manual load or edits.
        if page.SS is not st['patch']:return False
        if not failed_init and not _bd_script_equal(page.SS,st['expected']):return False
        page.SS=st['original']
        page.reset()
        if page.SS!=st['original'] or _bd_digest(page.SS)!=st['original_id']:return False
        if any(bool(page.servantGroup[i].exist)!=bool(page.SS.get('servant_%d_name'%i)) for i in range(6)):return False
        _bd_script_restored=st['token']
        return True
    finally:
        _bd_script=None

def _bd_script_watch(st):
    while True:
        _bd_time.sleep(2)
        with _bd_lock:
            if _bd_script is not st:return
            if _bd_roster or _bd_session or st['page'].device.running or _bd_status.get('state')=='working':
                st['last']=_bd_time.monotonic()
            elif _bd_time.monotonic()-st['last']>180:
                _bd_script_revert(st)
                return

def _bd_script_touch(token):
    with _bd_lock:
        if not _bd_script or _bd_script['token']!=token:return {'success':False}
        _bd_script['last']=_bd_time.monotonic()
        return {'success':True}

def _bd_script_bind(token,expected,values):
    global _bd_script
    with _bd_lock:
        page=get_bb_page()
        if (not page or _bd_roster or _bd_session or _bd_script or page.device.running or not page.device.available
            or page.stopping or _bd_status.get('state')=='working' or not popup_event_queue.empty()
            or page.SS.get('server')!='CH' or expected!=_bd_digest(page.SS)
            or getattr(page,'_maa_battle_start',{}).get('status')=='scheduled'):
            return {'success':False,'error':'stale or busy'}
        if (not isinstance(token,str) or len(token)!=32 or not isinstance(values,dict)
                or not all(_bd_is_action(k) for k in values) or values.get('specialKeys')
                or type(values.get('assistIdx')) is not int or values['assistIdx'] not in range(6)):
            return {'success':False,'error':'invalid strategy'}
        base=_bd_os.path.dirname(_bd_os.path.dirname(_bd_os.path.dirname(_bd_os.path.abspath(__file__))))
        with open(_bd_os.path.join(base,'servant_info_CH.json'),encoding='utf-8-sig') as f:
            catalog=_bd_json.load(f)
        for i in range(6):
            name=values.get('servant_%d_name'%i)
            if name is not None and (not isinstance(name,str) or name not in catalog):
                return {'success':False,'error':'unknown servant'}
        ensure_imports()
        if getattr(CT,'SettingOn',False) or getattr(CT,'LongEffectOn',False):
            return {'success':False,'error':'editing'}
        before=BattleSettingsAPI.get_settings()
        if not before.get('success'):return {'success':False}
        orig=page.SS
        patch=_bd_copy.deepcopy({k:v for k,v in orig.items() if not _bd_is_action(k)})
        patch.update(_bd_copy.deepcopy(values))
        st=dict(page=page,token=token,original=orig,original_id=expected,patch=patch,
                expected=_bd_copy.deepcopy(patch),last=_bd_time.monotonic())
        _bd_script=st
        try:
            page.SS=patch
            page.reset()
            ok=(page.SS is patch and patch==st['expected'] and BattleSettingsAPI.get_settings()==before
                and all(bool(g.exist)==bool(patch.get('servant_%d_name'%i)) and
                        (not g.exist or g.servantName==patch['servant_%d_name'%i])
                        for i,g in enumerate(page.servantGroup)))
            if not ok:
                _bd_script_revert(st,True)
                return {'success':False,'error':'readback'}
            _bd_thread.Thread(target=_bd_script_watch,args=(st,),daemon=True).start()
            return {'success':True}
        except Exception:
            if _bd_script is st:_bd_script_revert(st,True)
            raise

def _bd_script_release(token):
    with _bd_lock:
        if not isinstance(token,str) or len(token)!=32:return {'success':False}
        if _bd_script is None:return {'success':token==_bd_script_restored}
        return {'success':_bd_script['token']==token and _bd_script_revert(_bd_script)}

CommandDispatcher.HANDLERS.update(bond_script_status=_bd_script_info,bond_script_bind=_bd_script_bind,
                                  bond_script_touch=_bd_script_touch,bond_script_release=_bd_script_release)
'''
# 已安装的助战版使用旧接口指纹，仍允许连接。新副本等待 BBC 自行完成选人。
TIMED_EXTENSION=EXTENSION
EXTENSION=''.join(line for line in TIMED_EXTENSION.splitlines(True) if not line.lstrip().startswith(('cancel=_bd_thread.Timer(', 'cancel.', 'if cancel.is_alive():')))

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
PRE_AP_EXTENSION=EXTENSION
EXTENSION+=r'''
def _bd_ap_off(expected):
    with _bd_lock:
        page=get_bb_page()
        if (not page or _bd_roster or _bd_session or _bd_script or page.device.running or not page.device.available
            or page.stopping or _bd_status.get('state')=='working' or not popup_event_queue.empty()
            or page.SS.get('server')!='CH' or expected!=_bd_digest(page.SS)
            or getattr(page,'_maa_battle_start',{}).get('status')=='scheduled'):
            return {'success':False,'error':'stale or busy'}
        ensure_imports()
        if getattr(CT,'SettingOn',False) or getattr(CT,'LongEffectOn',False) or page.SS.get('clearAP')!=1:
            return {'success':False,'error':'editing or invalid'}
        page.SS['clearAP']=0
        return {'success':True,'clearAP':0}

CommandDispatcher.HANDLERS.update(bond_ap_off=_bd_ap_off)
'''

# Keep the previous adapter fingerprint valid. Older running companions use one battle at a time.
PRE_CAP_EXTENSION=EXTENSION
EXTENSION=EXTENSION.replace("for k,v in values.items()) and BattleSettingsAPI.get_settings()==before)",
    "for k,v in values.items() if k.startswith('servant_')) and BattleSettingsAPI.get_settings()==before)")
EXTENSION=EXTENSION.replace("def _bd_bind(token,expected,values):",
    "def _bd_bind(token,expected,values,cap_column=None):").replace(
    "or not isinstance(values,dict) or not values",
    "or not isinstance(values,dict) or (not values and cap_column is None)").replace(
    "        return {'success':_bd_change(page,token,values)}",r"""
        if cap_column is not None:
            columns=cap_column if type(cap_column) is list else [cap_column]
            if (not 1<=len(columns)<=5 or any(type(c) is not int or not 1<=c<=5 for c in columns)
                or len(set(columns))!=len(columns)
                or getattr(CT,'SettingOn',False) or getattr(CT,'LongEffectOn',False)
                or getattr(page,'_maa_battle_start',{}).get('status')=='scheduled'):
                return {'success':False,'error':'invalid bond target or busy'}
            # BBC numbers the five result columns without support. Only non-targets can be ignored.
            others=''.join(str(i) for i in range(1,6) if i not in columns)
            values=dict(values,fullFriendshipStop=1,ignoreFriendship=others)
        return {'success':_bd_change(page,token,values)}""")
EXTENSION+=r"""
def _bd_cap_status():
    return dict(_bd_roster_info(),capColumn=True)
CommandDispatcher.HANDLERS.update(bond_slots_status=_bd_cap_status,bond_slots_bind=_bd_bind)
"""


PRE_EMBER_EXTENSION=EXTENSION
# Delegate only a bounded red-frame gesture. BBC's full sell loop includes lower
# rarities, has no maximum and can commit without the planner seeing the preview.
EXTENSION+=r"""
def _bd_ember_drag(count,kind,expected):
    if (type(count) is not int or count<2 or count>21 or kind not in ('store','sell')
            or globals().get('_bd_build')!='3.96' or not _bd_lock.acquire(False)):
        return {'success':False,'error':'not available'}
    owns=False
    timer=None
    try:
        page=get_bb_page()
        if (not page or _bd_session or page.stopping or page.device.running or not page.device.available
                or not popup_event_queue.empty() or page.SS.get('server')!='CH' or expected!=_bd_digest(page.SS)):
            return {'success':False,'error':'not ready'}
        ensure_imports()
        from expball import ExpBall,exist
        from types import SimpleNamespace
        dev=page.device
        def abort(*args,**kw):
            raise RuntimeError('no navigation')
        eb=ExpBall.__new__(ExpBall)
        eb.page=page
        eb.lockLst=[]
        eb.LVupLst=[]
        eb.useNewType=SimpleNamespace(get=lambda:1)
        eb.gotoMenu=eb.gotoShop=eb.gotoStore=abort
        eb.argsInit()
        if dev.running or page.stopping:return {'success':False,'error':'busy'}
        dev.taskName='expball'
        owns=True
        dev.prepare()
        timer=_bd_thread.Timer(10,lambda:dev.stop() if owns and dev.running else None)
        timer.daemon=True
        timer.start()
        dev.updateScreen()
        if not exist(eb.inStore if kind=='store' else eb.ljbh,eb.screen,dev):
            return {'success':True,'drag':False,'detail':'page'}
        eb.waitRedFrame('st' if kind=='store' else 'servant')
        if not dev.running or not dev.holdPos:raise RuntimeError('no hold')
        row,col=divmod(count-1,7)
        end=(204+200*col,367+213*row)
        dev.swipeAlong([(204,367),end],.05,.2,'locker',.28,12)
        return {'success':True,'drag':True}
    except Exception as exc:
        return {'success':True,'drag':False,'detail':type(exc).__name__}
    finally:
        try:
            if timer:timer.cancel()
            if owns:page.device.stop()
        finally:_bd_lock.release()
CommandDispatcher.HANDLERS['bond_ember_drag']=_bd_ember_drag
"""

# Keep old running companions usable. New ones expose a closed set of failure codes only.
PRE_RECOVERY_EXTENSION=EXTENSION
EXTENSION+=r"""
def _bd_checked_release(token,script):
    with _bd_lock:
        current=_bd_script if script else _bd_roster
        if not isinstance(token,str) or len(token)!=32:return dict(success=False,reason='owner')
        if current is None:
            if token==(_bd_script_restored if script else _bd_last_restored):return dict(success=True)
            return dict(success=False,reason='absent')
        if token!=(current['token'] if script else current[1]):
            return dict(success=False,reason='owner')
        page=current['page'] if script else current[0]
        if page is not get_bb_page():
            return dict(success=False,reason='page')
        if script and _bd_roster:
            return dict(success=False,reason='nested')
        if page.device.running or page.stopping or _bd_session or _bd_status.get('state')=='working':
            return dict(success=False,reason='busy')
        # A UI refresh can rebuild the settings dict after battle. Only adopt it on
        # the original page, under the original token and with the complete patch intact.
        if script:
            if page.SS is not current['patch'] and _bd_script_equal(page.SS,current['expected']):
                current['patch']=page.SS
        elif (page.SS is not current[3] and _bd_script_equal(page.SS,dict(current[2],**current[4]))
              and _bd_script_equal(current[3],dict(current[2],**current[4]))):
            # Reuse the original patch for the existing conditional rollback.
            page.SS=current[3]
        changed=(page.SS is not (current['patch'] if script else current[3]) or
                 (not _bd_script_equal(page.SS,current['expected']) if script else
                  any(page.SS.get(k)!=v for k,v in current[4].items())))
        try:
            reply=dict(success=(_bd_script_revert if script else _bd_revert)(current))
        except Exception:
            return dict(success=False,reason='reset')
        if not reply.get('success'):reply['reason']='changed' if changed else 'reset'
        return reply

CommandDispatcher.HANDLERS.update(bond_slots_release=lambda token:_bd_checked_release(token,False),
                                  bond_script_release=lambda token:_bd_checked_release(token,True))
"""

PRE_EMBER_NAV_EXTENSION=EXTENSION
# 3.96 的 ExpBall.sell 会连低星一起卖到列表结束。单独复用不提交卡片的入口和排列操作。
EXTENSION+=r"""
def _bd_ember_prepare(kind,action,expected):
    if (kind not in ('sell','store') or action not in ('open','small')
            or globals().get('_bd_build')!='3.96' or not _bd_lock.acquire(False)):
        return {'success':False,'error':'not available'}
    owns=False
    timer=None
    clicks=[]
    try:
        page=get_bb_page()
        if (not page or _bd_session or page.stopping or page.device.running or not page.device.available
                or not popup_event_queue.empty() or page.SS.get('server')!='CH' or expected!=_bd_digest(page.SS)):
            return {'success':False,'error':'not ready'}
        ensure_imports()
        from expball import ExpBall,exist
        from types import SimpleNamespace
        dev=page.device
        def abort(*args,**kw):
            raise RuntimeError('blocked')
        class PrepareOnly(ExpBall):
            @property
            def touch(self):
                return guarded_touch
        eb=PrepareOnly.__new__(PrepareOnly)
        eb.page=page
        eb.lockLst=[]
        eb.LVupLst=[]
        eb.useNewType=SimpleNamespace(get=lambda:1)
        eb.gotoTerminal=eb.gotoDraw=eb.draw=eb.sell=eb.makeBall=eb.levelupServant=abort
        eb.argsInit()
        listing=eb.ljbh if kind=='sell' else eb.inStore
        entry=eb.ljbhfm if kind=='sell' else eb.ljbg
        def sees(t):
            return bool(exist(t,eb.screen,dev))
        def guarded_touch(point,*args,**kw):
            if (not dev.running or page.stopping or expected!=_bd_digest(page.SS)
                    or not popup_event_queue.empty() or len(clicks)>=5):
                abort()
            # 只允许进入列表和缩小，不允许自动返回终端、选择卡片或提交。
            if action=='small':
                if point is not eb.Tgrid or len(clicks)>=2 or not sees(listing):abort()
                step='grid'
            elif point is eb.Tmenu and not clicks and sees(eb.menu):
                step='menu'
            elif point is (eb.Tshop if kind=='sell' else eb.Tbiandui) and sees(eb.shop):
                step='category'
            elif ((kind=='sell' and kw.get('noTransform') is True) or
                  (kind=='store' and point is eb.Tljbg)) and sees(entry):
                step='entry'
            else:abort()
            if step!='grid' and step in clicks:abort()
            clicks.append(step)
            return dev.touch(point,*args,**kw)
        if dev.running or page.stopping:return {'success':False,'error':'busy'}
        dev.taskName='Expball'
        owns=True
        dev.prepare()
        timer=_bd_thread.Timer(11,lambda:dev.stop() if owns and dev.running else None)
        timer.daemon=True
        timer.start()
        dev.updateScreen()
        if action=='small':
            if not sees(listing):abort()
            eb.setGrid(eb.gridsmall,1)
        elif not sees(listing):
            if not sees(eb.menu) or sees(eb.boxfull):abort()
            if kind=='sell':eb.gotoShop()
            else:eb.gotoStore()
        dev.updateScreen()
        return dict(success=True,ready=sees(listing) and (action=='open' or sees(eb.gridsmall)),steps=clicks)
    except Exception as exc:
        return dict(success=True,ready=False,steps=clicks,detail=type(exc).__name__)
    finally:
        try:
            if timer:
                timer.cancel()
                if timer.is_alive():timer.join(2)
            if owns:page.device.stop()
        finally:_bd_lock.release()
CommandDispatcher.HANDLERS['bond_ember_prepare']=_bd_ember_prepare
"""

import bbc_embers,bbc_training,bbc_inventory
PRE_NATIVE_EXTENSION=EXTENSION
EXTENSION+=bbc_training.EXTENSION+bbc_embers.PRE_QUOTA_EXTENSION

# Keep existing companion fingerprints valid. Add handoffs only to the new
# companion, never to the installed BBC scripts. The native worker holds
# _bd_lock for its whole operation, including any waits inside BBC.
PRE_HANDOFF_EXTENSION=EXTENSION
EXTENSION+=r'''
_bd_slot_pulse=(None,0)

def _bd_slot_last(st,started):
    owner,when=_bd_slot_pulse
    return max(started,when) if st[1]==owner else started

def _bd_handoff(page):
    # Called under _bd_lock, before both watchdogs can run again. SS may
    # be rebuilt by the UI. Renew only the clock on the same page, never
    # adopt settings here. Checked release still verifies their full content.
    global _bd_slot_pulse
    now=_bd_time.monotonic()
    roster=_bd_roster
    if roster and roster[0] is page:
        _bd_slot_pulse=(roster[1],now)
    if _bd_script and _bd_script['page'] is page:
        _bd_script['last']=now

def _bd_pulse(token,slots):
    if not _bd_lock.acquire(False):return dict(success=False,error='busy')
    try:
        if slots:
            if not _bd_roster or token!=_bd_roster[1]:return dict(success=False)
            page=_bd_roster[0]
            if page is not get_bb_page():return dict(success=False)
            _bd_handoff(page)
        else:
            if not _bd_script or token!=_bd_script['token']:return dict(success=False)
            _bd_script['last']=_bd_time.monotonic()
        return dict(success=True)
    finally:_bd_lock.release()

# Both native starts run under the worker lock. Even a slow synchronous
# handoff must count as activity. Never retry the underlying command here.
_bd_native_start=_bd_original
def _bd_original():
    page=_bd_roster[0] if _bd_roster else (_bd_script['page'] if _bd_script else None)
    try:return _bd_native_start()
    finally:
        if page is not None:_bd_handoff(page)

CommandDispatcher.HANDLERS.update(
    bond_slots_status=lambda:dict(_bd_cap_status(),leasePulse=True),
    bond_slots_touch=lambda token:_bd_pulse(token,True),
    bond_script_touch=lambda token:_bd_pulse(token,False))
'''

def _activity_hooks(source):
    # The text before PRE_HANDOFF_EXTENSION is also used to identify legacy
    # copies. Fail the build if any insertion point disappears or is duplicated.
    for old,new,count in (
            ('_bd_time.monotonic()-idle>120:', '_bd_time.monotonic()-_bd_slot_last(st,idle)>120:',1),
            ("_bd_script['patch']=st[0].SS", "_bd_script['patch']=st[0].SS\n        _bd_handoff(st[0])",1),
            ('    _bd_session=None\n\n', '    _bd_session=None\n    _bd_handoff(page)\n\n',1),
            ('            _bd_status.update(state=state,detail=detail)\n            _bd_lock.release()',
             '            _bd_status.update(state=state,detail=detail)\n'
             '            try:_bd_handoff(page)\n            finally:_bd_lock.release()',1),
            ('            if owns:page.device.stop()\n        finally:_bd_lock.release()',
             '            if owns:page.device.stop()\n        finally:\n'
             '            try:\n                if owns:_bd_handoff(page)\n            finally:_bd_lock.release()',2),
            ("                        lease=globals().get('_bd_script')\n"
             "                        if own and lease and lease['page'] is page and page.SS is lease['patch']:\n"
             "                            lease['last']=_bd_time.monotonic()",
             "                        if own:_bd_handoff(page)",1)):
        if source.count(old)!=count:raise ValueError('BBC activity hook missing or duplicated: '+old[:48])
        source=source.replace(old,new)
    return source

PRE_QUOTA_EXTENSION=_activity_hooks(EXTENSION)
EXTENSION=_activity_hooks(EXTENSION.replace(bbc_embers.PRE_QUOTA_EXTENSION,
                                           bbc_inventory.EXTENSION+bbc_embers.EXTENSION))

def resolve(maa):
    src=maa/'BBchannel/dist/BBchannel64'
    if not (src/'BBchannel.exe').is_file():
        raise ValueError('找不到 dist/BBchannel64/BBchannel.exe，请先选择完整的 BBC x64 目录。')
    exe=digest(src/'BBchannel.exe')
    if exe not in VERSIONS:
        raise ValueError('未验证的 BBC x64 构建（'+exe[:8]+'）。请使用适配的 3.90 或 3.96，并导出诊断反馈版本。')
    # Never combine a server and an adapter from different directories.
    for folder in (maa/'bbcdll',src):
        server=folder/'bbc_tcp_server.py'
        if not server.is_file():continue
        sha=digest(server)
        if sha in SERVERS and all((folder/k).is_file() and digest(folder/k)==v for k,v in ADAPTER.items()):
            return exe,VERSIONS[exe],folder,sha
    raise ValueError('缺少已验证的 BBC 通信组件。请获取官方资源或选择含 bbcdll 的 MXU 目录，无需重装 BBC。')

def identify(maa):
    return resolve(maa)[:2]

def fingerprint(maa,exe,sha,extension=EXTENSION):
    src=maa/'BBchannel/dist/BBchannel64'
    return hashlib.sha256((str(src.resolve()).casefold()+exe+sha+extension).encode()).hexdigest()[:16]

def prepare(maa=None,base=None):
    maa=maa or deskcfg.layout()
    bbc=maa/'BBchannel'
    src=bbc/'dist/BBchannel64'
    exe,version,folder,sha=resolve(maa)
    dest=base or bbc/'dist'
    stamp=fingerprint(maa,exe,sha)
    target=dest/('BondDesk-'+stamp)
    original=(folder/'bbc_tcp_server.py').read_bytes()
    if hashlib.sha256(original).hexdigest()!=sha:raise ValueError('通信文件已变化，请重新检查。')
    custom=original+f"\n_bd_build={version!r}\n_bd_build_id={stamp!r}\n".encode()+EXTENSION.encode()
    if not target.is_dir():
        dest.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest) as temp:
            tmp=Path(temp)/'bundle'
            shutil.copytree(src,tmp,ignore=shutil.ignore_patterns('*.log','*.log.*','__pycache__','*.dmp','*.png.tmp','*.bak'))
            for name in ADAPTER:shutil.copyfile(folder/name,tmp/name)
            (tmp/'bbc_tcp_server.py').write_bytes(custom)
            tmp.rename(target)
    if (digest(target/'BBchannel.exe')!=exe or (target/'bbc_tcp_server.py').read_bytes()!=custom or
        any(digest(target/k)!=v for k,v in ADAPTER.items())):
        raise ValueError('本地 BBC 助战副本有变化，未启动。')
    return target/'BBchannel.exe',bbc

def compatible(layout,s):
    exe,version,_,_=resolve(layout)
    # The server may come from a newer verified kit used with the same BBC.
    return (s.get('adapter') in {fingerprint(layout,exe,sha,ext) for sha in SERVERS for ext in (EXTENSION,PRE_QUOTA_EXTENSION,PRE_HANDOFF_EXTENSION,PRE_NATIVE_EXTENSION,PRE_EMBER_NAV_EXTENSION,PRE_RECOVERY_EXTENSION,PRE_EMBER_EXTENSION,PRE_CAP_EXTENSION,PRE_AP_EXTENSION,TIMED_EXTENSION,TEAM_EXTENSION,LEGACY_EXTENSION)}
            and s.get('bbcVersion')==version and all(s.get(k) is True for k in
            ('devicesApi','continueBond','supportApi','settingsApi')))

def _status():
    """Only a refused loopback connection means there is no listener."""
    import bridge
    try:return bridge._request('get_status')
    except RuntimeError as e:
        cause=e.__cause__
        if isinstance(cause,ConnectionRefusedError) or getattr(cause,'winerror',None)==10061:
            return None
        raise

def _start_copy(layout):
    try:
        exe,bbc=prepare(layout)
        # A user may have opened BBC while the copy was being prepared.
        if deskcfg.bbc_open() or _status() is not None:return None
        return subprocess.Popen([str(exe)],cwd=str(bbc),close_fds=True)
    except PermissionError:raise ValueError('BBC 目录无法写入或启动。请把完整的 BBchannel 放在自己可写的目录，再重新选择。') from None
    except OSError:raise ValueError('无法创建或启动 BBC 副本。请检查文件完整性和至少 400 MB 的可用空间。') from None

def _verify_service(layout,allow_legacy):
    import bridge
    try:info=bridge._request('bond_compat')
    except RuntimeError as e:
        # An already running ordinary BBC with the legacy TCP plugin can still
        # handle a single segment. Keep the original per-task capability checks.
        if allow_legacy and '未能完成 bond_compat' in str(e):
            cfg=bridge._request('get_config').get('config')
            if isinstance(cfg,dict) and cfg.get('server')=='CH' and 'assistIdx' in cfg:return False
        raise
    if not compatible(layout,info):
        raise ValueError('当前 BBC 与手帐所选版本或目录不匹配。请保存脚本并从托盘退出 BBC，再点一次启动。')
    return True

def launch(*,for_rotation=False):
    """Start only the companion, never start a battle or change a script here."""
    import bridge
    layout=deskcfg.layout()
    version=resolve(layout)[1]
    state=_status()
    proc=None
    if state is None and not deskcfg.bbc_open():
        proc=_start_copy(layout)
    deadline=time.monotonic()+30
    connected=False
    last_error=None
    while True:
        if proc is not None and proc.poll() is not None:
            raise ValueError('BBC 启动后已退出。请检查是否已有其他 BBC 实例或程序文件不完整。')
        if state is not None and state.get('ready') is True:
            if for_rotation and state.get('device_running') is not False:
                raise ValueError('BBC 正在执行任务或无法确认空闲。请等待任务结束，不会重复启动。')
            try:
                assist=_verify_service(layout,for_rotation and proc is None)
                connected=True
                if state.get('device_available') is True:
                    supply=bridge.settings() if assist else state.get('battle_settings')
                    title=f'BBC {version} 助战版' if assist else '当前 BBC'
                    return dict(ready=True,started=proc is not None,apple=bridge.apple_hint(supply),
                                note=title+'已连接，请核对第一标签页的脚本和补给。')
                last_error=None
            except RuntimeError as e:
                if proc is None and '未能完成 bond_compat' in str(e):
                    raise ValueError('当前 BBC 未提供所需接口。请保存并从托盘退出，手帐会在下次启动周回时打开助战版。') from None
                last_error=e
        if time.monotonic()>=deadline:break
        time.sleep(.6)
        try:state=_status()
        except RuntimeError as e:
            state=None
            last_error=e
    import diagnostics
    diagnostics.detail('bbc',started=proc is not None,connected=connected,ready=bool((state or {}).get('ready')),
                       available=bool((state or {}).get('device_available')),working=bool((state or {}).get('device_running')),
                       errorCode=1 if last_error else 2 if state is None else 3)
    if last_error:raise ValueError('BBC 尚未就绪。'+str(last_error)) from None
    if connected:
        return dict(ready=False,started=proc is not None,
                    note='BBC 已打开，模拟器还未就绪。请在第一标签页连接设备后重试。')
    raise ValueError('已检测到 BBC，等待联动接口超时。请检查首次提示和托盘中的 BBC。若打开的是原版，请保存退出后重试。')
