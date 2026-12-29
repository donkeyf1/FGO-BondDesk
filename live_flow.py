"""BBC 只读联动和分段推演。只复用读取和校验接口，绝不进入周回调度。"""
from types import SimpleNamespace

import batchcfg
import bridge
import engine
import feed_task
import gear
import lineup
import planlib
import runner
import runstate
import scriptbank
import stage_task
import stagegoals
from device import require


GROUPS = [
    ('BBC 联动', ['flow_status', 'flow_library', 'flow_match', 'flow_ready']),
    ('分段周回', ['flow_segment', 'flow_route', 'flow_goals']),
]
ACTIONS = {
    'flow_status': ('联动与临时配置接口', '检查第一标签页、助战、临时脚本、补位、满绊接口及连续出击状态。', False),
    'flow_library': ('读取已保存的脚本', '从手帐设置的 BBC 目录读取脚本，检查助战、技能依赖和御主服。', False),
    'flow_match': ('按站位匹配脚本', '为所选段核对当前脚本与所有已保存的脚本，显示匹配依据与冲突位置。', False),
    'flow_ready': ('出击前只读核对', '停在队伍确认页。按禁止使用出击道具核对当前编队、开关和 BBC，约需数秒。', False),
    'flow_segment': ('本段补位与出击批次', '使用第一标签页脚本推演本段的固定位置、临时补位、礼装、茶壶与批次。', False),
    'flow_route': ('跨段换队与脚本预演', '从选中段起逐段匹配已保存的脚本，比较队伍、礼装和御主服。不写入 BBC。', False),
    'flow_goals': ('提前满绊与补刷判断', '从换队 JSON 的梦火与刷满节点推演本段目标和 BBC 停止列。无目标时说明限制。', False),
}
PLAN = {'flow_match', 'flow_segment', 'flow_route', 'flow_goals'}


def _positions(numbers):
    return '、'.join(str(n) for n in sorted(numbers)) or '无'


def _master(cfg):
    sn = cfg.get('master_equip')
    if type(sn) is not int:
        return '未设置'
    try:
        return gear.resources(sn)[0]
    except (RuntimeError, OSError, ValueError):
        return f'编号 {sn}（缺少本地图标）'


def _status(cfg, log):
    state = bridge.state()
    log('第一标签页 · ' + ('运行中' if state['device_running'] else '空闲') +
        f'，待处理提示 {int(state.get("popup_queue_size") or 0)} 个，助战第 {cfg["assistIdx"]+1} 位。')
    require(not state['device_running'], 'BBC 已启动，停止检查。')
    for title, check in [('选择助战',bridge.assist_ready), ('临时脚本',bridge.scripts_ready),
                         ('临时补位',bridge.slots_ready)]:
        try:
            result = check()
            log(title+'接口 · 可用')
            if check is bridge.slots_ready:
                log('指定满绊列 · '+('支持' if result.get('capColumn') is True else '不支持'))
        except RuntimeError as exc:
            log(title+'接口 · '+str(exc))
    try:
        settings = bridge.settings()
        times = str(settings.get('run_times', ''))
        log('连续出击 · ' + ('已选择' if settings.get('battle_type_index') == 0 else '未选择') +
            '，次数 ' + (times if times.isdigit() else '未读取') + '。')
    except RuntimeError as exc:
        log('战斗设置 · '+str(exc))
    engine.validate_config(cfg, allow_clear=True)
    log('清空 AP · ' + ('已开启，正式周回启动时会关闭，本次未修改。' if cfg.get('clearAP') else '关闭'))
    refs = lineup.references(cfg)
    log('脚本依赖开场位置 · '+_positions(refs)+'，御主服 · '+_master(cfg))


def _catalog(cfg, log, dev):
    files = scriptbank.catalog()
    log(f'在当前 BBC 的 settings 目录识别到 {len(files)} 份国服战斗脚本。')
    if not files:
        log('请确认 BBC 已将国服脚本保存到所选目录。未保存、无操作序列或无法读取的文件会被忽略。')
    strategies = []
    for item in files:
        require(not dev.cancelled(), '已取消读取脚本库。')
        name = item['name']
        try:
            local = scriptbank.load(name, item['digest'], cfg)
            refs = lineup.references(local)
            lineup.fixed_slots(local, sorted(refs))
            support = local['assistIdx']+1
            log(f'{name} · 助战 {support}，自有依赖 {_positions(set(refs)-{support})}，御主服 {_master(local)}。')
            strategies.append((name, local))
        except (RuntimeError, ValueError) as exc:
            log(f'{name} · 跳过，{exc}')
    return strategies


