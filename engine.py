"""一段只交给 BBC 一次。只有本地核验到结算才推进局号。"""
from pathlib import Path
import contextlib
import hashlib
import json
import os
import re
import time
import cv2
import bridge
import batchcfg
import overflow
import embers
import device
import navigation
import runner
import watch
import stagegoals
from device import require

from deskcfg import STATE as STORE

def key(bundle):
    data=[bundle[k] for k in ('quest','steps','feeds')]
    if bundle.get('_session'):data.append(bundle['_session'])
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False,
                            separators=(',',':')).encode()).hexdigest()[:24]

def resume_info(bundle):
    path=STORE/(key(bundle)+'.json')
    if not path.exists():return {}
    row=json.loads(path.read_text('utf-8'))
    require(isinstance(row,dict) and row.get('plan')==key(bundle)
            and type(row.get('next')) is int and 1<=row['next']<=bundle['runs']+1
            and type(row.get('last')) is int and 1<=row['last']<=bundle['runs']
            and type(row.get('pending')) is bool
            and row.get('state') in ('ready','paused','running','uncertain','feeds','done'),
            '本地进度数据无效，请核对备份和游戏实际进度。')
    return row

def save(bundle,number,last,status,reason='',pending=False):
    STORE.mkdir(parents=True,exist_ok=True)
    plan=key(bundle)
    path=STORE/(plan+'.json')
    tmp=path.with_suffix('.tmp')
    row=dict(plan=plan,next=number,last=last,state=status,reason=reason,pending=pending,
             updated=time.strftime('%Y-%m-%d %H:%M:%S'))
    with tmp.open('w',encoding='utf-8') as f:
        json.dump(row,f,ensure_ascii=False,indent=2)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)

@contextlib.contextmanager
def exclusive():
    import msvcrt
    STORE.mkdir(parents=True,exist_ok=True)
    with (STORE/'task.lock').open('a+b') as f:
        if f.tell()==0:
            f.write(b'0')
            f.flush()
        f.seek(0)
        try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as exc:raise RuntimeError('另一窗口正在执行，请勿重复启动。') from exc
        try:yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)

def feed_message(bundle,after):
    events=[f for f in bundle['feeds'] if f['afterRun']==after]
    names='、'.join(f['name']+(f"（Lv.{f['level']}）" if 'level' in f else '') for f in events)
    timing=f'第 {after} 局后' if after else '规划首局之前'
    return f'{timing}需手动使用梦火，{names}。完成后回到队伍确认页再恢复。' if events else ''

def segment(bundle,first,last):
    step=next(s for s in bundle['steps'] if s['start']<=first<=s['end'])
    end=min(step['end'],last,first+499)
    for f in bundle['feeds']:
        if first<=f['afterRun']<end:end=f['afterRun']
    return dict(step,_fixed=bundle.get('_fixed'),_own_only=bundle.get('_own_only',True),_forms_ok=bundle.get('_forms_ok') is True),end

# 1280×720 国服确认页左侧两种持有量字形，匹配完整的 0/9 或单独的 0。
_ZERO_MARKS=(
    (819,681,'000000000000000000000800001e043c0019867300186370c00c3130600c08983006064c180303631c0181b0fe00c090030030580180186c00c0067619c001e207c0000000000000000000'),
    (834,677,'000000000000000000000000001c00000019800000186000000c3000000c08000006060000030300000181800000c080000070400000186000000c70000003f00000000000000000000000'),
)


def empty_item(a):
    import numpy as np
    for x,y,bits in _ZERO_MARKS:
        ref=np.unpackbits(np.frombuffer(bytes.fromhex(bits),dtype=np.uint8))[:18*33].reshape(18,33)
        # 单个数字前不能有十位，不能把 10 识别为 0。
        if (a[y:y+18,808:x].min(2)>123).sum()>2:continue
        cut=a[y:y+18,x:x+33].min(2)
        area=16 if x==834 else 33
        diff=((cut>143)!=ref)[:,:area]
        if diff[:,:16].sum()<=6 and diff.sum()<=11:return True
    return False


