"""BBC 3.96 种火任务。手帐只委派策略和观察结果，不传坐标。"""
import secrets
import time
import widget_events

# Executed by the private companion under BBC's embedded Python 3.6.
EXTENSION = r"""
_bd_ember_job=None

class _BDEmberPreview(BaseException):
    pass

class _BDEmberStop(BaseException):
    pass

def _bd_ember_info(token,stop=False):
    job=_bd_ember_job
    if not job or job['token']!=token:return dict(success=False,error='unknown job')
    job['ping']=_bd_time.monotonic()
    if stop and job['result']['state']=='working':
        job['stop'].set()
    return dict(job['result'],success=True)

def _bd_ember_start(kind,stars,targets,preview,expected,token,permit,qp,trainLimit=0,inventoryLimit=0):
    global _bd_ember_job
    if (globals().get('_bd_build')!='3.96' or kind not in ('sell','store','train')
            or type(preview)!=bool or type(qp)!=bool or permit!=('preview' if preview else kind)
            or not isinstance(token,str) or len(token)!=32 or any(c not in '0123456789abcdef' for c in token)
            or type(stars)!=list or stars not in ([3],[4],[5],[4,5]) or (3 in stars and kind!='sell') or any(type(n)!=int for n in stars)
            or type(targets)!=list or bool(targets)!=(kind=='train') or len(targets)>20
            or any(type(t)!=dict or set(t)!=set(('id','level')) or type(t['id'])!=int or not 0<t['id']<100000000
                   or type(t['level'])!=int or not 2<=t['level']<=120 for t in targets)
            or len(set(t['id'] for t in targets))!=len(targets)
            or type(trainLimit)!=int or not 0<=trainLimit<=99999 or (trainLimit and kind!='train')
            or type(inventoryLimit)!=int or not 0<=inventoryLimit<=99999 or (inventoryLimit and (kind=='train' or preview)) # quota
            or (kind=='train' and stars!=[4,5])):
        return dict(success=False,error='invalid arguments')
    if _bd_ember_job and _bd_ember_job['token']==token:return _bd_ember_info(token)
    if not _bd_lock.acquire(False):return dict(success=False,error='busy')
    started=False
    try:
        page=get_bb_page()
        if (not page or _bd_session or page.stopping or page.device.running or not page.device.available
                or not popup_event_queue.empty() or page.SS.get('server')!='CH' or expected!=_bd_digest(page.SS)):
            return dict(success=False,error='not ready')
        ensure_imports()
        result=dict(kind=kind,state='working',stage='prepare',batches=0,full=False,steps=0)
        job=dict(token=token,ping=_bd_time.monotonic(),result=result,stop=_bd_thread.Event())
        _bd_ember_job=job
        def run():
            dev=page.device
            own=False
            finished=_bd_thread.Event()
            state='failed'
            def progress(stage):
                if stage.startswith('train_used_'):
                    result['used']=int(stage[11:])
                    return
                if stage.startswith('train_level_'):
                    idx,level=stage[12:].split('_')
                    result['trainingLevels']=dict(result.get('trainingLevels',{}),**{idx:int(level)})
                    return
                if stage.startswith('train_unread_'):
                    idx=int(stage[13:])
                    result['trainingUnread']=result.get('trainingUnread',[])+[idx]
                    return
                result['stage']=stage
            def expired():
                return job['stop'].is_set() or _bd_time.monotonic()-job['ping']>18
            def watch():
                while not finished.wait(.3):
                    if expired():
                        job['stop'].set()
                        if own and dev.running:dev.stop()
                        return
            def blocked(*args,**kw):
                raise _BDEmberStop('blocked')
            def guard():
                if (expired() or not dev.running or page.stopping or page.device is not dev
                        or not popup_event_queue.empty() or expected!=_bd_digest(page.SS)):
                    raise _BDEmberStop('stopped')
            try:
                from expball import ExpBall,exist
                from types import SimpleNamespace
                quota=_BDInventoryLimit(dev,kind=='store',inventoryLimit,result,guard) if inventoryLimit else None # quota
                class EmberOnly(ExpBall):
                    @property
                    def touch(self):return touch
                    def checkEnd(self,*args,**kw): # quota
                        if quota and quota.remaining()==0:return True # quota
                        return super(EmberOnly,self).checkEnd(*args,**kw) # quota
                eb=EmberOnly.__new__(EmberOnly)
                eb.page=page
                if quota:eb.page=_BDQuotaPage(page,quota) # quota
                eb.lockLst=[]
                eb.LVupLst=[]
                eb.useNewType=SimpleNamespace(get=lambda:1)
                eb.EB=False
                eb.draw=eb.gotoDraw=eb.gotoTerminal=eb.makeBall=blocked
                eb.argsInit()
                gate={'waiting':False,'sent':False}
                def sees(t):
                    return bool(exist(t,eb.screen,dev))
                def touch(point,*args,**kw):
                    guard()
                    if point is eb.Tsbzl or point is eb.Tcall or point is eb.Tterminal:
                        blocked()
                    if kind in ('store','sell'):
                        # Preview is sealed at the first list decision, even if recognition times out.
                        if preview and gate['waiting']:
                            raise _BDEmberPreview()
                        if point is eb.Tdestroy or point is eb.TdoStore:
                            if preview:raise _BDEmberPreview()
                            if not gate['waiting'] or point is not (eb.Tdestroy if kind=='sell' else eb.TdoStore):
                                blocked()
                            if not sees(eb.destroy_ if kind=='sell' else eb.zxStore):blocked()
                            if gate['sent']:
                                # Never resubmit if a previous press is still being processed.
                                return None
                            if quota:quota.check() # quota
                            gate['sent']=True
                            progress('commit')
                        elif point is eb.Tselljd:
                            if gate['sent']:blocked()
                            if quota:quota.reserve(eb) # quota
                            gate['waiting']=True
                            progress('list_decision')
                        elif point is eb.Tljbhclose or point is eb.TstoreClose:
                            if not gate['sent'] and (result['stage']!='receipt' or
                                    not sees(eb.ljbhclose if kind=='sell' else eb.storeClose)):blocked()
                            if gate['waiting'] and quota:quota.receipt() # quota
                            if gate['waiting']:result['batches']+=1
                            gate['waiting']=gate['sent']=False
                            progress('receipt')
                        elif point is eb.Tfilter or point is eb.Tcssd:progress('filter')
                        elif point is eb.Tgrid or point is eb.Torder:progress('layout')
                        elif point is eb.Tmenu or point is eb.Tshop or point is eb.Tbiandui:progress('enter')
                    result['steps']+=1
                    return dev.touch(point,*args,**kw)
                if dev.running or page.stopping or expired():blocked()
                dev.taskName='expball'
                own=True
                dev.prepare()
                monitor=_bd_thread.Thread(target=watch,daemon=True)
                monitor.start()
                dev.updateScreen()
                guard()
                if sees(eb.boxfull) or not (sees(eb.menu) or
                      (preview and kind=='sell' and sees(eb.ljbh)) or
                      (preview and kind=='store' and sees(eb.inStore))):
                    raise _BDEmberStop('wrong_page')
                progress('enter')
                if kind=='train':
                    def record(idx,pixels):
                        # Keep only the last 157x52 strip, well below the reply limit.
                        result['trainingSample']=[idx,pixels]
                    result.update(_bd_native_training(eb,targets,stars,progress,preview,trainLimit,record))
                    if preview and result.get('reason')=='preview':raise _BDEmberPreview()
                else:
                    full=eb.sell(SS=False,S4=4 in stars,S5=5 in stars,SWZ=False,
                                 S3=3 in stars,storeMode=kind=='store',AQF=qp)
                    if preview and gate['waiting']:raise _BDEmberPreview()
                    if gate['sent'] or gate['waiting']:raise _BDEmberStop('uncertain')
                    result['full']=bool(full) if kind=='store' else False
                guard()
                if not preview:
                    progress('return')
                    eb.gotoMenu()
                    dev.updateScreen()
                    if sees({'sell':eb.ljbhfm,'store':eb.ljbg,'train':eb.czqh}[kind]):
                        touch(eb.Tclose)
                state='done'
            except _BDEmberPreview:
                state='preview'
                progress('preview')
            except _BDEmberStop as exc:
                result['detail']=str(exc)
            except BaseException as exc:
                detail=str(exc)
                result['detail']=detail[:40] if detail.startswith('train_') and detail.replace('_','').isalnum() else type(exc).__name__[:40]
            finally:
                finished.set()
                try:
                    if own:
                        if 'monitor' in locals() and monitor.is_alive():monitor.join(2)
                        try:
                            if getattr(dev,'holdPos',False):dev.release()
                        finally:dev.stop()
                except Exception:
                    state='failed'
                    result['detail']='release'
                finally:
                    try:
                        # This job held _bd_lock throughout. The script watchdog
                        # could not observe device.running, and the host could not
                        # refresh its lease. Start counting idle time at handoff.
                        lease=globals().get('_bd_script')
                        if own and lease and lease['page'] is page and page.SS is lease['patch']:
                            lease['last']=_bd_time.monotonic()
                    finally:
                        _bd_lock.release()
                        result['state']=state
        _bd_thread.Thread(target=run,daemon=True).start()
        started=True
        return dict(result,success=True)
    finally:
        if not started:_bd_lock.release()

def _bd_ember_native_compat():
    return dict(_bd_compat(),emberNative=1 if globals().get('_bd_build')=='3.96' else 0,emberTrainLimit=1,emberTotalLimit=1)
CommandDispatcher.HANDLERS.update(bond_ember_start=_bd_ember_start,
    bond_ember_status=_bd_ember_info,bond_ember_stop=lambda token:_bd_ember_info(token,True),
    bond_compat=_bd_ember_native_compat)
"""

