"""规划器的本机周回接口。仅在用户点击启动并确认后调用已有引擎。"""
from collections import deque
import diagnostics
import re, threading, time, csv, os, secrets
import batchcfg, scriptbank, embers
import bridge, engine, local_data as pd, planbundle, runner, stagegoals, lineup
import deskcfg as dc
import widget_events
import widget_control
from widget_status import RunDisplay
from device import require
captures=pd.Captures()
KEY=re.compile('[0-9a-f]{24}')
PROFILE=re.compile('[0-9a-f]{24}|')
def valid(v,rule):
    return isinstance(v,str) and rule.fullmatch(v)
def byplan(k):
    require(valid(k,KEY),'请先计算并选定方案。')
    return pd.DATA/(k+'.json')
def info(k):
    return pd.load(engine.STORE/(k+'.json'),{})
def history(k):
    return pd.load(byplan(k),dict(intervals=[],modified=0))
def save_run(k,lo,hi,rows=None):
    rec=history(k)
    require(not rec.get('cuts') or lo>rec['cuts'][-1]['end'],'本段已提前完成，不能重复计入。')
    if rec['intervals'] and rec['intervals'][-1][1]+1>=lo:
        a,b=rec['intervals'][-1]
        require(hi>b,'本局已计入，请先核对进度。')
        rec['intervals'][-1]=[a,hi]
    else:rec['intervals'].append([lo,hi])
    if rows:rec.setdefault('scores',{})[str(hi)]=rows
    rec['modified']=int(time.time())
    rec.setdefault('settledAt',{})[str(hi)]=rec['modified']
    pd.write(byplan(k),rec)

def save_extra(k,at,ordinal,rows,sid):
    rec=history(k)
    require(rec['intervals'] and rec['intervals'][-1][1]==at,'补刷未关联已结算段末。')
    extra=rec.setdefault('extras',{}).setdefault(str(at),[])
    require(len(extra)+1==ordinal,'补刷记录有变化，未重复入账。')
    rec['modified']=int(time.time())
    extra.append(dict(id=sid,rows=rows,stamp=rec['modified']))
    pd.write(byplan(k),rec)


def update_rows(k,n,rows,ordinal=0,sid=None):
    """仅替换当前战果的五列。保留结算时间，避免抓包校准后重新计入旧局。"""
    if rows is not None:
        if not isinstance(rows,list) or len(rows)!=5:return False
        for pair in rows:
            if pair is not None and not (isinstance(pair,list) and len(pair)==2 and
                    cap(pair[0],1,602000) and cap(pair[1],1,9999999)):return False
        if not any(rows):rows=None
    rec=history(k)
    if not rec['intervals'] or rec['intervals'][-1][1]!=n:return False
    extras=rec.get('extras',{}).get(str(n),[])
    if ordinal!=len(extras):return False
    if ordinal:
        if extras[-1].get('id')!=sid:return False
        target,key=extras[-1],'rows'
    else:
        target,key=rec.setdefault('scores',{}),str(n)
    if target.get(key)==rows:return False
    if rows is None:target.pop(key,None)
    else:target[key]=rows
    rec['scoreRevision']=rec.get('scoreRevision',0)+1
    pd.write(byplan(k),rec)
    return True

def save_cut(k,after,end,targets):
    rec=history(k)
    require(rec['intervals'] and rec['intervals'][-1][1]==after and after<end and targets
            and (not rec.get('cuts') or rec['cuts'][-1]['end']<after),
            '提前达标与结算记录不一致，请核对。')
    rec.setdefault('cuts',[]).append(dict(after=after,end=end,targets=list(targets.items())))
    rec['modified']=int(time.time())
    pd.write(byplan(k),rec)