def _project(row, cfg):
    options = batchcfg.options({'_auto_slots':True, '_strict_slots':True}, row, cfg)
    step = dict(row, _own_only=True, _forms_ok=True, **options)
    slots, locked, support = runner.targets(step, cfg)
    runner.verify_positions(row['slots'], slots, support)
    return step, slots, locked, support


def _log_slots(row, cfg, log):
    step, slots, locked, support = _project(row, cfg)
    changes = runner.sync_names(step, cfg, slots)
    for i, s in enumerate(slots):
        position = i + 1
        if position == support:
            log(f'{position} 号位 · 助战由 BBC 选择，手帐保留。')
            continue
        desc = '脚本固定' if i in locked else '可轮换'
        name = changes.get(f'servant_{i}_name')
        if name:
            desc += '，BBC 临时补位为「' + name + '」'
        if s.get('form') or s.get('condition'):
            desc += '，需玩家确认形象'
        ce = s['ce'] or '无通常礼装'
        if s['grand']:
            ce += '，报酬提升 ' + s['grand']
        log(f'{position} 号位 · {s["name"]}，{desc}，{ce}。')
    return slots


def _candidates(row, scripts, names, explain):
    matched = []
    for title, cfg in scripts:
        try:
            support = cfg['assistIdx']+1
            planned = next(i for i,s in enumerate(row['slots'], 1) if s['name']=='助战')
            require(planned == support, f'助战在第 {support} 位，方案指定第 {planned} 位。')
            if not scriptbank.matching_starts(cfg, [row], names):
                refs = lineup.references(cfg)
                for n in sorted(set(refs)-{support}):
                    expected = cfg.get(f'servant_{n-1}_name')
                    slot = row['slots'][n-1]
                    require(lineup.roster_id(names.get(expected)) == slot['id'],
                            f'第 {n} 位需要「{expected}」，方案为「{slot["name"]}」。')
                raise RuntimeError('缺少可匹配的自有依赖或助战从者。')
            _project(row, cfg)
            matched.append((title,cfg))
            if explain:
                explain(f'{title} · 固定站位、助战位置和分段校验均通过。')
        except (ValueError,RuntimeError) as exc:
            if explain:
                explain(f'{title} · 未匹配，{exc}')
    return matched


def _batches(row, feeds, log):
    _, end = runstate.segment(dict(steps=[row],feeds=feeds), row['start'], row['end'])
    count = row['end']-row['start']+1
    log(f'第 {row["start"]}–{row["end"]} 局 · 共 {count} 局，首批到第 {end} 局，'
        f'按 500 局上限分 {(count+499)//500} 批。计划茶壶'+('开。' if row.get('tea') else '关。'))
    for f in feeds:
        if f['afterRun']==row['end']:
            log(f'段末梦火 · {f["name"]}，开放至 Lv.{f.get("level") or "待核实"}。')


def _route(dev, cfg, req, feeds, log):
    steps = [s for s in (req.steps or [req.step]) if s['start'] >= req.step['start']]
    scripts = _catalog(cfg, log, dev)
    names = runner._names(runner.ce.MAA)
    previous = None
    previous_title, previous_master = '第一标签页', cfg.get('master_equip')
    missing = 0
    log('按编队位置逐段检查。仅一份库脚本匹配时预演切换，多份匹配请手动绑定，无匹配时检查当前标签页。')
    for row in steps:
        require(not dev.cancelled(), '已停止分段预演。')
        _batches(row,feeds,log)
        if previous:
            changes = planlib.describe_changes(previous,row['slots'])
            for text in changes or ['从者、礼装和形象不变。']:
                log('与上一段对比 · '+text)
        previous = row['slots']
        matches = _candidates(row, scripts, names, None)
        if len(matches)>1:
            log('多份脚本可用 · '+'、'.join(name for name,_ in matches)+'，本段待指定。')
            missing += 1
            previous_title, previous_master = None, None
            continue
        title, active = matches[0] if matches else ('第一标签页',cfg)
        try:
            _project(row,active)
        except (ValueError,RuntimeError) as exc:
            log(f'{title} · 本段无法通过，{exc}')
            missing += 1
            previous_title, previous_master = None, None
            continue
        log(('沿用 ' if title == previous_title else '预选 ')+title+' · '+
            ('沿用御主服 ' if previous_master is not None and previous_master == active.get('master_equip')
             else '需核对御主服 ')+_master(active))
        previous_title, previous_master = title, active.get('master_equip')
    log(f'共检查 {len(steps)} 段，可预选 {len(steps)-missing} 段，待处理 {missing} 段。未绑定脚本或保存进度。')


