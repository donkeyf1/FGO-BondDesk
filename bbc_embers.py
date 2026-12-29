"""BBC 3.96 种火任务。手帐只委派策略和观察结果，不传坐标。"""
import secrets
import time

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

def _bd_ember_start(kind,stars,targets,preview,expected,token,permit,qp,trainLimit=0):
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
                if stage.startswith('train_material_slot'):
                    result['materialHint']=stage[15:47]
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
                class EmberOnly(ExpBall):
                    @property
                    def touch(self):return touch
                eb=EmberOnly.__new__(EmberOnly)
                eb.page=page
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
                            gate['sent']=True
                            progress('commit')
                        elif point is eb.Tselljd:
                            if gate['sent']:blocked()
                            gate['waiting']=True
                            progress('list_decision')
                        elif point is eb.Tljbhclose or point is eb.TstoreClose:
                            if not gate['sent'] and (result['stage']!='receipt' or
                                    not sees(eb.ljbhclose if kind=='sell' else eb.storeClose)):blocked()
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
                    result.update(_bd_native_training(eb,targets,stars,progress,preview,trainLimit))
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
                    _bd_lock.release()
                    result['state']=state
        _bd_thread.Thread(target=run,daemon=True).start()
        started=True
        return dict(result,success=True)
    finally:
        if not started:_bd_lock.release()

def _bd_ember_native_compat():
    return dict(_bd_compat(),emberNative=1 if globals().get('_bd_build')=='3.96' else 0,emberTrainLimit=1)
CommandDispatcher.HANDLERS.update(bond_ember_start=_bd_ember_start,
    bond_ember_status=_bd_ember_info,bond_ember_stop=lambda token:_bd_ember_info(token,True),
    bond_compat=_bd_ember_native_compat)