def save_supply(k,snapshot):
    # 回调按同一任务启动前的基数生成绝对值。必须重读进度，避免覆盖其他结算字段。
    rec=history(k)
    previous=rec.get('supply',{})
    if previous==snapshot:return
    # 实测补给可能先于结算。预估、待确认和 AP 余量变动不刷新实耗时间。
    def observed(data):
        fruit=data.get('observed',{} if data.get('estimated') else data.get('fruit',{}))
        return data.get('stones',0)+sum(fruit.values())
    stamp=int(time.time())
    if observed(snapshot)>observed(previous):rec['supplyModified']=stamp
    supply.record_delta(rec,previous,snapshot,stamp)
    rec['supply']=snapshot
    pd.write(byplan(k),rec)

def save_training_level(k,sid,level):
    """Keep experience levels separate from bond levels and battle counts."""
    if not (type(sid) is int and 0<sid<100000000 and type(level) is int and 1<=level<=120):
        return False
    rec=history(k)
    values=rec.setdefault('trainingLevels',{})
    if values.get(str(sid),{}).get('level',0)>=level:return False
    stamp=int(time.time())
    values[str(sid)]=dict(level=level,stamp=stamp)
    rec['trainingModified']=stamp
    pd.write(byplan(k),rec)
    return True


def save_level(k,run_number,sid,level):
    if type(sid) is str and sid.isascii() and sid.isdigit() and len(sid)<=10:sid=int(sid)
    if not (type(run_number) is int and run_number>0 and type(sid) is int and sid>0
            and type(level) is int and 1<=level<=15):return False
    rec=history(k)
    if not any(lo<=run_number<=hi for lo,hi in rec['intervals']):return False
    changes=rec.setdefault('levels',{}).setdefault(str(run_number),[])
    if [sid,level] in changes:return False
    changes.append([sid,level])
    rec['modified']=int(time.time())
    pd.write(byplan(k),rec)
    return True

def cap(n,lo,hi):
    return type(n) is int and lo<=n<=hi

def form_reminders(bundle,first,last,own):
    """汇总本次实际运行区间，重复形象仅显示一次。"""
    seen=set()
    out=[]
    for step in bundle['steps']:
        if step['end']<first or step['start']>last:continue
        for s in step['slots']:
            if own and not s.get('id'):continue
            form=s.get('form') or ''
            rule=s.get('condition') or ''
            key=(s.get('id'),s['name'],form,rule)
            if not (form or rule) or key in seen:continue
            seen.add(key)
            out.append(dict(name=s['name'],form=form,condition=rule,first=max(step['start'],first)))
    return out

import supply
from release_update import Updates