# Reconstruct the prior companion signature only for read-only compatibility
# and unlimited jobs. A bounded job always requires the new capability.
PRE_QUOTA_EXTENSION=''.join(line for line in EXTENSION.splitlines(True)
                            if not line.rstrip().endswith('# quota')).replace(',inventoryLimit=0','').replace(',emberTotalLimit=1','')

_NAMES = {'train':'从者强化','store':'存入保管室','sell':'灵基变还'}
_STAGES = {'prepare':'准备','enter':'进入列表','filter':'设置筛选','layout':'排序和调整卡片大小',
           'list_decision':'打开确认清单','commit':'执行','receipt':'接收回执','return':'返回关卡',
           'preview':'停在确认页','train_find':'寻找从者','train_selected':'已选从者',
           'train_review':'使用游戏推荐','train_confirm':'确认强化','train_reached':'达到目标',
           'train_next':'本批强化结束',
           'train_reopen':'等待强化按钮就绪，继续打开确认框',
           'train_capped':'到达当前等级上限','train_empty':'暂无可用种火',
           'train_trim':'按剩余限额缩减推荐素材','train_budget':'本次强化达到张数上限',
           'train_trim_failed':'未能缩减本批素材，未提交本批强化',
           'train_material':'自动推荐中存在无法识别的素材，请只勾选四、五星种火',
           'train_stars':'推荐种火的星级不在允许范围内','train_receipt':'确认页素材与本批推荐不符',
           'quota_gesture':'未确认 BBC 的受限拖选范围，未提交本批','quota_count':'无法确认已选张数在剩余额度内，未提交本批',
           'quota_unverified':'本批选中数与剩余额度不符，未重复提交','quota_end':'本次满仓额度已用完，未提交下一批'}
