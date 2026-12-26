"""规划器的本机周回接口。仅在用户点击启动并确认后调用已有引擎。"""
from collections import deque
import diagnostics
import re, threading, time, csv, os, secrets
import batchcfg, scriptbank, embers
import bridge, engine, local_data as pd, planbundle, runner, stagegoals, lineup
import deskcfg as dc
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
    pd.write(byplan(k),rec)

def save_cut(k,after,end,targets):
    rec=history(k)
    require(rec['intervals'] and rec['intervals'][-1][1]==after and after<end and targets
            and (not rec.get('cuts') or rec['cuts'][-1]['end']<after),
            '提前达标与结算记录不一致，请核对。')
    rec.setdefault('cuts',[]).append(dict(after=after,end=end,targets=list(targets.items())))
    rec['modified']=int(time.time())
    pd.write(byplan(k),rec)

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

class Jobs:
    def __init__(self):
        self.lock=threading.RLock()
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
        self.ticket=None
        self.picking=False
        self.launching=False
    def working(self):
        with self.lock:
            return bool(self.busy or self.picking or self.launching or dc.installer.state['busy']
                        or self.pause_dialogs)

    def in_use(self):
        # 浏览器在后台可能长时间不再轮询。等待玩家查看暂停提醒期间仍需提供存档和日志。
        with self.lock:
            return self.working() or time.monotonic()-self.last<180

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
            b=dict(b,_own_only=own,_fixed=selected)
            batchcfg.associate(b,d)
            b['_embers']=embers.policy(d.get('embers') if d.get('mode')=='auto' else None)
            if b['_embers']['mode']!='stop':
                require(dc.status()['ocr'],'自动处理种火需要本机文字识别组件，请先在设置中获取资源。')
            first,last=d['first'],d['last']
            require(cap(first,1,b['runs']) and cap(last,first,b['runs']),'起始局或结束局超出计划。')
            mode=d['mode']
            require(mode in ('check','team','auto'),'不支持的操作。')
            early=d.get('endOnCap',False)
            require(type(early) is bool and (not early or mode=='auto'),'提前收段设置无效。')
            b['_end_on_cap']=early
            serial=dc.em.serial(d['serial'])
            require(serial,'请输入本机设备地址或 emulator- 编号。')
            current=info(k)
            pending=current.get('pending') or current.get('state')=='running'
            ack=bool(pending or (current and current.get('next')!=first))
            auto=mode=='auto' and d.get('autoFeed') is True
            limit=d.get('limit',0)
            if mode=='auto':
                if profile and not b['_manual']:
                    latest=captures.latest()
                    require(latest and latest['profile']==profile and latest['stamp']==b.get('_snapshot'),
                            '本机登录数据发生变化，请先同步并重新规划。')
                rec=history(k)
                if rec['intervals']:require(first>rec['intervals'][-1][1],'该局已核实结算，不能重复开战。')
                if rec.get('cuts'):
                    require(first>rec['cuts'][-1]['end'],'该段已经提前满绊，请从下一段开始。')
                if rec['intervals'] and first==rec['intervals'][-1][1]+1:
                    lo=max(first-5,rec['intervals'][-1][0])
                    b['_score_history']={n:rec.get('scores',{}).get(str(n)) for n in range(lo,first)}
                require(b['_allow_items'] or not any(s['tea'] for s in b['steps'] if s['start']<=last and s['end']>=first),
                        '本段规划需要茶壶。请核对游戏设置并勾选「允许自动使用出击道具」。')
                if current.get('state')=='feeds':
                    require(current.get('next')==first,'请先确认当前时点全部梦火并从存档的下一局恢复。')
            events=[f for f in b['feeds'] if first-1<=f['afterRun']<=last]
            if auto:
                require(profile and dc.status()['ocr'],'自动喂梦火需要已同步的账号及本机文字识别组件。')
                require(cap(limit,1,9999),'请限定本次可用的梦火数。')
                require(all(f.get('level') in range(11,16) for f in events),'计划缺少梦火目标等级。')
            forms=form_reminders(b,first,last if mode=='auto' else first,own)
            b['_forms']=forms
            fixed=support=None
            if selected is not None or b['_auto_slots'] or b['_bindings'] or b['_auto_master']:
                cfg=bridge.bbc_idle(serial)
                fixed,sync=runner.validate_range(b,cfg,first,last if mode=='auto' else first)
                support=b['_preview'][0]['support']
                if b['_bindings'] and mode!='check':bridge.scripts_ready()
                if mode=='auto' and sync:bridge.slots_ready()
                b['_script']=bridge.config_id(cfg)
            self.ticket=(secrets.token_hex(16),time.monotonic()+180,k,b,profile,mode,first,last,serial,ack,
                         dict(remain=limit,profile=profile,plan=k) if auto else None,current)
            return dict(ticket=self.ticket[0],saved=current,ack=ack,events=events,auto=auto,ownOnly=own,endOnCap=early,
                        title=b['quest']['name'],ap=b['quest'].get('ap'),forms=forms,
                        fixedSlots=selected,locked=fixed,supportSlot=support,bindings=b.get('_preview',[]),allowItems=b['_allow_items'],embers=b['_embers'])
    def start(self,d):
        with self.lock:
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
            if mode!='check' and b['_forms']:
                require(d.get('formsConfirmed') is True,'请在启动时确认所选局数范围内的战斗形象。')
            b['_forms_ok']=True
            self.busy=True
            self.stop=threading.Event()
            self.job=secrets.token_hex(10)
            self.active=k
            self.mode=mode
            self.title=b['quest']['name']
            self.logs.clear()
            self.failed=False
            self.line='正在核验 BBC 与模拟器…'
            self.log(f'{self.title} · 第 {first} 至 {last} 局')
            self.log('仅核对自有编队，保留助战位置，跳过助战从者和礼装。' if b['_own_only']
                     else '同时核对助战从者和礼装。')
            def work():
                diagnostics.start(mode,b,first,last)
                failed=False
                try:
                    if mode=='auto' or b['_fixed'] is not None or b.get('_script'):
                        bridge.select_device(serial)
                        cfg=bridge.bbc_idle()
                        if b.get('_script') and bridge.config_id(cfg)!=b['_script']:
                            raise RuntimeError('BBC 脚本已改变，请重新确认固定站位。')
                        if mode=='auto':engine.validate_config(cfg,allow_clear=True)
                        fixed,sync=runner.validate_range(b,cfg,first,last if mode=='auto' else first)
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
                            actual+=1
                            self.line=f'计划第 {n-1} 局已结算 · 本次实刷 {actual} 局'
                    def complete_stage(after,end,targets):
                        with self.lock:save_cut(k,after,end,targets)
                    transport=dc.devices(True).transport(serial)
                    text=engine.run(mode,dict(b,_scores=True,_cut=complete_stage),first,last,transport,self.log,self.stop.is_set,progress,ack=ack,lanterns=lanterns)
                    need=bool(mode=='auto' and info(k).get('pending'))
                except Exception as exc:
                    diagnostics.error('run',exc)
                    failed=True
                    text=str(exc) or '执行异常，请核对游戏与 BBC。'
                    need=True
                notify=need and os.name=='nt'
                with self.lock:
                    if notify:self.pause_dialogs+=1
                    self.busy=False
                    self.failed=need
                    self.line=text
                    self.log(text)
                    diagnostics.finish(need,self.stop.is_set(),failure=failed)
                    self.last=time.monotonic()
                if notify:self.notify_pause(text)
            threading.Thread(target=work,daemon=True).start()
            return self.status(k)
    def api(self,d):
        self.last=time.monotonic()
        op=d['op']
        if op in ('diag-info','diag-set','diag-export','diag-web'):
            with self.lock:
                if op=='diag-set':
                    require(not self.busy,'请等待本次周回结束后再修改截图选项。')
                return diagnostics.api(op,d)
        k=d.get('key','')
        if op=='state':return self.status(k)
        if op=='instance':return d['challenge']
        if op=='version':return dict(version=dc.VERSION)
        if op=='settings':return dc.status(scan=True)
        if op=='install-state':return dc.installer.state
        if op=='cancel-install':
            dc.installer.cancel.set()
            return dc.installer.state
        if op in ('install','diagnose'):
            with self.lock:
                require(not self.busy and not self.picking and not self.launching and not dc.installer.state['busy'],'请等待当前任务或资源导入结束。')
                if op=='diagnose':return dc.diagnose(d.get('serial',''))
                self.ticket=None
                return dc.installer.start(dc.USER,dc.save_resources)
        if op in ('launch-bbc','ensure-bbc'):
            automatic=op=='ensure-bbc'
            with self.lock:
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
            return dict(scripts=scriptbank.catalog())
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
            return dc.detect()
        if op=='receipts':
            profile=d.get('profile','')
            require(valid(profile,KEY),'请选择账号。')
            return pd.confirmed(profile)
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
                self.stop.set()
                self.line='已请求暂停，请核对 BBC 是否已停止。'
                return self.status(k)
        raise ValueError('未知操作。')