class Jobs:
    def __init__(self):
        self.lock=threading.RLock()
        self.updates=Updates(dc.VERSION,dc.USER)
        self.display=RunDisplay(dc.USER, action=self.widget_action)
        self.control=None
        self.plans={}
        self.busy=False
        self.active=''
        self.line=''
        self.job=''
        self.mode=''
        self.title=''
        self.logs=deque(maxlen=120)
        self.stop=threading.Event()
        self.failed=False
        self.last=time.monotonic()
        self.pause_dialogs=0
        self.exiting=False
        self.ticket=None
        self.picking=False
        self.launching=False
    def working(self):
        with self.lock:
            return bool(self.busy or self.picking or self.launching or dc.installer.state['busy']
                        or self.pause_dialogs)

    def widget_action(self,action,snapshot):
        # 菜单展开后可能已切到新任务。只接受打开菜单时的自动周回。
        with self.lock:
            if (self.exiting or self.mode!='auto' or not self.job or snapshot.get('job')!=self.job
                    or snapshot.get('key')!=self.active):
                return
            if action=='resume' and not self.busy:
                self.display.request_resume()
            elif self.busy and self.control and self.control.request(action):
                if action=='now':
                    self.stop.set()
                    self.line='已请求立即暂停，正在等待 BBC 停止。'
                elif action=='after':
                    self.line='已预约本局结束后暂停，未出击时将在下一次出击前暂停。'
                else:
                    self.line='已取消本局结束后暂停，继续周回。'
                self.log(self.line)

    def in_use(self):
        # 浏览器在后台可能长时间不再轮询。等待玩家查看暂停提醒期间仍需提供存档和日志。
        with self.lock:
            return self.working() or time.monotonic()-self.last<180

    def request_exit(self):
        # 使用与手动暂停相同的取消信号，让任务自行归还 BBC 脚本并写完回执。
        with self.lock:
            self.exiting=True
            self.updates.close()
            self.ticket=None
            self.stop.set()
            if dc.installer.state['busy']:dc.installer.cancel.set()

    def finishing(self):
        # 已弹出的暂停提醒和未提交的目录选择框均不应使主进程常驻。
        with self.lock:
            return self.busy or self.launching or dc.installer.state['busy']

    def notify_pause(self,text):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0,text+'\n请确认 BBC 已停止。返回规划器核对后再继续。',
                                           '羁绊周回已暂停',0x40030)
        except Exception:pass
        finally:
            with self.lock:
                self.last=time.monotonic()
                self.pause_dialogs-=1

    def log(self,msg):
        diagnostics.message(msg)
        with self.lock:
            self.logs.append(time.strftime('%H:%M:%S')+'  '+str(msg)[:1000])
            if self.busy and str(msg).startswith(('BBC 仍在运行','BBC 正在处理行动力','本段目标已满绊','准备第','换段准备','BBC 正在','BBC 已选完','BBC 已接管','正在选择第','已向 BBC','已逐位','正在核对','已核对 BBC 连续')):
                self.line=str(msg)[:140]
    def register(self,d):
        session=d.get('session','')
        profile=d.get('profile','')
        require(valid(profile,PROFILE),'登录数据标记无效。')
        require(valid(session,KEY),'方案会话信息无效。')
        b=planbundle._validate(d['bundle'])
        b['_goals']=stagegoals.validate(b,d.get('stageGoals',[]))
        b['_session']=session+'-'+profile
        b['_profile']=profile
        b['_manual']=d.get('manual') is True
        k=engine.key(b)
        if profile:
            require(cap(d.get('stamp'),1400000000,10**11),'登录时间无效。')
            b['_snapshot']=d['stamp']
        with self.lock:
            if len(self.plans)>=10 and k not in self.plans:
                del self.plans[next(p for p in self.plans if p!=self.active)]
            self.plans[k]=(b,profile)
            return dict(key=k,**self.progress(k))
    def progress(self,k):
        with self.lock:
            if not valid(k,KEY):return {}
            profile=self.plans[k][1] if k in self.plans else None
            return dict(saved=info(k),history=history(k),known=k in self.plans,receipts=pd.confirmed(profile) if profile else [])
    def status(self,k):
        with self.lock:
            return dict(busy=self.busy,active=self.active,job=self.job,mode=self.mode,
                        widget=self.display.state(),
                        supply=self.meter.stats() if self.active==k and getattr(self,'meter',None) else None,
                        title=self.title,message=self.line,logs=list(self.logs),failed=self.failed,**self.progress(k))
    def preflight(self,d):
        with self.lock:
            require(not self.busy and not self.picking and not self.launching and not dc.installer.state["busy"],'已有任务正在执行或文件选择窗口未关闭。')
            self.ticket=None
            dc.configure()
            k=d.get('key')
            require(k in self.plans,'连接已重置，请重新选择方案。')
            b,profile=self.plans[k]
            own=d.get('ownOnly',True)
            require(type(own) is bool,'编队核对开关无效。')
            # 仅绑定本次确认。切换核对策略不应改变方案标识或清空结算历史。
            selected=lineup.normalize(d.get('fixedSlots'))
            exact=d.get('strictSlots',False)
            require(type(exact) is bool,'站位设置无效。')
            b=dict(b,_own_only=own,_fixed=selected,_strict_slots=exact)
            b['_embers']=embers.policy(d.get('embers') if d.get('mode')=='auto' else None)
            import training
            b['_training']=training.targets(d.get('training') if d.get('mode')=='auto' else None)
            if b['_embers']['mode']=='train':require(b['_training'],'请选择强化目标。')
            if b['_training']:require(b['_embers']['mode']!='stop','请设置满仓处理方式。')
            require(b['_embers']['mode']=='stop' or b['_embers'].get('nativeBBC'),
                    '种火处理方式已更新，请重新打开手帐选择 BBC 处理范围并授权。')
            if b['_embers'].get('nativeBBC'):
                require(bool(b['_training'])==b['_embers'].get('trainAuthorized',False),'请重新核对 BBC 强化名单并授权。')
                import bbc_embers
                if b['_embers'].get('limit'):
                    bbc_embers.check_version(total_limit=b['_embers']['limit'])
                else:
                    bbc_embers.check_version()
            if b['_embers']['mode']!='stop':
                require(dc.status()['ocr'],'自动处理种火需要本机文字识别组件，请先在设置中获取资源。')
            first,last=d['first'],d['last']
            require(cap(first,1,b['runs']) and cap(last,first,b['runs']),'起始局或结束局超出计划。')
            mode=d['mode']
            require(mode in ('check','team','auto'),'不支持的操作。')
            b['_stone']=supply.policy(d.get('stone'),mode)
            if b['_stone']:require(dc.status()['ocr'],'碎石需要本机文字识别组件。')
            early=d.get('endOnCap',False)
            require(type(early) is bool and (not early or mode=='auto'),'提前收段设置无效。')
            b['_end_on_cap']=early
            serial=dc.em.serial(d['serial'])
            require(serial,'请输入本机设备地址或 emulator- 编号。')
            current=info(k)
            pending=current.get('pending') or current.get('state')=='running'
            ack=bool(pending or (current and current.get('next')!=first))
            auto=mode=='auto' and d.get('autoFeed') is True
            require(type(d.get('catchUp',True)) is bool,'补刷开关无效。')
            b['_catch_up']=auto and d.get('catchUp',False)
            verify_first=first
            if mode=='auto':
                if profile and not b['_manual']:
                    latest=captures.latest()
                    require(latest and latest['profile']==profile and latest['stamp']==b.get('_snapshot'),
                            '本机登录数据发生变化，请先同步并重新规划。')
                rec=history(k)
                if rec['intervals']:require(first>rec['intervals'][-1][1],'该局已核实结算，不能重复开战。')
                if rec.get('cuts'):
                    require(first>rec['cuts'][-1]['end'],'该段已经提前满绊，请从下一段开始。')
                b['_extras']=rec.get('extras',{})
                if rec['intervals'] and first==rec['intervals'][-1][1]+1:
                    if b['_catch_up'] and any(f['afterRun']==first-1 and pd.feed_record(profile,f['id'],f.get('level')).get('state')!='done' for f in b['feeds']):
                        verify_first=first-1
                        b['_resume_extra']=True
                    lo=max(first-5,rec['intervals'][-1][0])
                    b['_score_history']={n:rec.get('scores',{}).get(str(n)) for n in range(lo,first)}
                if current.get('state')=='feeds':
                    require(current.get('next')==first,'请先确认当前时点全部梦火并从存档的下一局恢复。')
            batchcfg.associate(b,dict(d,first=verify_first))
            if mode=='auto':
                require(b['_allow_items'] or not any(s['tea'] for s in b['steps'] if s['start']<=last and s['end']>=first),
                        '本段规划需要茶壶。请核对游戏设置并勾选「允许自动使用出击道具」。')
            # 同一账号可能在另一个方案中已开放相同上限。仅计本次仍需执行的节点。
            opened={(str(row['id']),row['level']) for row in pd.confirmed(profile)}
            events=[f for f in b['feeds'] if first-1<=f['afterRun']<=last
                    and (str(f['id']),f.get('level')) not in opened]
            if auto:
                require(profile and dc.status()['ocr'],'自动喂梦火需要已同步的账号及本机文字识别组件。')
                require(all(f.get('level') in range(11,16) for f in events),'计划缺少梦火目标等级。')
            forms=form_reminders(b,verify_first,last if mode=='auto' else first,own)
            b['_forms']=forms
            fixed=support=None
            if exact or selected is not None or b['_auto_slots'] or b['_bindings'] or b['_auto_master'] or b.get('_auto_formations'):
                cfg=bridge.bbc_idle(serial)
                if '_formation_ids' in b:
                    runner.match_scripts(b,cfg,verify_first,last if mode=='auto' else first)
                fixed,sync=runner.validate_range(b,cfg,first-int(bool(b.get('_resume_extra'))),last if mode=='auto' else first)
                support=b['_preview'][0]['support']
                if b['_bindings'] and mode!='check':bridge.scripts_ready()
                if mode=='auto' and sync:bridge.slots_ready()
                b['_script']=bridge.config_id(cfg)
            self.ticket=(secrets.token_hex(16),time.monotonic()+180,k,b,profile,mode,first,last,serial,ack,
                         dict(profile=profile,plan=k) if auto else None,current)
            return dict(ticket=self.ticket[0],stone=b['_stone'],training=b['_training'],catchUp=b['_catch_up'],saved=current,ack=ack,events=events,auto=auto,ownOnly=own,endOnCap=early,
                        title=b['quest']['name'],ap=b['quest'].get('ap'),forms=forms,
                        fixedSlots=selected,locked=fixed,supportSlot=support,bindings=b.get('_preview',[]),allowItems=b['_allow_items'],embers=b['_embers'])
    def start(self,d):
        with self.lock:
            require(not self.exiting,'手帐正在退出。')
            t=self.ticket
            require(not self.busy and not self.picking and not self.launching and not dc.installer.state["busy"] and t and t[0]==d.get('ticket') and time.monotonic()<t[1],
                    '确认已过期或任务已启动，请重新核对。')
            _,_,k,b,profile,mode,first,last,serial,ack,lanterns,current=t
            self.ticket=None
            require(current==info(k),'进度有变化，请重新核对。')
            if mode=='auto' and profile and not b['_manual']:
                latest=captures.latest()
                require(latest and latest['profile']==profile and latest['stamp']==b.get('_snapshot'),
                        '登录数据变化，请先同步后重算。')
            if mode=='auto' and ack:require(d.get('ack') is True,'请先确认战果和梦火状态。')
            if d.get('claimBond') is True:
                require(mode=='auto' and ack and engine.can_claim(current,first)
                        and not engine.feed_message(b,first-1),'此任务不适用牵绊结算补记。')
                b['_claim_bond']=True
            if mode!='check' and b['_forms']:
                require(d.get('formsConfirmed') is True,'请在启动时确认所选局数范围内的战斗形象。')
            if b.get('_training'):require(d.get('trainAck') is True,'本次强化未授权。')
            job=secrets.token_hex(10)
            self.meter=b['_supply']=supply.Meter(b.get('_stone'),d.get('stoneAck'),b['quest'].get('ap')) if mode=='auto' else None
            if self.meter:
                def record_supply(snapshot):
                    with self.lock:
                        # 保存的是方案累计。小窗与网页仅显示当前任务的计数。
                        if self.job==job:self.display.update_supply(self.meter.stats())
                        save_supply(k,snapshot)
                self.meter.start_estimate(d.get('apMax'),d.get('apStart'),
                                          previous=history(k).get('supply'),save=record_supply,
                                          explicit=d.get('apExplicit') is True,first=first,
                                          post_battle=bool(b.get('_claim_bond') and d.get('apAfterClaim') is True))
            b['_forms_ok']=True
            if mode=='auto':prior=history(k)
            self.busy=True
            self.stop=threading.Event()
            self.job=job
            self.active=k
            self.mode=mode
            self.title=b['quest']['name']
            if mode=='auto':
                self.control=b['_pause_control']=widget_control.PauseControl()
                self.display.begin(self.job,k,b.get('runs',last),prior,first,last,d.get('widgetSeed'),
                                   title=self.title,control=self.control,supply=self.meter.stats(),steps=b.get('steps',()))
            else:
                self.control=None
                self.display.invalidate_resume()
            self.logs.clear()
            self.failed=False
            self.line='正在核验 BBC 与模拟器…'
            self.log(f'{self.title} · 第 {first} 至 {last} 局')
            self.log('仅核对自有编队，保留助战位置，跳过助战从者和礼装。' if b['_own_only']
                     else '同时核对助战从者和礼装。')
            @widget_events.bind(self.display if mode=='auto' else None)
            def work():
                diagnostics.start(mode,b,first,last)
                failed=False
                try:
                    import disk_health
                    for note in disk_health.warnings():self.log(note)
                    if mode=='auto' or b['_fixed'] is not None or b.get('_script'):
                        bridge.select_device(serial)
                        cfg=bridge.bbc_idle()
                        if b.get('_script') and bridge.config_id(cfg)!=b['_script']:
                            raise RuntimeError('BBC 脚本已改变，请重新确认固定站位。')
                        if mode=='auto':engine.validate_config(cfg,allow_clear=True)
                        fixed,sync=runner.validate_range(b,cfg,first-int(bool(b.get('_resume_extra'))),last if mode=='auto' else first)
                        if mode=='auto' and sync:bridge.slots_ready()
                        if self.stop.is_set():raise RuntimeError('已请求暂停。')
                        if b['_bindings'] and mode!='check':bridge.scripts_ready()
                        if b['_fixed'] is not None and not b['_bindings']:
                            free=[str(n) for n in range(1,7) if n not in fixed]
                            self.log('固定第 '+'、'.join(map(str,fixed))+' 位，含助战。'+('轮换第 '+'、'.join(free)+' 位。' if free else '全部固定。'))
                        self.log('已核对 BBC 脚本固定站位和本次各段编成。')
                    if b['_forms']:
                        self.log('只读检查不判断战斗形象，请自行核对。' if mode=='check' else '本次战斗形象已由玩家确认，换段时不再询问。')
                    actual=0
                    def progress(n,rows=None):
                        nonlocal actual
                        with self.lock:
                            save_run(k,n-1,n-1,rows)
                            self.display.advance(number=n-1)
                            diagnostics.progress(n-1,n,'settled')
                            actual+=1
                            self.line=f'计划第 {n-1} 局已结算 · 本次实刷 {actual} 局'
                    def extra(at,ordinal,rows,sid):
                        nonlocal actual
                        with self.lock:
                            save_extra(k,at,ordinal,rows,sid)
                            self.display.advance(extra=True)
                            diagnostics.progress(at,at+1,'extra')
                            actual+=1
                            self.line=f'第 {at} 局后补刷已结算 {ordinal} 局 · 本次实刷 {actual} 局'
                    b['_record_extra']=extra
                    def patch_scores(n,rows,ordinal=0,sid=None):
                        with self.lock:
                            if self.job!=job or not self.busy or not update_rows(k,n,rows,ordinal,sid):return False
                            self.display.touch()
                            count=sum(bool(pair) for pair in rows or [])
                            label=f'后补刷第 {ordinal} 局' if ordinal else ''
                            self.log(f'第 {n} 局{label}羁绊更新 · 实读 {count}/5，其余按方案估算。')
                            return True
                    b['_update_scores']=patch_scores
                    def record_level(run_number,sid,level):
                        with self.lock:
                            saved=save_level(k,run_number,sid,level)
                            if saved:self.display.touch()
                            return saved
                    b['_record_level']=record_level
                    def record_training_level(sid,level):
                        with self.lock:
                            if self.job!=job or not any(t['id']==sid for t in b.get('_training',[])):return False
                            if not save_training_level(k,sid,level):return False
                            self.display.touch()
                            return True
                    b['_save_training_level']=record_training_level
                    def complete_stage(after,end,targets):
                        with self.lock:
                            save_cut(k,after,end,targets)
                            self.display.cut(after,end)
                            diagnostics.progress(after,end+1,'cut')
                    transport=dc.devices(True).transport(serial)
                    text=engine.run(mode,dict(b,_scores=True,_cut=complete_stage),first,last,transport,self.log,self.stop.is_set,progress,ack=ack,lanterns=lanterns)
                    need=bool(mode=='auto' and info(k).get('pending'))
                except Exception as exc:
                    diagnostics.error('run',exc)
                    failed=True
                    text=str(exc) or '执行异常，请核对游戏与 BBC。'
                    need=True
                if self.meter:
                    try:
                        self.meter.flush()
                        if need or self.stop.is_set():self.meter.remember_start(first)
                    except Exception as exc:
                        diagnostics.error('supply',exc)
                        failed=need=True
                        text+=' 补给记录未能写入，请检查存档目录。'
                with self.lock:
                    notify=need and os.name=='nt' and not self.exiting
                    if notify:self.pause_dialogs+=1
                    self.busy=False
                    stopped=self.stop.is_set()
                    if mode=='auto':
                        stopped=stopped or self.control.stopped
                        saved=info(k)
                        held=not failed and not need and saved.get('state')=='paused' and saved.get('reason')==text
                        resume=(held or stopped or need or failed) and first<=saved.get('next',first)<=last
                        diagnostics.finish(need or held,stopped,failure=failed)
                        self.display.finish(stopped or held,need or failed,text,can_resume=resume)
                    self.failed=need
                    self.line=text
                    self.log(text)
                    if mode!='auto':diagnostics.finish(need,stopped,failure=failed)
                    self.last=time.monotonic()
                if notify:self.notify_pause(text)
            threading.Thread(target=work,daemon=True).start()
            return self.status(k)
    def api(self,d):
        self.last=time.monotonic()
        op=d['op']
        if isinstance(op,str) and op.startswith('release-'):
            return self.updates.api(d)
        if op=='widget-settings':
            options={}
            if 'characters' in d:options['characters']=d['characters']
            if 'lootDrops' in d:options['loot_drops']=d['lootDrops']
            if 'visible' not in d and 'topmost' not in d and not options:return self.display.state()
            return self.display.configure(d.get('visible'),d.get('topmost'),**options)
        if op=='widget-rewards':
            return dict(accepted=self.display.update_rewards(d))
        if op=='widget-wait':
            return dict(changed=self.display.wait(d.get('job'),d.get('completed'),resume_only=d.get('resumeOnly') is True,
                                                  data_revision=d.get('dataRevision')))
        if op=='widget-claim':
            with self.lock:
                token=d.get('request')
                if (self.exiting or self.busy or self.mode!='auto' or d.get('job')!=self.job
                        or d.get('key')!=self.active or not self.display.claim_resume(token)):
                    return dict(accepted=False)
            # 只唤起发起确认的页面。这里没有启动、自动确认或补记战果的权限。
            marker=d.get('marker','')
            try:widget_control.focus_resume_page(token+(marker if valid(marker,KEY) else ''))
            except OSError:pass
            return dict(accepted=True)
        if op in ('diag-info','diag-set','diag-export','diag-web'):
            with self.lock:
                if op=='diag-set':
                    require(not self.busy,'请等待本次周回结束后再修改截图选项。')
                return diagnostics.api(op,d)
        k=d.get('key','')
        if op=='state':return self.status(k)
        if op=='instance':return d['challenge']
        if op=='version':return dict(version=dc.VERSION)
        if op in ('ds-status','ds-save','ds-test','ds-clear'):
            import ds_recovery
            if op in ('ds-save','ds-clear'):
                with self.lock:
                    require(not self.busy,'请等待本次周回结束后再修改 AI 设置。')
                    return ds_recovery.api(d)
            return ds_recovery.api(d)
        if op=='settings':return dc.status(scan=True)
        if op=='install-state':return dc.installer.state
        if op=='cancel-install':
            dc.installer.cancel.set()
            return dc.installer.state
        if op in ('install','diagnose'):
            with self.lock:
                require(not self.exiting,'手帐正在退出。')
                require(not self.busy and not self.picking and not self.launching and not dc.installer.state['busy'],'请等待当前任务或资源导入结束。')
                if op=='diagnose':return dc.diagnose(d.get('serial',''))
                self.ticket=None
                return dc.installer.start(dc.USER,dc.save_resources)
        if op in ('launch-bbc','ensure-bbc'):
            automatic=op=='ensure-bbc'
            with self.lock:
                require(not self.exiting,'手帐正在退出。')
                require(not self.launching,'手帐正在连接 BBC，请稍候。')
                require(not self.busy and not self.picking and not dc.installer.state['busy'],'请先完成当前任务或目录设置。')
                if automatic:require(k in self.plans,'方案已变化，请重新选择方案。')
                self.ticket=None
                self.launching=True
            try:
                import bbc_assist
                return bbc_assist.launch(for_rotation=automatic)
            finally:
                with self.lock:self.launching=False
        if op=='script-catalog':
            with self.lock:
                plan=self.plans.get(k)
                steps=plan[0]['steps'] if plan and d.get('match') is True else None
            result=dict(scripts=scriptbank.catalog(steps) if steps else scriptbank.catalog())
            # 仅作展示。BBC 没开或仍在启动时，不影响读取本地脚本和编成。
            try:
                if not self.busy and not self.launching and dc.bbc_open():
                    status=bridge._request('get_status')
                    if status.get('ready') is True:
                        result['apple']=bridge.apple_hint(status.get('battle_settings'))
            except (OSError,RuntimeError,ValueError):
                pass
            return result
        if op=='read-slots':
            with self.lock:
                require(not self.busy and not self.launching,'请等待当前任务结束。')
                state=bridge._request('get_status')
                require(state.get('ready') is True and state.get('device_running') is False,'请等待 BBC 第一标签页就绪并空闲。')
                cfg=bridge._request('get_config').get('config')
                require(isinstance(cfg,dict) and cfg.get('server')=='CH','请先选择 BBC 国服脚本。')
                pins=sorted(lineup.references(cfg))
                return dict(locked=sorted(lineup.fixed_slots(cfg,pins)),support=cfg['assistIdx']+1)
        if op=='detect-device':
            require(not self.busy,'请等待当前任务结束。')
            return dc.detect(allow_exit=d.get('rotation') is True)
        if op=='receipts':
            profile=d.get('profile','')
            require(valid(profile,KEY),'请选择账号。')
            return pd.confirmed(profile)
        if op=='folder-source':
            profile,stamp=d.get('profile'),d.get('stamp',0)
            require(valid(profile,KEY) and cap(stamp,0,10**11),'账号或抓包时间无效。')
            return captures.source(profile,stamp)
        if op=='folder-state':return captures.summary(d.get('full') is True, d.get('file',''))
        if op=='folder-files':return captures.index()
        if op=='choose':
            with self.lock:
                require(not self.busy and not self.picking and not self.launching and not dc.installer.state["busy"],'任务结束后才能更改目录。')
                self.picking=True
                self.ticket=None
            try:
                return dc.choose(d.get('which'),d.get('clear') is True)
            finally:
                self.picking=False
        if op=='register':return self.register(d)
        if op=='prepare':return self.preflight(d)
        if op=='run':return self.start(d)
        if op=='pause':
            with self.lock:
                require(d.get('job')==self.job and self.busy,'当前任务已经改变或停止。')
                if self.control:self.control.request('now')
                self.stop.set()
                self.line='已请求暂停，请核对 BBC 是否已停止。'
                return self.status(k)
        raise ValueError('未知操作。')