def verify_launch(dev,team):
    import gear
    if team.get('allow_items') is True and 'tea' in team:
        gear.set_tea(dev,team['tea'],team['runs'],empty_item)
    started=time.monotonic()
    allowed=team.get('allow_items') is True
    seen_zero=False
    stable=None
    streak=0
    previous=started
    uncertain='未能稳定核实出击道具开关或零库存，请检查游戏道具设置。'
    for i in range(48):
        if i:time.sleep(.18)
        _,a,k=dev.snap()
        require(k=='confirm','已离开队伍确认页，未启动 BBC。')
        if allowed:
            require(not gear.panel(a),'出击道具设置页仍未关闭。')
            if 'tea' not in team:dev.log('已允许游戏自动使用出击道具，未改变游戏开关。')
            break
        now=time.monotonic()
        require(now-started<=12,uncertain)
        if now-previous>1.25:
            streak=0
            stable=None
        previous=now
        button=a[657:701,862:906]
        if cv2.absdiff(button,navigation.REF['off']).mean()<7:
            enabled=False
        elif (button[:,:,2].astype('int16')-button[:,:,0]>80).mean()>.23:
            if not empty_item(a):
                raise RuntimeError('游戏内出击道具已开启且未核实为零。请关闭自动使用，或在手帐中允许自动使用出击道具。')
            enabled=True
            seen_zero=True
        else:
            # 轮显动画不能计入稳定时长，也不能作为最后一帧放行。
            streak=0
            continue
        icon=a[650:676,760:796]
        if not streak or enabled!=last_enabled or cv2.absdiff(icon,anchor).mean()>=8:
            anchor=icon.copy()
            last_enabled=enabled
            since=now
            streak=1
            continue
        streak+=1
        if now-since<.30:continue
        # 两种图标都须持续稳定；只有一种时从其首个有效帧起连续观察 5 秒。
        if stable is not None and cv2.absdiff(anchor,stable).mean()>40:break
        stable=anchor
        if streak>=6 and now-since>=5:break
    else:raise RuntimeError(uncertain)
    if seen_zero:dev.log('已核实开启的出击道具持有量为 0，保留原开关。')
    require(device.roster(a,team['support'],team.get('own_only',False))==team['target_ids'],'启动前队伍发生变化。')
    dev.guard()

def validate_config(cfg,*,allow_clear=False):
    import diagnostics
    diagnostics.detail('config',ap=bool(cfg.get('clearAP')),restart=bool(cfg.get('gameCrushRestart') or cfg.get('stuckRestart')))
    require(cfg.get('clearAP') in ((0,1) if allow_clear else (0,)),'无法确认 BBC 清空 AP 已关闭。')
    require(not cfg.get('gameCrushRestart') and not cfg.get('stuckRestart'),
            '请先在 BBC 关闭异常自动重启，避免识别失败后重复开战。')
    require(cfg.get('addFriend',0) in (0,1),'无法识别 BBC 的自动申请好友设置。')

def validate(cfg,*,initial=None):
    validate_config(cfg)
    settings=bridge.initial_settings(cfg,*initial) if initial else bridge.settings()
    apple=settings.get('apple_type')
    require(apple in ('gold','silver','blue','copper'),
            'BBC 补给未识别或选择了圣晶石，本次不会启动。')
    return apple

def after_batch(cfg):
    # BBC 首次开战会把前三个固定站位追加到 usedServant。
    cur=bridge.bbc_idle()
    require(bridge.same_config(cur,cfg),'BBC 配置在运行过程中发生变化。')
    return cur

