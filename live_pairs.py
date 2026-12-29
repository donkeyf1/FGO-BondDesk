"""实机按钮配对。检查只看本帧，BBC 写入使用正式版的临时脚本和临时站位。"""
import bridge
import cardlayout
import cevision
import device
import filters
import embers
import gear
import lineup
import live_flow
import runner
from device import require

ACTIONS={
    'ember_layout_view':('检查与调整种火列表尺寸','查看强化、梦火、变还或保管室名单的列数。',False),
    'size_view':('检查与调整卡片尺寸','查看从者或礼装列表左下角的显示尺寸。',False),
    'filter_view':('从者筛选','检查当前筛选状态和目标职阶、星级，不展开筛选框。',False),
    'locate_view':('定位从者，不选中','只在当前小图列表找目标，标记识别位置。',False),
    'replace_view':('替换一名从者','在队伍确认页核对位置权限、当前从者和目标。',False),
    'ce_view':('定位礼装，不装备','在通常或报酬提升列表内标记本屏满破卡。',False),
    'master_view':('核对与切换御主服','比较队伍确认页左下角图标和 BBC 指定的御主装备。',False),
    'bind_one':('临时切换匹配脚本','将匹配的脚本临时加载到 BBC，回读后还原。',True),
    'bind_many':('逐段试切 BBC 脚本','从所选段开始逐段试切脚本和补位，每段回读并还原。仅改 BBC。',True),
    'bind_slots':('临时补齐 BBC 站位','临时应用该段补位，回读后还原。不改游戏队伍。',True),
    'bind_caps':('临时设置满绊监测列','按本段目标实测 BBC 满绊停止和忽略列，回读后还原。',True),
}
PAIRS={
    'ember_layout_view':'ember_layout',
    'script':'pick_assist','team':'swap','size_view':'size','filter_view':'filter',
    'locate_view':'locate','replace_view':'replace','ce_view':'ce','master_view':'master',
    'compare':'apply','rewards':'reward_step','supply':'ap_locate',
    'flow_match':'bind_one','flow_route':'bind_many','flow_goals':'bind_caps','flow_segment':'bind_slots',
}
PLAN={'bind_one','bind_many','bind_slots','bind_caps'}
SERVANT={'filter_view','locate_view','replace_view'}

def inspect(dev,cfg,frame,req,log,show):
    mode=req.mode
    raw,a,page=frame
    if mode=='ember_layout_view':
        grid=embers.grid(a)
        require(grid,'未识别左下角尺寸图标，请打开种火、强化或梦火列表。')
        log(f'当前显示 {grid} 列，目标 7 列。实操会先核对列表类型。')
        return
    if mode=='master_view':
        require(gear.on_team(frame),'请先回到队伍确认页，并关闭游戏内弹窗。')
        name,icons=gear.resources(cfg.get('master_equip'))
        score=gear.equipped(a,icons)
        log(f'御主服 · BBC 目标「{name}」 · 图标差值 {score:.1f}，匹配条件小于 26。')
        log('目前已匹配。' if score<26 else '需要在游戏中切换御主服。')
        return
    if mode in SERVANT:
        person=filters.index().get(str(req.target))
        require(person,'请先指定一名从者。')
        log('目标 · '+person['name']+' · '+filters.options(req.target)[1])
    if mode=='replace_view':
        require(page=='confirm','请先回到队伍确认页。')
        protected=set(lineup.references(cfg))|{dev.support}
        require(req.src in range(1,7) and req.src not in protected,'此位置为助战或 BBC 脚本依赖位置，不允许替换。')
        ids=device.roster(a,dev.support,True)
        name=filters.index().get(str(ids[req.src-1]),{}).get('name',ids[req.src-1])
        log(f'第 {req.src} 位 · 当前「{name}」 · 允许轮换。')
        require(req.target not in ids,'目标已在队内，需要调位时请选择交换站位。')
        log('通过站位检查。持有、卡面和 COST 仍需在游戏列表中核对。')
        return
    require(page in cardlayout.TARGET,'请打开游戏内从者或礼装列表。')
    size=cardlayout.size(a)
    log(f'{cardlayout.LABEL[page]} · 当前 {size or "未知"}图 · 目标 {cardlayout.TARGET[page]}图')
    if mode=='size_view':return
    if mode=='ce_view':
        require(page in ('ce','reward') and req.target,'请选择目标礼装并打开游戏礼装列表。')
        hits=cevision.find_ce(raw,req.target+runner.MLB)
        log(f'本屏 · {req.target} · 匹配 {len(hits)} 张满破礼装。')
        if hits:show(frame,(hits[0]['x'],hits[0]['y']))
        return
    require(page=='sv','请先打开从者列表。')
    state=filters.button(a,page)
    log('当前筛选 · '+{True:'启用，具体条件需展开核对',False:'关闭',None:'未知'}[state])
    if mode=='locate_view':
        require(size=='小','当前画面不是小图。实际定位会先切换尺寸。')
        point=device.locate(a,req.target)
        if point:
            log(f'本屏命中 · {point[0]}, {point[1]}。')
            show(frame,point)
        else:log('当前可见范围未命中，实操可筛选并翻页查找。')