"""


_NAMES = {'train':'从者强化','store':'存入保管室','sell':'灵基变还'}
_STAGES = {'prepare':'准备','enter':'进入列表','filter':'设置筛选','layout':'排序和调整卡片大小',
           'list_decision':'打开确认清单','commit':'执行','receipt':'接收回执','return':'返回关卡',
           'preview':'停在确认页','train_find':'寻找从者','train_selected':'已选从者',
           'train_review':'核对种火','train_confirm':'确认强化','train_reached':'达到目标',
           'train_capped':'到达当前等级上限','train_empty':'暂无可用种火',
           'train_trim':'按剩余限额缩减推荐素材','train_budget':'本次强化达到张数上限',
           'train_trim_failed':'未能缩减本批素材，未提交本批强化',
           'train_material':'自动推荐中存在无法识别的素材，请只勾选四、五星种火',
           'train_stars':'推荐种火的星级不在允许范围内','train_receipt':'确认页素材与本批推荐不符'}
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
    if 'trainLimit' in o:
        require(o.get('trainAuthorized') is True and type(o['trainLimit']) is int and 0<=o['trainLimit']<=99999,
                '每次满仓的强化限额须为 1 至 99999 张，留空不限。')
        keys.add('trainLimit')
    require(set(o) in (keys,keys|{'trainAuthorized'}) and o.get('nativeBBC') is True and
            type(mode)==str and mode in _RANGES and type(o.get('limit'))==int and o['limit']==0 and
            type(o.get('stars'))==list and o['stars'] in _RANGES[mode] and all(type(n)==int for n in o['stars']) and
            type(o.get('authorized'))==bool and type(o.get('trainAuthorized',False))==bool,
            'BBC 种火策略无效，请重新选择处理范围。')
    require(mode not in ('sell','both') or o['authorized'],'请先同意 BBC 按所选范围批量变还种火。')
    require(mode!='train' or o.get('trainAuthorized') is True,'请先授权 BBC 强化。')
    import copy
    return copy.deepcopy(o)


def check_version(train_limit=0):
    import bridge
    info=bridge._request('bond_compat')
    if info.get('bbcVersion')!='3.96' or info.get('emberNative')!=1:
        raise RuntimeError('请保存脚本、从托盘退出旧 BBC，再用新版手帐启动 BBC 3.96 助战版。原生种火任务未启动。')
    if train_limit and info.get('emberTrainLimit')!=1:
        raise RuntimeError('当前联动不支持强化限额。请保存脚本并退出旧助战版，再由新版手帐启动，未消耗素材。')


def run(dev,kind,stars,targets=(),*,preview=False,qp=False,train_limit=0):
    import bridge
    from device import require
    require(kind in _NAMES and type(preview)==bool and not dev.cancelled(),'未启动种火处理。')
    if hasattr(dev,'active'):
        require(dev.active and dev.confirmed and preview,'测试器只允许明确授权后的种火预览。')
    require(type(train_limit) is int and 0<=train_limit<=99999 and (not train_limit or kind=='train'),
            '本次强化限额无效。')
    check_version(train_limit)
    cfg=dev.guard()
    token=secrets.token_hex(16)
    args=dict(kind=kind,stars=stars,targets=[dict(id=t['id'],level=t['level']) for t in targets],
              expected=bridge.config_id(cfg),token=token,preview=preview,permit='preview' if preview else kind,qp=qp)
    label='BBC 搓丸子 · '+_NAMES[kind]
    if train_limit:
        args['trainLimit']=train_limit
        dev.log(f'本次满仓强化名单合计最多使用 {train_limit} 张种火。')
    dev.log(label+(' · 仅预览，禁止提交。' if preview else ' · 已交给 BBC 操作。'))
    require(not dev.cancelled(),'已请求暂停。')
    last=None
    deadline=time.monotonic()+300
    capture=0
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
            key=stage,r.get('batches'),r.get('steps')
            if last!=key:
                if not last or last[:2]!=key[:2]:
                    suffix=f' · 已回执 {key[1]} 批'
                    if kind=='train':
                        suffix=f' · 本次使用 {r["used"]} 张种火' if 'used' in r else ''
                    dev.log(f'{label} · {_STAGES.get(stage,stage)}{suffix}。')
                last=key
                deadline=time.monotonic()+180
            if r['state']!='working':break
            require(not dev.cancelled(),'已请求停止 BBC 种火任务。')
            require(time.monotonic()<deadline,'BBC 种火处理长时间没有进展。')
            if time.monotonic()>=capture:
                dev.snap()
                capture=time.monotonic()+2
            time.sleep(.45)
            r=bridge._request('bond_ember_status',dict(token=token))
        if r.get('detail')=='QPFull':
            raise RuntimeError('已达到 QP 上限，BBC 按设置暂停贩卖。请核对游戏提示，或启用「QP 溢出时仍允许贩卖」。')
        hint=str(r.get('materialHint',''))[:32] if stage=='train_material' else ''
        if hint:dev.log(f'强化素材识别位置与分数 {hint}')
        require(r['state']!='failed',f'{label}在「{_STAGES.get(stage,stage)}」中断（{r.get("detail","unknown")}）。请核对游戏画面。')
        require(preview or r['state']=='done','BBC 未完成种火任务。')
        if train_limit:
            require(type(r.get('used')) is int and 0<=r['used']<=train_limit,'BBC 强化消耗回执与本次限额不符。')
    except BaseException:
        try:bridge._request('bond_ember_stop',dict(token=token))
        except RuntimeError:pass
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
    used=batches=0
    if mode in ('store','both') and not vars(dev).get('_storage_full'):
        r=run(dev,'store',opts.get('storeStars',opts['stars']))
        verify()
        batches+=r['batches']
        if r['full']:
            dev._storage_full=True
            dev.log('BBC 已报告保管室满，本轮后续处理跳过存放。')
    # Storage has priority while it has room.
    can_use=mode not in ('both','store') or vars(dev).get('_storage_full')
    todo=[t for t in targets if (t['id'],t['level']) not in done]
    if can_use and todo:
        limit=opts.get('trainLimit',0)
        r=run(dev,'train',[4,5],todo,train_limit=limit)
        verify()
        for i in r['completed']:
            done.add((todo[i]['id'],todo[i]['level']))
        used=r['used']
        dev.log(f'BBC 已强化消耗 {used} 张种火，{len(done)} 位从者本轮不再尝试。')
        if limit and used==limit:
            dev.log('本次强化限额已用完，未达标的从者下次满仓继续。存放和变还仍按各自设置执行。')
    if can_use and mode in ('sell','both'):
        r=run(dev,'sell',opts['stars'],qp=opts['qpOverflow'])
        verify()
        batches+=r['batches']
    require(used or batches,'BBC 没有可处理的种火。请检查筛选、锁定状态和保管室容量。')
    dev.log(f'BBC 种火处理完成，强化 {used} 张，存放或变还 {batches} 批，已回到原关卡。')