def run(mode,bundle,first,last,serial,log,cancelled,progress,ack=False,lanterns=None):
    require(mode in ('auto','team','check') and type(first) is int and type(last) is int
            and 1<=first<=last<=bundle['runs'],'请选择合法的局号范围。')
    require(bool(bridge.em.serial(serial)),'仅接受本机 ADB 地址或 emulator- 编号。')
    with exclusive():
        device.SERIAL=serial
        bridge.select_device(serial)
        step,end=segment(bundle,first,last)
        dev=device.Device(log,cancelled)
        from questguard import QuestRoute
        dev.route=QuestRoute(log)
        if mode!='auto':
            cfg=dev.guard()
            if bundle.get('_script') and bridge.config_id(cfg)!=bundle['_script']:
                raise RuntimeError('BBC 脚本已变化，请重新核对固定站位。')
            log('已连接本机 BBC 和模拟器，核对当前队伍。')
            ctx=batchcfg.temporary(dev,bundle,step,cfg) if mode=='team' else contextlib.nullcontext(batchcfg.active(bundle,step,cfg))
            with ctx as current:
                step.update(batchcfg.options(bundle,step,current))
                if mode=='check':step['_guard_cfg']=cfg
                res=runner.prepare(step,current,log,cancelled,apply=mode=='team')
                if mode=='team' and res['same'] and bundle.get('_auto_master'):
                    dev.expected=current
                    runner.gear.master(dev,current)
            if not res['same']:return '当前队伍和规划有差异。只读检查未作改动。'
            return '队伍及礼装与本段匹配。未启动 BBC。'
        info=resume_info(bundle)
        if info and (info['pending'] or info['state']=='running' or info['next']!=first):
            require(ack,'请核实存档、实际进度和梦火后使用「恢复」。')
        due=feed_message(bundle,first-1)
        profile=bundle.get('_profile') or (lanterns or {}).get('profile')
        if due and profile:
            import local_data as records
            events=[f for f in bundle['feeds'] if f['afterRun']==first-1]
            receipts=[records.feed_record(profile,f['id'],f.get('level')) for f in events]
            if lanterns:require(all(not row or row.get('state')=='done' for row in receipts),'上一次梦火结果待核实，禁止重复使用。')
            if events and all(row.get('state')=='done' for row in receipts):
                log('该时点的梦火已有全部成功回执，跳过强化。')
                due=''
        if ack and not lanterns and info.get('state')=='feeds' and info.get('next')==first:
            due=''
        if due and not lanterns:
            save(bundle,first,last,'feeds',due,True)
            return due
        number=first
        skipped=0
        sent=False
        feeding=False
        try:
            cfg=dev.guard()
            if bundle.get('_script') and bridge.config_id(cfg)!=bundle['_script']:
                raise RuntimeError('BBC 脚本在确认后发生变化，请重新核对固定站位。')
            if cfg.get('clearAP')==1:
                validate_config(cfg,allow_clear=True)
                require(not cancelled(),'已取消启动。')
                cfg=bridge.disable_clear_ap(cfg)
                if bundle.get('_script'):bundle['_script']=bridge.config_id(cfg)
                log('已关闭 BBC 当前标签页的清空 AP，按本次设定局数停止。')
            dev.expected=cfg
            apple=validate(cfg,initial=(cancelled,log))
            dev.refill_apple=apple
            early=bundle.get('_end_on_cap',False)
            # 满绊是否停机由 BBC 自己决定，手帐只在其已停止时核实目标。
            if early:
                log('BBC 自行停止后核实满绊目标，运行中仅记录实际结算。')
            log(f'BBC 负责连续出击和段内补给。换段优先使用{navigation.apguard.FRUIT[apple]}。' + ('允许使用其他苹果。' if cfg.get('allowOtherApple') in (1,True,'1') else '首选不可用时暂停。'))
            entry=dev.snap()[1]
            if navigation.apguard.panel(entry):
                raise RuntimeError('启动时已有行动力回复窗口，无法核对来源。'+navigation.apguard.STOP)
            initial_assist=navigation.assist_page(entry)
            cleaned_at=None
            def cleanup():
                nonlocal cleaned_at
                require(bundle.get('_embers',{}).get('mode','stop')!='stop','检测到从者满仓。请手动清理，或配置种火处理后继续。')
                require(cleaned_at!=number,'同一局再次出现满仓，已停止重复处理，请人工核对容量。')
                require(not cancelled() and not bridge.state()['device_running'],'BBC 尚未停止或已请求暂停。')
                save(bundle,number,last,'paused','准备处理种火，请核对容量后从未结算局继续。')
                cleaned_at=number
                embers.handle(dev,bundle,step,cfg)
                save(bundle,number,last,'ready')

            if initial_assist or end<last or (due and lanterns) or bundle.get('_embers',{}).get('mode','stop')!='stop':
                bridge.assist_ready()
            step.update(batchcfg.options(bundle,step,batchcfg.active(bundle,step,cfg)))
            def feed_at(at, initial):
                import lantern
                nonlocal feeding
                feeding=True
                save(bundle,number,last,'feeds','正在核对梦火，若中断请先确认实际开放等级。',True)
                try:
                    lantern.to_list(dev,bundle,step,cfg,initial)
                except overflow.Full:
                    feeding=False
                    cleanup()
                    feeding=True
                    save(bundle,number,last,'feeds','满仓处理后正在核对梦火。',True)
                events=[f for f in bundle['feeds'] if f['afterRun']==at]
                lantern.handle(dev,bundle,events,lanterns)
                feeding=False
                save(bundle,number,last,'done' if number>last else 'ready')
            returned=False
            if due:
                initial_cfg=cfg
                with batchcfg.temporary(dev,bundle,step,initial_cfg) as cfg:
                    dev.expected=cfg
                    if bundle.get('_embers',{}).get('mode','stop')!='stop' and overflow.detect(dev.snap()[1]):cleanup()
                    feed_at(first-1,True)
                cfg=initial_cfg
                dev.expected=cfg
                returned=True
            while number<=last:
                require(not cancelled(),'已请求暂停。')
                step,end=segment(bundle,number,last)
                log(f'准备第 {number} 至 {end} 局。')
                base_cfg=after_batch(cfg) if number>first else cfg
                with batchcfg.temporary(dev,bundle,step,base_cfg) as cfg:
                    dev.expected=cfg
                    step.update(batchcfg.options(bundle,step,cfg))
                    runner.targets(step,cfg)
                    next_leg=number>first
                    manage=bundle.get('_embers',{}).get('mode','stop')!='stop'
                    if manage and overflow.detect(dev.snap()[1]):
                        cleanup()
                        returned=True
                    try:
                        if not next_leg and initial_assist and not returned:
                            navigation.select_support(dev,step,cfg)
                        elif returned:
                            navigation.back_to_team(dev,bundle['quest'],step,cfg,verified_list=True)
                            returned=False
                        elif next_leg:
                            cfg=after_batch(cfg)
                            dev.expected=cfg
                            require(bridge.settings()['apple_type']==apple,'BBC 补给设置发生变化。')
                            navigation.back_to_team(dev,bundle['quest'],step,cfg)
                        elif info and info['next']==first and info['state'] in ('ready','done') and not info['pending']:
                            _,a,page=dev.snap()
                            screen=navigation.rv.detect_frame(a)
                            if page!='confirm' and ((screen['kind'] in ('victory','loot','repeat') and screen['proof'])
                                    or (first>1 and screen['kind']=='friend')):
                                navigation.back_to_team(dev,bundle['quest'],step,cfg)
                            elif (page!='confirm' and bundle.get('_session') and info['state'] in ('ready','done')
                                  and navigation.last_quest(a,bundle['quest'])):
                                navigation.back_to_team(dev,bundle['quest'],step,cfg,verified_list=True)
                    except overflow.Full:
                        cleanup()
                        returned=True
                        cfg=base_cfg
                        continue
                    cfg=after_batch(cfg)
                    dev.expected=cfg
                    team=runner.prepare(step,cfg,log,cancelled,apply=True)
                    require(team['same'],'队伍或礼装不符。')
                    if bundle.get('_auto_master'):runner.gear.master(dev,cfg)
                    order=stagegoals.columns(step,team)
                    goals=bundle.get('_goals',{}).get(step['end']) if early else None
                    detector=None
                    if goals and number<step['end']:
                        detector=stagegoals.CapDetector(step,order,goals)
                        names='、'.join(f"{s['name']} Lv.{goals[int(s['id'])]}" for s in step['slots']
                                       if s['id'] and int(s['id']) in goals)
                        log('本段满绊目标为 '+names+'。')
                    changes=runner.sync_names(step,cfg,team.get('slots'))
                    interrupted=False
                    with bridge.temporary_team(dev,cfg,changes):
                        validate(dev.guard())
                        n=end-number+1
                        log(bridge.set_count(n))
                        team['allow_items']=bundle.get('_allow_items',False)
                        require(not step.get('tea') or team['allow_items'] is True,'本段指定了茶壶，请先核对出击道具。')
                        team.update(tea=bool(step.get('tea')),runs=n)
                        verify_launch(dev,team)
                        require(bridge.settings()['apple_type']==apple,'BBC 补给设置发生变化。')
                        require(not cancelled(),'已取消。')
                        start=number
                        def commit(won,evidence,rows=None):
                            nonlocal number
                            require(number==start+won-1 and number<=end,'结算顺序异常。')
                            number+=1
                            save(bundle,number,last,'running','已记录结算，尚未确认 BBC 停止。',True)
                            log(f'第 {number-1} 局已结算，{evidence}。')
                            if rows:
                                progress(number,rows)
                                log(f'第 {number-1} 局 · 读到 {sum(bool(x) for x in rows)} 位的羁绊加点与 NEXT。')
                            else:
                                progress(number)
                                if bundle.get('_scores'):log(f'第 {number-1} 局 · 无完整羁绊读数，保留估算标记。')
                        save(bundle,number,last,'running','已准备启动 BBC，请核对实际战果。',True)
                        sent=True
                        base=bundle['quest'].get('bond') if (bundle.get('_scores') and
                            sum(bool(s.get('id')) for s in step['slots'])==5 and
                            sum(s.get('name')=='助战' for s in step['slots'])==1) else None
                        prior={i-start+1:rows for i,rows in bundle.get('_score_history',{}).items()
                               if max(step['start'],start-5)<=i<start and rows}
                        try:
                            tracker=watch.launch(dev,n,log,commit,cancelled,score_base=base,
                                                 prior=prior,order=order,detector=detector,manage_full=manage)
                        except overflow.Full as full:
                            require(start+full.won==number and not bridge.state()['device_running'],'满仓时局数或 BBC 状态不确定。')
                            sent=False
                            interrupted=True
                    if interrupted:
                        cleanup()
                        returned=True
                        cfg=base_cfg
                        continue
                    if detector and getattr(tracker,'needs_cap_check',False):
                        import lantern
                        require(start+tracker.won==number and start<number<=end and not cancelled(),
                                '结算与目标段不一致，未核对等级。')
                        cfg=after_batch(cfg)
                        dev.expected=cfg
                        sent=False
                        save(bundle,number,last,'paused','已记录本批结算，正在核对目标等级。')
                        try:
                            navigation.back_to_team(dev,bundle['quest'],step,cfg,stop_at_list=True)
                        except overflow.Full:
                            cleanup()
                        lantern.check_caps(dev,bundle['quest'],step,goals)
                        returned=True
                        tracker.capped=True
                    reached=bool(detector and tracker.capped and start<number<=step['end'])
                    require(number==start+tracker.won and (number==end+1 or reached),
                            'BBC 结束时核实局数与本段不符。')
                    require(not bridge.state()['device_running'],'BBC 尚未停止。')
                    sent=False
                    require(not cancelled(),'已请求暂停。')
                    actual=number-start
                    if reached:
                        after=number-1
                        end=step['end']
                        bundle['_cut'](after,end,goals)
                        skipped+=end-after
                        number=end+1
                        log(f'{names} 已核实满绊。计划第 {after} 局后提前收段，省下 {end-after} 局。')
                        save(bundle,number,last,'ready')
                        # A range ending inside this stage never authorizes its later feeds.
                        if end>last:
                            return f'目标已满绊，本次实刷 {number-first-skipped} 局。已到所选范围，不执行后续操作。'
                    due=feed_message(bundle,end)
                    if reached and due:
                        due=due.replace(f'第 {end} 局后','本段已提前达标，')
                    if due and lanterns:
                        cfg=after_batch(cfg)
                        dev.expected=cfg
                        require(bridge.settings()['apple_type']==apple,'BBC 补给设置发生变化。')
                        on_list=returned
                        if manage and overflow.detect(dev.snap()[1]):
                            cleanup()
                            on_list=True
                        feed_at(end,on_list)
                        returned=True
                    elif due:
                        save(bundle,number,last,'feeds',due,True)
                        return due
                    save(bundle,number,last,'done' if end==last else 'ready')
                    log(f'BBC 已停止，确认本批实刷 {actual} 局。')
                cfg=base_cfg
                dev.expected=cfg
            return f'已核实本次实刷 {last-first+1-skipped} 局，提前达标省下 {skipped} 局。BBC 已停止。'
        except Exception as exc:
            msg=str(exc) or '程序异常，请核对进度。'
            if isinstance(exc,watch.SupportLost) and exc.clear:
                sent=False
                msg+=f'保留已核实的结算，第 {number} 局未计入。'
            if sent:msg+=' 请确认 BBC 已停止，并核实本次实际结算局数。'
            if feeding:
                msg+=f' 请核实本时点已开放的等级。尚未提交时，可回到原关卡列表并开启自动梦火，从第 {number} 局恢复。已手动完成本时点全部开放时，请关闭自动梦火再恢复。'
            save(bundle,number,last,'feeds' if feeding else 'uncertain' if sent else 'paused',msg,sent or feeding)
            raise RuntimeError(msg) from exc

