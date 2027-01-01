"""实机补给及素材诊断。变还最多停在确认页，不提交资源操作。"""
import re

import apguard
import bridge
import ember_filter
import embers
import filters
import gear
import lantern
import launch_check
import overflow
import supply
import training
import teapot
from device import require

GROUPS = [
    ('补给与道具', ['ap_view', 'ap_locate', 'stone_view', 'tea_view', 'tea_toggle']),
    ('梦火与种火', ['full_view', 'full_manage', 'ember_view', 'ember_layout', 'ember_filter',
                  'ember_preview_view', 'ember_preview',
                  'training_view', 'training_detail', 'lantern_view', 'lantern_detail']),
]
ACTIONS = {
    'ap_view': ('苹果选择与备用规则', '读取 BBC 首选苹果、备用许可和当前行动力回复窗口，标出本屏首选。', False),
    'ap_locate': ('翻页定位可用苹果', '从行动力回复列表按 BBC 的规则查找，可滑动列表，停在目标行，不选道具。', True),
    'stone_view': ('检查碎石提示', '仅在行动力回复确认框核对圣晶石消耗和恢复后 AP，不会确认。', False),
    'tea_view': ('出击道具与茶壶', '在队伍确认页等待茶壶轮显，或读取多道具弹窗。标出茶壶开关并读取库存。', False),
    'tea_toggle': ('切换茶壶开关', '确认后只切换一次茶壶，不点击开始任务。可再次操作恢复原设置。', True),
    'full_view': ('检查从者满仓弹窗', '识别按钮和正文，用本机文字识别区分从者、保管室和礼装上限。不关闭弹窗。', False),
    'full_manage': ('关闭满仓提示并查看保管室', '只关闭已核实的从者满仓提示。若返回关卡列表，进入保管室存入页后停止，不选卡、不存卖。', True),
    'ember_view': ('种火清单与容量', '在变还或保管室存入页核对星级、选中状态和本屏可处理数量。', False),
    'ember_layout': ('列表切到七列', '用于种火变还、存放、强化目标和梦火名单。只调到小图，不勾选卡片。', True),
    'ember_filter': ('实测四五星种火筛选', '从未选卡的变还或保管室存入页开始。清除原筛选，切到小图并筛选四五星经验值。', True),
    'ember_preview_view': ('试选到变还确认页', '只读检查是否在关卡列表或未选卡的灵基变还从者列表，不选卡。', False),
    'ember_preview': ('试选到变还确认页', '由 BBC 搓丸子进入灵基变还，排序、筛选一至五星经验卡并批量拖选。停在首批变还确认页，不提交变还，不消耗种火。', True),
    'training_view': ('强化对象与种火核验', '在七列强化目标名单定位从者，或在已选素材的强化页核对姓名、等级和 QP。', False),
    'training_detail': ('选择强化目标看详情', '从强化目标名单切到七列，按需翻页，选择指定从者后停止。不会手动添加种火或提交强化。', True),
    'lantern_view': ('梦火目标与开放等级', '在七列梦火名单定位从者，也可检查已选详情、确认框或成功页。不点开放。', False),
    'lantern_detail': ('选择从者看梦火详情', '从梦火名单切到七列，必要时筛选并翻页，核对卡面和开放等级后停在详情页。', True),
}
SERVANT = {'training_view', 'training_detail', 'lantern_view', 'lantern_detail'}
PAIRS = {'tea_view':'tea_toggle', 'ap_view':'ap_locate', 'full_view':'full_manage', 'ember_view':'ember_filter',
         'ember_preview_view':'ember_preview',
         'training_view':'training_detail', 'lantern_view':'lantern_detail'}


def _point(show, frame, point, log):
    log(f'命中位置 · ({point[0]}, {point[1]}) · 已标记，未点击。')
    show(frame, point)