def _goals(row, cfg, feeds, log):
    end = row['end']
    due = [f for f in feeds if f['afterRun']==end]
    levels = {f['id']:f['level'] for f in feeds if f.get('filledAfter')==end and f.get('level')}
    for f in due:
        if not f.get('level'):
            raise RuntimeError('段末梦火缺少目标等级，无法推算满绊列。')
        levels[f['id']] = f['level']-1
    cap = bridge.cap_available()
    log('BBC 指定满绊列 · '+('可用' if cap else '不可用，沿用 BBC 满绊设置'))
    if not levels:
        log('这一段没有随文件导出的梦火或刷满节点，无法推断其他满绊目标。自定义队伍按指定局数执行。')
        return
    log('只按文件中的梦火和刷满节点推演，并假设已启用提前收段和原队补刷。')
    bundle = dict(steps=[row], feeds=feeds, _end_on_cap=True, _catch_up=True)
    bundle['_goals'] = stagegoals.validate(bundle,[dict(end=end,targets=[[k,v] for k,v in levels.items()])])
    step,slots,_,support = _project(row,cfg)
    team = dict(target_ids=[s['id'] for s in slots],support=support)
    order = stagegoals.columns(row,team)
    run = SimpleNamespace(bundle=bundle,step=step,cfg=cfg,number=row['start'],end=end,log=log,stage_hits={})
    goals = stage_task.plan_goals(run, order)
    if goals.flags:
        log('排除助战后，BBC 监控结算列 · '+_positions(goals.flags['cap_column']))
    if goals.targets:
        log('全部目标经核实满绊才提前收段，省下的局数不计入实际结算。')
    else:
        log('本段只剩一局且没有段末补刷节点，按指定局数结束。')
    if due:
        count = feed_task.extra_count_for(None,0) if cap else 1
        log(f'仅开放名单明确提示羁绊不足才沿用原队补刷。没有 NEXT 读数时首批最多 {count} 局，补刷单独计数。')
    else:
        log('段末没有梦火，不触发补刷。')
    return goals.flags.get('cap_column')


def run(dev, cfg, frame, req, log, show, authorize):
    mode = req.mode
    require(mode in ACTIONS, '未知周回测试项。')
    require(not dev.active, '周回预演只允许只读连接。')
    log('周回预演 · 只读第一标签页，不写入脚本、局数、存档或游戏。')
    if mode == 'flow_status':
        return _status(cfg, log)
    if mode == 'flow_library':
        scripts = _catalog(cfg,log,dev)
        log(f'通过静态检查 {len(scripts)} 份。未根据文件名判断从者。')
        return
    if mode == 'flow_ready':
        require(frame[2]=='confirm', '请先停在国服队伍确认页。')
        engine.validate_config(cfg,allow_clear=True)
        support = cfg['assistIdx']+1
        ids = runner.roster(frame[1],support,True)
        names = runner._names(runner.ce.MAA)
        fixed = lineup.fixed_slots(cfg,sorted(lineup.references(cfg)))
        for n in sorted(fixed-{support}):
            name = cfg.get(f'servant_{n-1}_name')
            require(lineup.roster_id(names.get(name))==ids[n-1], f'第 {n} 位与脚本要求的「{name}」不符。')
            log(f'第 {n} 位固定从者「{name}」一致。')
        log('正在连续核对道具开关和队伍，请保持画面稳定。')
        engine.verify_launch(dev,dict(support=support,target_ids=ids,own_only=True,allow_items=False))
        log('开关与固定站位核对通过。未核对分段礼装、AP 与关卡。未启动 BBC。')
        return
    require(req.step is not None, '请先自定义编队或导入方案并选择分段。')
    row = req.step
    feeds = getattr(req,'feeds',None) or []
    if mode=='flow_route':
        return _route(dev,cfg,req,feeds,log)
    _batches(row,feeds,log)
    if mode=='flow_match':
        scripts = [('第一标签页',cfg)]+_catalog(cfg,log,dev)
        hits = _candidates(row,scripts,runner._names(runner.ce.MAA),log)
        log(f'匹配 {len(hits)}/{len(scripts)} 项，含当前标签页。助战从者和礼装仍由 BBC 选择。')
    elif mode=='flow_segment':
        _log_slots(row,cfg,log)
        log('以上均按当前脚本预演，不检查实际持有、COST 或形象。')
    else:
        _goals(row,cfg,feeds,log)