_RANGES = {'sell':([3],[4],[4,5]),'store':([5],[4,5]),'train':([4,5],),'both':([3],[4],[4,5])}


def policy(o):
    from device import require
    mode=o.get('mode')
    keys={'mode','stars','limit','authorized','nativeBBC'}
    if mode in ('sell','both'):
        keys.add('qpOverflow')
        require(type(o.get('qpOverflow'))==bool,'请设置 QP 溢出时是否允许贩卖。')
    if mode=='both':
        keys.add('storeStars')
        require(type(o.get('storeStars')) is list and o['storeStars'] in _RANGES['store']
                and all(type(n)==int for n in o['storeStars']),'请单独选择保管室的星级范围。')
    if 'trainFirst' in o:
        require(o['trainFirst'] is True and mode in ('both','store') and o.get('trainAuthorized') is True,
                '优先强化需要选择存放并授权强化。')
        keys.add('trainFirst')
    # Previous native profiles used limit=0 and a training-only cap. Migrate
    # it to the shared allowance without ever relaxing either of two inputs.
    if 'trainLimit' in o:
        require(o.get('trainAuthorized') is True and type(o['trainLimit']) is int and 0<=o['trainLimit']<=99999
                and type(o.get('limit')) is int and o['limit'] in (0,o['trainLimit']),
                '旧版强化上限与满仓处理上限不一致，请重新设置。')
        o=dict(o)
        o['limit']=o.pop('trainLimit')
    require(set(o) in (keys,keys|{'trainAuthorized'}) and o.get('nativeBBC') is True and
            type(mode)==str and mode in _RANGES and type(o.get('limit'))==int and 0<=o['limit']<=99999 and
            type(o.get('stars'))==list and o['stars'] in _RANGES[mode] and all(type(n)==int for n in o['stars']) and
            type(o.get('authorized'))==bool and type(o.get('trainAuthorized',False))==bool,
            'BBC 种火策略无效，请重新选择处理范围。')
    require(mode not in ('sell','both') or o['authorized'],'请先同意 BBC 按所选范围批量变还种火。')
    require(mode!='train' or o.get('trainAuthorized') is True,'请先授权 BBC 强化。')
    import copy
    return copy.deepcopy(o)