def _apple(dev, cfg, frame, operate, log, show, authorize):
    a = frame[1]
    panel = apguard.panel(a)
    name = apguard.FRUIT
    other = cfg.get('allowOtherApple') in (True, 1, '1')
    # get_settings 只读。首次设置未初始化时不改变 BBC 的刷本模式。
    apple = bridge.settings().get('apple_type')
    log('BBC 首选 · ' + name.get(apple, '未取得受支持的苹果') + ' · 备用苹果' + ('允许' if other else '禁用'))
    log('行动力回复 · ' + dict(list='道具列表', amount='数量选择', confirm='确认框', header='仅识别到标题').get(panel,'未检测到窗口'))
    if panel != 'list':
        if panel == 'amount':
            log('单独数量页图标 · ' + name.get(apguard._icon(a, 137), '未识别'))
        require(not operate, '请停在行动力回复的道具列表。')
        return
    visible = apguard.choices(a)
    log('可用候选 · ' + ('、'.join(f'{name[k]} (y={y})' for k,y in sorted(visible.items(),key=lambda x:x[1])) or '本屏没有可确认的果实'))
    require(apple in name, '首选苹果未识别，无法预演补给。')
    if not operate:
        if apple in visible:
            _point(show, frame, (610, visible[apple]+28), log)
        else:
            log('首选未出现在本帧，无法据此判定耗尽。' + ('确认首选不可用后才查找其他苹果。' if other else '禁止改用其他苹果。'))
        return
    authorize(f'按 BBC 设置查找{name[apple]}。可能上下滑动，绝不点选或提交补给。')
    fresh = dev.snap()[1]
    require(apguard.panel(fresh)=='list' and apguard._check(dev,apple)==other, '窗口或补给设置已变化。')
    image, chosen, row = apguard.choose(dev, fresh, apple, other)
    log('预演命中 · ' + ('首选' if chosen == apple else '备用') + ' · ' + name[chosen])
    _point(show, (None,image,None), (610,row+28), log)


def _tea(dev, frame, operate, log, show, authorize):
    frame, control = teapot.observe(dev, first=frame)
    state = '开' if control.enabled else '关'
    log(('道具弹窗' if control.dialog else '队伍确认') + ' · 茶壶' + state)
    _point(show, frame, control.point, log)
    if not operate:
        count = teapot.stock(frame[1], 0, launch_check.empty_item)
        log(f'本机读取茶壶库存 · {count} 个。未调整开关。')
        return
    target = '关' if control.enabled else '开'
    authorize(f'茶壶当前为「{state}」，将切到「{target}」。只操作茶壶，不出击。游戏会保留开关设置。')
    teapot.apply_control(dev, control, not control.enabled)
    log(f'已核实茶壶切换到「{target}」，未出击。')


def _full(frame, log, show):
    a = frame[1]
    buttons = overflow._buttons(a)
    lines = overflow._lines(a,min(p[1] for p,_ in buttons)-38) if buttons else []
    log(f'弹窗候选 · 按钮 {len(buttons)} 个 · 正文 {len(lines)} 行')
    if not lines:
        log('未取得完整弹窗，无法判定满仓。')
        return
    values = lantern.read(a,lines+[box for _,box in buttons])
    require(len(values)==len(lines)+len(buttons),'弹窗识别结果不完整。')
    full = overflow._notice(values[:len(lines)])
    log(f'本机文字识别 · 置信度达到 87% 的正文 {sum(s>=.87 for _,s in values[:len(lines)])}/{len(lines)} 行。')
    if not full:
        log('未确认从者持有数已满，不能按从者满仓处理。')
        return
    close = [p for (p,_),(label,conf) in zip(buttons,values[len(lines):])
             if conf>=.95 and label.strip() in ('关闭','取消')]
    log(f'确认从者满仓 · 可用于关闭的按钮 {len(close)} 个。')
    if len(close)==1:
        _point(show,frame,close[0],log)
        return close[0]