def _build(dev,cfg,req,log):
    mode=req.mode
    row=req.step
    rows=[row]
    if mode=='bind_many':
        rows=[s for s in (req.steps or [row]) if s['start']>=row['start']]
    scripts=live_flow._catalog(cfg,log,dev) if mode in ('bind_one','bind_many') else []
    names=runner._names(runner.ce.MAA) if scripts else {}
    stages=[]
    for step in rows:
        require(not dev.cancelled(),'已取消分段检查。')
        start=step['start']
        name,selected='第一标签页',cfg
        if scripts:
            matches=live_flow._candidates(step,scripts,names,None)
            require(len(matches)<=1,f'第 {start} 局匹配多个已保存脚本，无法唯一选择，未修改 BBC。')
            if matches:name,selected=matches[0]
        projected,slots,_,_=live_flow._project(step,selected)
        changes=runner.sync_names(projected,selected,slots) if mode in ('bind_slots','bind_many') else {}
        columns=None
        if mode=='bind_caps':
            columns=live_flow._goals(step,cfg,req.feeds or [],log)
            require(columns,'本段没有可指定的满绊目标，或 BBC 不支持临时监测列。')
        log(f"第 {start}–{step['end']} 局 · {name} · 临时补位 {len(changes)} 处 · 监测列 {columns or '沿用'}")
        stages.append((start,name,selected,changes,columns))
    return stages

def run(dev,cfg,frame,req,log,show,authorize):
    if req.mode not in PLAN:
        require(not dev.active,'该项只能在只读连接下运行。')
        return inspect(dev,cfg,frame,req,log,show)
    require(dev.active and req.step,'请先选择方案和分段。')
    stages=_build(dev,cfg,req,log)
    writes=sum(int(selected!=cfg or bool(changes) or columns is not None)
               for _,_,selected,changes,columns in stages)
    if not writes:
        log('现有 BBC 配置已满足本次要求，无需临时写入。')
        return
    first=stages[0]
    authorize(f'将从第 {first[0]} 局起核对 {len(stages)} 段，临时调整 BBC 第一标签页 {writes} 段。'
              f'\n首段脚本为「{first[1]}」。每段验证后还原，不开战、不保存脚本文件、不操作游戏。\n请先保存当前脚本，执行中不要手动操作 BBC。')
    for start,name,selected,changes,columns in stages:
        require(not dev.cancelled(),'已停止分段实测。')
        dev.guard()
        log(f'第 {start} 局 · 核对 BBC「{name}」')
        with bridge.temporary_script(dev,cfg,selected) as live:
            with bridge.temporary_team(dev,live,changes,cap_column=columns) as bound:
                require(bridge.same_config(bridge.bbc_idle(),bound),'BBC 临时配置与预期不符。')
                log(f'第 {start} 局 · 已回读脚本、站位和满绊设置。')
        require(bridge.same_config(bridge.bbc_idle(),cfg),'请检查 BBC 第一标签页，未能确认原配置已恢复。')
        log(f'第 {start} 局 · 已核对与初始配置一致。')
