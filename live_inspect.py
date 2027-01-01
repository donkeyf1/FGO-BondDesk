"""实机测试器的单帧只读检查。只用传入的 BBC 配置、游戏截图与本地图库。"""
import cv2
import numpy as np

import apguard
import cardlayout
import cevision as ce
import embers
import filters
import gear
import teapot
import lantern
import lineup
import navigation as nav
import overflow
import relaunch
import resultvision as rv
import runner
import training
import vision


PAGES = dict(confirm='队伍确认', edit='队伍编制', arrange='变更配置', sv='从者选择',
             ce='通常礼装选择', reward='报酬提升礼装选择', dialog='冠位礼装三栏', transfer='礼装转移确认')
RESULTS = dict(battle='战斗', victory='战斗结果', loot='战利品', repeat='连续出击',
               bond='升级提示', defeat='撤退提示', support_lost='支援失效', friend='好友申请',
               disconnect='退出或重试提示', ap='行动力回复', unknown='未确认战斗或结算页')
RESOURCE_ERRORS = (ValueError, RuntimeError, OSError, KeyError, StopIteration, cv2.error)


def _support(cfg):
    index = cfg.get('assistIdx')
    return index + 1 if type(index) is int and index in range(6) else None


def _script(cfg):
    if cfg.get('server') != 'CH':
        return ['BBC 第一标签页没有可读取的国服配置。']
    support = _support(cfg)
    out = ['BBC 国服脚本 · 依赖按开场站位计算，战斗换人后追踪原位置。']
    if not support:
        out.append('BBC 助战位无效，请核对第一标签页。')
    try:
        refs = lineup.references(cfg)
    except (RuntimeError, ValueError, TypeError) as exc:
        refs = None
        out.append('无法确认脚本依赖 · ' + str(exc))
    for n in range(1, 7):
        name = cfg.get(f'servant_{n-1}_name') or '未填写'
        role = ['助战'] if n == support else []
        if refs is None:
            role.append('依赖未知')
        elif n in refs:
            role.append('脚本依赖 ' + '、'.join(sorted(refs[n])))
        out.append(f'{n} 号位  {name}  ·  ' + (' · '.join(role) or '脚本未引用'))
    sn = cfg.get('master_equip')
    try:
        master = gear.resources(sn)[0] if type(sn) is int else '未设置'
    except RESOURCE_ERRORS:
        master = f'编号 {sn}，本地服装资料未匹配'
    out.append('目标御主装备 · ' + master)
    for key, label in [('addFriend', '申请好友'), ('fullFriendshipStop', '满绊停止'),
                       ('allowOtherApple', '备用苹果')]:
        out.append(label + ' · ' + {0:'关', 1:'开', '0':'关', '1':'开'}.get(cfg.get(key), '未读到'))
    return out


def _card(info):
    if info.get('empty'):
        return '空栏'
    text = info.get('name') if info.get('recognized') else '卡名未识别'
    if info.get('conflict'):
        text += '（冲突）'
    if info.get('mlb') is True:
        text += ' · 满破'
    return text


def _team(frame, cfg):
    raw, a, page = frame
    if page == 'dialog' and raw:
        pair = ce.inspect_grand(raw)
        if pair['dialog']:
            return ['冠位三栏弹窗', '通常 · ' + _card(pair['ce']), '报酬提升 · ' + _card(pair['grand'])]
    if page not in ('confirm', 'edit', 'arrange'):
        return ['请停在队伍确认、编制或变更配置页，再读取六个位置。']
    support = vision._support(a, ce.MAA)
    expected = _support(cfg)
    out = ['游戏助战 · ' + (f'第 {support} 位' if support else '标记未能唯一识别')]
    if expected:
        out.append(f'BBC 助战 · 第 {expected} 位' + ('，与游戏不符' if support and expected != support else ''))
    crowns = runner._crowns(a)
    for slot in vision._identify(a, ce.MAA):
        n = slot['slot']
        role = ('助战 ' if n == support else '') + ('冠位 ' if n in crowns else '')
        name = slot['name'] if slot['recognized'] else '未识别'
        x = ce._SLOTS[n-1]
        try:
            if n in crowns and runner._bond_emblem(a, x):
                card = '牵绊栏轮显中'
            else:
                card = _card(ce._inspect_card(a[435:520, x:x+188], n))
        except RESOURCE_ERRORS:
            card = '礼装图库不可用'
        out.append(f'{n} 号位  {role}{name}  ·  匹配 {slot["score"]:.1%}  ·  {card}')
    if crowns:
        out.append('冠位只显示当前轮显的卡面，单帧无法核实所有礼装。可打开三栏弹窗后再次读取。')
    return out