def _manage(dev,frame,log,show,authorize):
    point=_full(frame,log,show)
    require(point,'请先停在带有唯一「关闭」或「取消」按钮的从者满仓提示页。')
    authorize('关闭当前从者满仓提示。若返回关卡列表，将打开保管室存入页。不会选择、存入或变还任何卡片。')
    require(overflow._inspect(dev.snap()[1])==(True,point),'满仓弹窗或关闭按钮已变化，未点击。')
    log('满仓 · 再次核验正文和关闭按钮，准备关闭提示。')
    after=overflow.dismiss(dev)
    show(after)
    if after[2] or not lantern.ispage(after[1],'main'):
        log('已关闭提示，未确认关卡列表。停在当前页，不再点击。')
        return
    log('已确认关卡列表，准备从编队菜单进入灵基保管室。')
    valid=embers.branch(dev,'store')
    image=embers.wait(dev,valid,'保管室存入列表',seconds=7)
    show((None,image,None))
    log('已停在灵基保管室存入页，未选卡、未存入。')


def _people(a):
    return lantern.people_page(a)


def _listing(a, inventory=False):
    choices = [('store','保管室存入',embers.store), ('sell','灵基变还',embers.sell)]
    if not inventory:
        choices.extend([('lantern','梦火名单',_people), ('training','强化目标',training.picker)])
    matches = [entry for entry in choices if entry[2](a)]
    require(len(matches)==1, '请打开变还或保管室存入的从者列表。' if inventory else '未确认唯一的种火、强化目标或梦火列表。')
    return matches[0]


def _layout(dev, frame, mode, log, show, authorize):
    kind, name, valid = _listing(frame[1], mode=='ember_filter')
    single = kind in ('lantern','training')
    require(embers.grid(frame[1]) and (single or embers.empty(frame[1])), '请先清空已选卡片，并等待列表尺寸图标稳定。')
    authorize(name + ' · ' + ACTIONS[mode][1] + '\n尺寸与筛选设置可能保留，不会选择种火。')
    old = embers.layout(dev,valid,lantern_list=single)
    log(f'{name} · {old} 列 → 7 列')
    if mode=='ember_filter':
        log('应用筛选 · ★4 和 ★5 · 经验值')
        ember_filter.apply(dev,kind,[4,5],lambda b:valid(b) and embers.empty(b))
        embers.layout(dev,valid)
    page = dev.snap()
    require(valid(page[1]) and embers.grid(page[1])==7 and (single or embers.empty(page[1])), '当前列表或选中状态已变化。')
    show(page)
    if mode=='ember_filter':
        _embers(dev,page[1],log)


def _embers(dev,a,log):
    if embers.qp_limit(a):
        log('变还 · QP 上限弹窗，未点击。')
        return
    if embers.sold_page(a):
        log('变还 · 完成回执，未点击。')
        return
    kind,name,_ = _listing(a, True)
    empty = embers.empty(a)
    grid = embers.grid(a)
    log(f'{name} · 列数 {grid or "未知"} · ' + ('已清空选择' if empty else '已选卡或未确认空选'))
    require(grid==7, '请先测试「列表切到七列」。')
    limit = 18 if kind=='sell' else 21
    if kind=='store' and empty:
        free = embers.read_space(dev,a)
        log(f'保管室可用 · {free} 格')
        if free==0:
            log('保管室已满，种火卡片不可选。当前可存入 0 张，未存入或变还。')
            return
        limit = min(free,limit)
    ranks = embers.cards(a,[4,5])
    log('从首张起连续可辨认的未选种火 · ' + f'★4 × {ranks.count(4)} · ★5 × {ranks.count(5)}')
    if len(ranks)<21:
        log(f'第 {len(ranks)+1} 张起存在空白、选中或非目标卡片，停止统计。')
    if not empty:
        return
    log(f'按四五星合并、单批上限预演 · 可处理 {min(len(ranks),limit)} 张。无选卡操作。')