def check_version(train_limit=0,*,total_limit=0):
    import bridge
    info=bridge._request('bond_compat')
    if info.get('bbcVersion')!='3.96' or info.get('emberNative')!=1:
        raise RuntimeError('请保存脚本、从托盘退出旧 BBC，再用新版手帐启动 BBC 3.96 助战版。原生种火任务未启动。')
    if train_limit and info.get('emberTrainLimit')!=1:
        raise RuntimeError('当前联动不支持强化限额。请保存脚本并退出旧助战版，再由新版手帐启动，未消耗素材。')
    if total_limit and (info.get('emberTotalLimit')!=1 or info.get('emberTrainLimit')!=1):
        raise RuntimeError('当前联动不支持满仓处理总上限。请保存脚本、从托盘退出旧助战版，再用新版手帐启动。未处理种火。')


def run(dev,kind,stars,targets=(),*,preview=False,qp=False,train_limit=0,inventory_limit=0):
    with widget_events.scoped(kind if kind in _NAMES else None,keep_on_error=True):
        return _delegate(dev,kind,stars,targets,preview=preview,qp=qp,train_limit=train_limit,inventory_limit=inventory_limit)


def _read_level_strip(pixels):
    """Local telemetry only. Never use these digits to decide what BBC does."""
    import base64,re
    import cv2,numpy as np
    import lantern
    if not isinstance(pixels,str) or len(pixels)!=((52*157+2)//3)*4:return
    gray=np.frombuffer(base64.b64decode(pixels,validate=True),dtype=np.uint8).reshape(52,157)
    image=cv2.cvtColor(gray,cv2.COLOR_GRAY2BGR)
    for text,score in lantern.read(image,[[3,0,150,52],[0,0,157,52]]):
        pair=re.fullmatch(r'([1-9]\d{0,2})/([1-9]\d{0,2})',text.replace(' ',''))
        if pair and score>=.9 and int(pair[1])<=int(pair[2])<=120:
            return int(pair[1])


def _record_level(dev,sid,name,level):
    save=vars(dev).get('save_training_level')
    if callable(save):
        try:
            if save(sid,level) is False:return
        except Exception:
            dev.log(f'{name} 强化等级未能写入，继续运行，等待新抓包校准。')
            return
    dev.log(f'BBC 强化后等级 · {name} Lv.{level}。')


def _observe_partial(dev,sid,name,pixels):
    # Do not block the BBC heartbeat while the local OCR model starts up.
    try:level=_read_level_strip(pixels)
    except Exception:level=None
    if level:
        _record_level(dev,sid,name,level)
    else:
        dev.log(f'{name} 本次未读到新等级，沿用上次记录，继续运行。')


def _observe_levels(dev,targets,reply,seen):
    levels=reply.get('trainingLevels')
    missing=reply.get('trainingUnread')
    for i,t in enumerate(targets):
        lv=levels.get(str(i)) if type(levels) is dict else None
        name=t.get('name') or '#'+str(t['id'])
        if type(lv) is int and 1<=lv<=120:
            if lv<=seen.get(i,0):continue
            seen[i]=lv
            _record_level(dev,t['id'],name,lv)
        elif type(missing) is list and i in missing and i not in seen:
            seen[i]=0
            sample=reply.get('trainingSample')
            if (type(sample) is list and len(sample)==2 and type(sample[0]) is int and
                    sample[0]==i and type(sample[1]) is str and len(sample[1])<=11000):
                import threading
                try:
                    threading.Thread(target=_observe_partial,args=(dev,t['id'],name,sample[1]),
                                     name='training-level',daemon=True).start()
                    continue
                except RuntimeError:pass
            dev.log(f'{name} 本次未读到更高等级，沿用上次记录，继续运行。')


def _delegate(dev,kind,stars,targets=(),*,preview=False,qp=False,train_limit=0,inventory_limit=0):
    import bridge
    from device import require
    require(kind in _NAMES and type(preview)==bool and not dev.cancelled(),'未启动种火处理。')
    if hasattr(dev,'active'):
        require(dev.active and dev.confirmed and preview,'测试器只允许明确授权后的种火预览。')
    require(type(train_limit) is int and 0<=train_limit<=99999 and (not train_limit or kind=='train'),
            '本次强化限额无效。')
    require(type(inventory_limit) is int and 0<=inventory_limit<=99999 and (not inventory_limit or kind in ('store','sell')),
            '本次存放或变还额度无效。')
    check_version(train_limit,total_limit=inventory_limit)
    cfg=dev.guard()
    token=secrets.token_hex(16)
    args=dict(kind=kind,stars=stars,targets=[dict(id=t['id'],level=t['level']) for t in targets],
              expected=bridge.config_id(cfg),token=token,preview=preview,permit='preview' if preview else kind,qp=qp)
    label='BBC 搓丸子 · '+_NAMES[kind]
    if train_limit:
        args['trainLimit']=train_limit
    if inventory_limit:
        args['inventoryLimit']=inventory_limit
    dev.log(label+(' · 仅预览，禁止提交。' if preview else ' · 已交给 BBC 操作。'))
    require(not dev.cancelled(),'已请求暂停。')
    last=None
    level_seen={}
    deadline=time.monotonic()+300
    stage=None
    cancelled=False
    previous=dev.bbc_active
    dev.bbc_active=True
    try:
        # Start is never replayed. A lost response can only be followed by a status query.
        try:r=bridge._request('bond_ember_start',args)
        except bridge.ReadInterrupted:r=bridge._request('bond_ember_status',dict(token=token))
        while True:
            require(r.get('kind')==kind and r.get('state') in ('working','done','preview','failed'),
                    'BBC 种火任务回执不匹配。')
            stage=r.get('stage','')
            if kind=='train' and not preview:
                _observe_levels(dev,targets,r,level_seen)
            key=stage,r.get('batches'),r.get('steps')
            if last!=key:
                if not last or last[:2]!=key[:2]:
                    suffix=f' · 已回执 {key[1]} 批'
                    if kind=='train':
                        suffix=f' · 本次使用 {r["used"]} 张种火' if 'used' in r else ''
                    elif inventory_limit and type(r.get('used')) is int:
                        suffix=f' · 已处理 {r["used"]}/{inventory_limit} 张'
                    dev.log(f'{label} · {_STAGES.get(stage,stage)}{suffix}。')
                last=key
                deadline=time.monotonic()+180
            if r['state']!='working':break
            cancelled=dev.cancelled()
            require(not cancelled,'已请求停止 BBC 种火任务。')
            require(time.monotonic()<deadline,'BBC 种火处理长时间没有进展。')
            # BBC owns every native ember screen. An ADB screenshot can take
            # longer than the native keepalive, even if its failure is caught.
            # Poll the receipt only. Capture a failure page below when needed.
            time.sleep(.45)
            r=bridge._request('bond_ember_status',dict(token=token))
        if r.get('detail')=='QPFull':
            raise RuntimeError('已达到 QP 上限，BBC 按设置暂停贩卖。请核对游戏提示，或启用「QP 溢出时仍允许贩卖」。')
        detail=r.get('detail','unknown')
        require(r['state']!='failed',f'{label}在「{_STAGES.get(stage,stage)}」中断（{_STAGES.get(detail,detail)}）。请核对游戏画面。')
        require(preview or r['state']=='done','BBC 未完成种火任务。')
        if train_limit:
            require(type(r.get('used')) is int and 0<=r['used']<=train_limit,'BBC 强化消耗回执与本次限额不符。')
        if inventory_limit:
            require(type(r.get('used')) is int and 0<=r['used']<=inventory_limit and
                    type(r.get('batches')) is int and 0<=r['batches']<=r['used']<=21*r['batches'],
                    'BBC 存放或变还张数回执与本次额度不符，未继续处理。')
    except BaseException:
        try:bridge._request('bond_ember_stop',dict(token=token))
        except RuntimeError:pass
        if stage is not None and not cancelled:
            # Capture only a real failure of this job, including a stalled
            # receipt or QP limit. Never mask the original error or retry it.
            try:
                _,frame,_=dev.snap()
                import diagnostics
                diagnostics.ember_failure(kind,stage,frame,dev)
            except Exception:pass
        raise
    finally:
        dev.bbc_active=previous
    dev.guard()
    return r


def process(dev,opts,targets,verify):
    from device import require
    from embers import completed_targets
    opts=policy(opts)
    require(bool(targets)==opts.get('trainAuthorized',False),'BBC 强化名单与授权不一致。')
    done=completed_targets(dev)
    mode=opts['mode']
    limit=opts['limit']
    counts=dict(train=0,store=0,sell=0)
    if limit:
        if mode!='train':check_version(total_limit=limit)
        dev.log(f'每次满仓合计最多处理 {limit} 张种火，强化、存放和变还共用。')
    def exhausted():
        return bool(limit and sum(counts.values())>=limit)
    def delegate(kind,stars,*args,**kwargs):
        remaining=limit-sum(counts.values())
        if limit:
            # A zero limit means unlimited to BBC. Never dispatch zero when
            # the last card of a finite allowance was already consumed.
            require(remaining>0,'本次满仓处理额度已用完。')
            kwargs['train_limit' if kind=='train' else 'inventory_limit']=remaining
        result=run(dev,kind,stars,*args,**kwargs)
        if limit:
            count=result.get('used')
            require(type(count) is int and 0<=count<=remaining,'BBC 未提供可信的处理张数，未继续处理。')
            counts[kind]+=count
            dev.log(f"{_NAMES[kind]} {count} 张 · 本次满仓合计 {sum(counts.values())}/{limit} 张。")
        # While returning, a recovery hint must know that BBC has already
        # committed this step. Never re-enter training, storage or sale here.
        following='resume'
        if not exhausted():
            if kind=='train' and train_first and mode in ('store','both') and not vars(dev).get('_storage_full'):
                following='store'
            elif kind=='store' and result.get('full') and not train_first and todo:
                following='train'
            elif mode in ('sell','both') and (kind=='train' or kind=='store' and result.get('full')):
                following='sell'
        dev._ember_return=dict(kind=kind,following=following,limit=limit,counts=dict(counts))
        try:verify()
        finally:vars(dev).pop('_ember_return',None)
        return result
    batches=0
    def store_if_possible():
        if exhausted() or mode not in ('store','both') or vars(dev).get('_storage_full'):return 0
        r=delegate('store',opts.get('storeStars',opts['stars']))
        if r['full']:
            dev._storage_full=True
            dev.log('BBC 已报告保管室满，本轮后续处理跳过存放。')
        return r['batches']
    def after_storage():
        return mode not in ('both','store') or vars(dev).get('_storage_full')
    train_first=opts.get('trainFirst',False)
    todo=[t for t in targets if (t['id'],t['level']) not in done]
    if not train_first:batches+=store_if_possible()
    used=0
    if todo and not exhausted() and (train_first or after_storage()):
        r=delegate('train',[4,5],todo)
        for i in r['completed']:
            done.add((todo[i]['id'],todo[i]['level']))
        used=r['used']
        dev.log(f'BBC 已强化消耗 {used} 张种火，{len(done)} 位从者本轮不再尝试。')
    if train_first:batches+=store_if_possible()
    if not exhausted() and after_storage() and mode in ('sell','both'):
        r=delegate('sell',opts['stars'],qp=opts['qpOverflow'])
        batches+=r['batches']
    require(used or batches,'BBC 没有可处理的种火。请检查筛选、锁定状态和保管室容量。')
    if limit:
        suffix='达到上限，本次不再处理。' if exhausted() else ''
        dev.log(f"BBC 种火处理完成，强化 {counts['train']} 张、存放 {counts['store']} 张、变还 {counts['sell']} 张，合计 {sum(counts.values())}/{limit} 张。{suffix}已回到原关卡。")
    else:
        dev.log(f'BBC 种火处理完成，强化 {used} 张，存放或变还 {batches} 批，已回到原关卡。')