def _supply(a):
    kind = apguard.panel(a)
    if kind:
        label = {'list':'道具列表', 'amount':'数量选择', 'confirm':'确认框'}.get(kind, '仅标题，待稳定')
        out = ['行动力回复 · ' + label]
        if kind == 'list':
            try:
                visible = sorted(apguard.choices(a).items(), key=lambda pair: pair[1])
                out.append('本屏果实 · ' + ('、'.join(apguard.FRUIT[k] for k, _ in visible) or '未识别'))
            except RuntimeError:
                out.append('果实图标位置不明确。')
        return out
    if gear.panel(a):
        tea = teapot.tea_switch(a)
        return ['出击道具 · 茶壶' + (('开启' if tea[1] else '关闭') if tea else '状态不明')]
    tea = teapot.tea_state(a)
    if tea is not None:
        return ['出击道具 · 茶壶' + ('开启' if tea else '关闭')]
    screens = ((embers.qp_limit, '变还 · QP 上限提醒'), (embers.sold_page, '变还 · 完成回执'),
               (embers.sell, '种火 · 变还列表'), (embers.store, '种火 · 保管室存入列表'),
               (training.popup, '从者强化 · 确认框'), (training.picker, '从者强化 · 选择目标'),
               (training.home, '从者强化 · 尚未选择目标'), (training.chosen, '从者强化 · 已选目标'),
               (lantern.success_page, '梦火 · 上限开放结果'),
               (lantern.people_page, '梦火 · 选择从者'))
    for check, title in screens:
        if check(a):
            return [title]
    for keys, label in [(('popup','question','decide','cancel'), '二次确认框'),
                        (('title','select','open','cost'), '开放详情'),
                        (('title','empty','back'), '选择目标前')]:
        if lantern.ispage(a, *keys):
            return ['梦火 · ' + label]
    # overflow.detect 会调用外部 OCR 并写入诊断。此处只报告几何候选。
    buttons = overflow._buttons(a)
    if buttons and overflow._lines(a, min(p[1] for p, _ in buttons) - 38):
        return ['检测到通用弹窗，仅凭按钮和排版无法判断是否满仓。']
    return []


def _rewards(a, cfg):
    card = nav.bond_card_action(a)
    if card:
        return [{nav.BOND_UP:'牵绊等级提升奖励', nav.CE_SHOW:'羁绊礼装展示', nav.CE_INFO:'羁绊礼装详情'}[card[0]]]
    if nav.award_prompt(a) or nav.experience_page(a):
        return ['御主经验值或奖励提示']
    result = rv.friend_prompt(a)
    if not result:
        # detect_frame 的退出分支会启动 OCR。先用相同的模板和缩放检查该分支。
        templates = rv._templates(rv.MAA)
        small = cv2.cvtColor(cv2.resize(a, (640,360), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        if rv._match(a, small, templates['exit']):
            return ['支援角色不存在'] if rv._match(a, small, templates['lost']) else ['退出弹窗 · 未读取正文']
        result = rv.detect_frame(a)
    if result['kind'] == 'unknown':
        return []
    out = [RESULTS.get(result['kind'], '其他提示') + ' · ' + result['evidence']]
    if result['kind'] == 'friend' and (result.get('limit_reached') or result.get('already_sent')
                                       or cfg.get('addFriend') in (0, 1, '0', '1')):
        action = nav.friend_action(result, cfg.get('addFriend') in (1, '1'))
        if action:
            out.append('预计处理 · ' + action[0] + '（本次不点击）')
    if result['kind'] in ('victory','loot','repeat'):
        out.append('单帧仅用于识别页面，不据此记账。')
    return out


def _page(a, page, cfg):
    if page in PAGES:
        out = ['当前页面 · ' + PAGES[page]]
        if page in ('confirm','edit','arrange','dialog'):
            out.append('可测试 · 队伍与礼装识别')
            if page == 'confirm' and teapot.tea_state(a) is not None:
                out.append('可测试 · 出击道具识别')
        elif page in cardlayout.TARGET:
            state = filters.button(a, page)
            out.append('当前筛选 · ' + {True:'已启用', False:'未启用', None:'未识别'}[state])
            out.append('换队目标尺寸 · ' + cardlayout.TARGET[page] + '图')
        return out
    if filters.sv_dialog(a):
        bond = filters.bond_box(a)
        return ['筛选设定'] + (['牵绊点数提升 · ' + ('已勾选' if bond[1] else '未勾选')] if bond else [])
    if gear.selector(a):
        return ['御主装备选择页']
    known = relaunch.known(a, {})
    if known:
        return ['当前页面 · ' + known[0], '请手动进入要测试的页面，然后重新检查。']
    supply = _supply(a)
    if supply and not supply[0].startswith('检测到通用弹窗'):
        return supply + ['可测试 · 补给、种火与梦火识别']
    try:
        if nav.assist_page(a):
            return ['助战选择页']
        if nav.last_quest(a, {}):
            return ['关卡列表 · 识别到唯一「上次执行」标记']
    except RESOURCE_ERRORS:
        pass
    try:
        rewards = _rewards(a, cfg)
    except RESOURCE_ERRORS:
        if supply:
            return supply
        raise
    if rewards:
        return rewards + ['可测试 · 战斗与结算识别']
    return supply or ['未识别当前页面。请等动画结束后重新截图。']


def inspect_frame(frame, cfg, mode='page') -> list[str]:
    """frame 与 Device.snap 同形。script 仅使用 BBC 配置，不要求画面。"""
    cfg = cfg or {}
    if mode == 'script':
        return _script(cfg)
    if mode not in ('page', 'team', 'rewards', 'supply'):
        raise ValueError('未知的只读测试。')
    if not frame or len(frame) != 3 or getattr(frame[1], 'shape', ()) != (720, 1280, 3) or frame[1].dtype != np.uint8:
        return ['需要国服 1280×720 横屏截图，当前未执行识别。']
    _, a, page = frame
    try:
        if mode == 'team':
            return _team(frame, cfg)
        if mode == 'rewards':
            return _rewards(a, cfg) or ['本帧未识别到战斗或结算标记。']
        out = _page(a, page, cfg) if mode == 'page' else _supply(a)
        if not out:
            out = ['本帧未识别到补给、种火、强化或梦火页面。']
        size = cardlayout.size(a)
        if size or page in cardlayout.TARGET:
            out.append('左下角尺寸 · ' + (size + '图' if size else '未识别'))
        return out
    except RESOURCE_ERRORS as exc:
        return [f'此页识别未完成（{type(exc).__name__}）。请检查本地 BBC 与国服识别资源。']