def _sale_start(frame):
    a = frame[1]
    if embers.store(a):
        return None
    if embers.sell(a):
        return 'sell' if embers.empty(a) and embers.grid(a) else None
    if not frame[2] and lantern.ispage(a,'main'):
        return 'map'


def _sale_preview(dev,frame,operate,log,show,authorize):
    start = _sale_start(frame)
    require(start,'请停在关卡列表，或打开「灵基变还」从者列表并清空选择。')
    log('试选起点 · '+('关卡列表' if start=='map' else '灵基变还从者列表 · 未选卡'))
    if not operate:
        return
    authorize(ACTIONS['ember_preview'][1]+'\n筛选和尺寸可能保留。请在测试结束后自行取消。')
    require(_sale_start(dev.snap())==start,'页面或已选状态发生变化，未开始试选。')
    import bbc_embers
    result=bbc_embers.run(dev,'sell',[4,5],preview=True)
    if result['state']=='preview':
        def prompt(a):
            return (embers.near(a,565,29,'prompt') and embers.near(a,397,608,'cancel')
                    and embers.near(a,790,605,'confirm'))
        embers.wait(dev,prompt,'BBC 首批变还确认页，未执行提交',seconds=10)
        log('BBC 已停在变还确认页，未提交变还。请检查清单后点「取消」。')
    else:
        log('BBC 没有可试选的经验卡，未提交变还。')
    show(dev.snap())


def _training_detail(dev,frame,member,log,show,authorize):
    def in_list(a):
        return training.picker(a) and not training.popup(a) and embers.grid(a)
    require(in_list(frame[1]),'请先打开从者强化的目标选择名单。')
    authorize(f'切到七列并查找「{member["name"]}」，必要时会翻页。仅选中强化目标，游戏可能自动推荐种火，不会提交强化。')
    require(in_list(dev.snap()[1]),'已离开强化目标名单，未操作。')
    log('强化 · 核对列表尺寸并按当前排序查找目标头像。')
    require(training.choose(dev,member),'名单中未找到可选择的目标，未提交强化。')
    a=embers.wait(dev,lambda b:training.chosen(b) and not training.picker(b) and not training.popup(b),
                  '强化目标详情',seconds=7)
    show((None,a,None))
    log('已进入强化详情，开始复核姓名与当前等级，不会点击强化。')
    values=lantern.read(a,[[70,619,320,649],[120,619,276,647],[440,449,587,501],[450,454,575,498]])
    require(len(values)>=3 and lantern.verified_name(member,values[:2]),'已停在强化详情，未能核对从者姓名，请检查当前目标。')
    levels=set()
    for lv,conf in values[2:]:
        match=re.fullmatch(r'(\d{1,3})/(\d{1,3})',lv.replace(' ',''))
        if match and conf>=.85 and 0<int(match[1])<=int(match[2])<=120:
            levels.add(f'Lv.{match[1]}/{match[2]}')
    level=levels.pop() if len(levels)==1 else '等级未读清'
    log(f'目标已核对 · {member["name"]} · {level} · 停在详情，未提交强化。')
    if training.materials(a):
        _training(a,(None,a,None),member,log,show)


def _training(a,frame,member,log,show):
    if training.popup(a):
        log('强化确认框 · 单帧无法复核提交前材料，未点击。')
    elif training.picker(a):
        require(embers.grid(a)==7, '请将强化目标切到七列。')
        p = training.find(a,member['id'])
        require(p, '当前页未识别到选定目标，未翻页。')
        _point(show,frame,p,log)
    elif training.home(a):
        log('强化页 · 尚未选择目标。')
    elif training.chosen(a):
        ranks = training.materials(a)
        log(f'完整可辨认的强化材料 · ★4 × {ranks.count(4)} · ★5 × {ranks.count(5)}')
        require(ranks, '没有可核实的连续四五星种火，请检查素材栏。')
        plan = training.plan(a,dict(member,level=120),[4,5],20)
        require(plan, '未通过目标姓名、升级范围或 QP 核对，请检查所选目标和画面。')
        _, before, after, cost = plan
        log(f'预览 · Lv.{before} → Lv.{after} · {cost:,} QP · 仅按游戏等级上限核对，未提交强化。')
    else:
        raise RuntimeError('请打开强化目标名单或从者强化页。')


def _detail(a,member,log):
    readings = lantern.detail_values(a,member)
    require(len(readings)==2,'未读到完整的前后等级。')
    log('本机等级识别 · ' + ' → '.join(f'{v[:12]} ({conf:.1%})' for v,conf in readings))
    match = re.fullmatch(r'1[0-4]/(1[1-5])',readings[1][0].replace(' ',''))
    require(match, '未确认开放后的羁绊上限。')
    level = int(match[1])
    lantern.levels(readings,level)
    state = '可用' if lantern.open_enabled(a) else '不可用'
    log(f'匹配目标 · Lv.{level-1} → Lv.{level} · 开放按钮{state}。未点击开放。')


def _lantern(dev,frame,member,operate,log,show,authorize):
    a = frame[1]
    if operate:
        require(_people(a) and embers.grid(a),'请先手动进入梦火可开放名单。')
        authorize(f'将名单切到七列，必要时筛选、翻页，选择「{member["name"]}」。仅进入详情，不点击开放。')
        import lantern_picker
        lantern_picker.select(dev,lantern._prepare_people(dev),member['id'])
        a = lantern.wait(dev,lantern.detail_page,seconds=6,label='梦火详情')
        show((None,a,None))
        _detail(a,member,log)
    elif _people(a):
        require(embers.grid(a)==7, '请将梦火名单切到七列。')
        _point(show,frame,lantern.target(a,member['id']),log)
    elif lantern.ispage(a,'popup','question','decide','cancel'):
        log('梦火二次确认框 · 未点击。')
    elif lantern.success_page(a):
        log('梦火开放成功页 · 未写入进度。')
    else:
        _detail(a,member,log)


def run(dev,cfg,frame,req,log,show,authorize):
    mode = req.mode
    require(mode in ACTIONS,'未知的资源测试项。')
    a = frame[1]
    log('资源检查 · '+ACTIONS[mode][0])
    if mode in ('ap_view','ap_locate'):
        _apple(dev,cfg,frame,mode=='ap_locate',log,show,authorize)
    elif mode=='stone_view':
        require(apguard.panel(a)=='confirm','请停在行动力回复确认框。')
        after = supply.proof(a)
        log('画面提示消耗 1 个圣晶石 · 恢复后 AP ' + (str(after) if after else '未读清') + ' · 未授权、未确认。')
    elif mode in ('tea_view','tea_toggle'):
        _tea(dev,frame,mode=='tea_toggle',log,show,authorize)
    elif mode=='full_view':
        _full(frame,log,show)
    elif mode=='full_manage':
        _manage(dev,frame,log,show,authorize)
    elif mode=='ember_view':
        _embers(dev,a,log)
    elif mode in ('ember_layout','ember_filter'):
        _layout(dev,frame,mode,log,show,authorize)
    elif mode in ('ember_preview_view','ember_preview'):
        _sale_preview(dev,frame,mode=='ember_preview',log,show,authorize)
    else:
        person = filters.index().get(str(req.target))
        require(person,'请先选择要核对的从者。')
        member = dict(id=str(person['id']),name=person['name'])
        log(f'本次目标 · {member["name"]} · ID {member["id"]}')
        if mode=='training_view':
            _training(a,frame,member,log,show)
        elif mode=='training_detail':
            _training_detail(dev,frame,member,log,show,authorize)
        else:
            _lantern(dev,frame,member,mode=='lantern_detail',log,show,authorize)
