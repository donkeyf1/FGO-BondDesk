"""自动周回的进入、断点补记和回关导航。这里只选助战，不启动战斗。"""
import hashlib
import re
import time
import admission
import bridge
import deskcfg
import device
import ds_recovery as ds
import feed_task
import navigation
import overflow
import relaunch
import run_recovery
import stagegoals
from device import require
from runstate import Run, Result, Action, NEXT, RETRY, SKIP, feed_message


class PauseDeviceMismatch(RuntimeError):
    """未认领旧断点，不能把其他设备的进度写回原存档。"""


def pause_device(serial):
    """端点仅用于比对特殊断点，不改变方案键，也不持久化模拟器启动标识。"""
    local = bridge.em.serial(serial)
    return hashlib.sha256(('BondDesk/pause/' + local).encode('ascii')).hexdigest() if local else ''


def _check_pause_device(run: Run):
    saved = run.info.get('pauseDevice')
    current = bridge.em.serial(device.SERIAL)
    if current and isinstance(saved, str) and re.fullmatch('[0-9a-f]{64}', saved):
        if pause_device(current) == saved:
            return
        # emulator-xxxx 与本机端口不能按端口数字猜测。只读比对仍在线的两个别名，
        # 不发起新连接，也不把 boot_id 写入断点或日志。
        try:
            devices = deskcfg.devices()
            other = next((s for s in devices.ports if pause_device(s) == saved), None)
            if other and current in devices.ports and devices.same(current, other):
                return
        except (OSError, RuntimeError):
            pass
    raise PauseDeviceMismatch('无法核对暂停时的模拟器，未接管战斗或关闭行动力回复列表。'
                              '请切回原设备，或手动回到原关卡助战页或队伍确认页，核对进度后再继续。')


def _entry_frame(dev):
    """启动周回时只退出已识别的选卡列表，不提交现有草稿。"""
    frame = dev.snap()
    if frame[2] not in device.cardlayout.TARGET:
        return frame
    kind = frame[2]
    dev.log('启动时位于' + device.cardlayout.LABEL[kind] + '选择页，关闭列表后重新核对队伍。')
    frame = dev.act(frame, (87, 40), (*device.HOME, 'dialog'), delay=1)
    if frame[2] == 'dialog' and kind in ('ce', 'reward'):
        frame = dev.act(frame, (439, 561), device.HOME, delay=1)
    require(frame[2] == 'confirm', '已关闭列表，当前编制仍未确认。请先处理未保存的队伍，再从队伍确认页启动。')
    return frame


def can_claim(info, first):
    return bool(info.get('pending') and info.get('state') == 'uncertain'
                and info.get('next') == first
                and (info.get('battlePaused') is True or
                     re.search(r'只核实到 0/[1-9][0-9]* 次结算', info.get('reason', ''))))


def _close_paused_ap_list(run: Run):
    """只关闭本批结算后留下的未选道具列表。失败不再点，不确认也不重放补给。"""
    dev = run.dev
    guard = navigation.apguard
    def permitted():
        return not run.cancelled() and not (run.meter and run.meter.pending) and dev.bbc_active is not True

    def returned(image, page):
        if page == 'confirm' or navigation.assist_page(image):
            return True
        screen = navigation.rv.detect_frame(image)
        return ((screen['kind'] in ('victory', 'loot', 'repeat') and screen['proof'])
                or screen['kind'] == 'friend' or screen.get('bond_reward')
                or (screen['kind'] == 'unknown' and navigation.last_quest(image, run.quest)))

    def ready(frame):
        return permitted() and not guard.panel(frame[1]) and returned(frame[1], frame[2])

    require(permitted(),
            '已取消或补给结果待核实，未关闭回复列表。' + guard.STOP)
    dev.guard()
    time.sleep(.2)
    require(guard.panel(dev.snap()[1]) == 'list' and not bridge.state()['device_running']
            and permitted(), '行动力回复列表或 BBC 状态已变化，未点击。' + guard.STOP)
    run.log('已核对暂停时留下的行动力回复列表，仅点一次「关闭」。')
    dev.run('shell', 'input', 'tap', 640, 616)
    for _ in range(12):
        time.sleep(.3)
        _, image, page = dev.snap()
        kind = guard.panel(image)
        if kind in ('confirm', 'amount'):
            break
        if kind:
            continue
        if returned(image, page):
            return image
    if (not kind and permitted() and ds.fallback(dev, image, '补给列表关闭后', ready=ready,
                cause='已关闭暂停时的行动力列表，等待返回原流程超时')):
        for _ in range(8):
            if not permitted():
                break
            dev.guard()
            frame = dev.snap()
            if ready(frame):
                return frame[1]
            if guard.panel(frame[1]):
                break
            time.sleep(.4)
    raise RuntimeError('未确认已离开回复列表并返回原流程，不重复点击。' + guard.STOP)


def _acknowledged_map(run, entry, due):
    """旧版支援失效留下的未结算断点。须玩家已确认、仍是原局、关卡名和难度一致。"""
    info=run.info
    if (not run.ack or due or run.in_battle or run.initial_assist or info.get('state')!='uncertain'
            or info.get('pending') is not True or info.get('next')!=run.first
            or not info.get('last') or info.get('last')!=getattr(run,'last',None)
            or info.get('battlePaused') or info.get('unsettledBattle')
            or info.get('resumeLogin') or (run.meter and run.meter.pending)):
        return False
    import questguard
    target=questguard.card_name(run.quest.get('name'))
    if not target or navigation.rv.detect_frame(entry)['kind']!='unknown':
        return False
    card=questguard.named(questguard.scan(entry,target),target)
    if not card:return False
    point=navigation.last_quest(entry,run.quest)
    return bool(point and abs(card[0]-point[0])<166 and abs(card[1]-point[1])<64)


def inspect_entry(run: Run, startup_exit, due):
    dev = run.dev
    # 玩家手动完成了已暂停的同一局。补记分支核实前不导航、不重登、不续战。
    if run.bundle.get('_claim_bond') is True:
        if run.info.get('battlePaused') is True:
            _check_pause_device(run)
        return dev.snap()[1]
    allow_battle=not due and relaunch.can_resume(run.info,run.first,getattr(run,'last',None))
    if allow_battle and run.info.get('resumeLogin') is True:
        _check_pause_device(run)
        if run.info.get('unsettledBattle') is True:
            require(run.ack,'请先核对上次中断的战斗。')
            run.bundle['_resume_fight']=run.first
            if run.info.get('scoreOrder'):
                run.bundle['_battle_columns']=(run.first,run.first,run.info['scoreOrder'])
    if not startup_exit and ds.enabled() and (run.first > 1 or allow_battle):
        page = relaunch.known(dev.snap()[1], run.quest)
        startup_exit = bool(page and page[0] in (
            '加载完成', '标题页', '游戏公告', '游玩指引', '友情点数', '终端中的终章', '终章光谱节点',
            '迦勒底之门','每日任务'))
    if startup_exit:
        require(not run.meter or not run.meter.pending, '补给待核实，不重复提交。')
        if allow_battle:
            run.bundle['_resume_login']=run.first
            run.log(f'按原方案第 {run.first} 局的重登断点恢复，优先续接原战斗。')
        run_recovery.resume_game(run,allow_battle=allow_battle,acknowledged=run.ack)
    entry = _entry_frame(dev)[1]
    if admission.refused(dev, entry, run.quest):
        raise admission.OutOfPasses()
    # 玩家可能从保管室、变还或强化分类页启动。只有明确空选、无未结算战斗、
    # 无补给待核实、无正在运行的 BBC 时才允许沿原关卡路线返回。
    from_inventory = False
    if (not startup_exit and not allow_battle and not run.info.get('pending')
            and not run.bundle.get('_resume_fight') and not dev.bbc_active
            and not (getattr(run,'meter',None) and run.meter.pending)):
        import embers
        if embers.return_menu(entry):
            dev._inventory_resume=run.first
            try:
                entry=embers.verify_native_return(dev,run.quest,startup=True)
                from_inventory=True
            finally:
                vars(dev).pop('_inventory_resume',None)
    if (run.ack and not due and can_claim(run.info,run.first)
            and navigation.rv.detect_frame(entry)['kind'] == 'battle'):
        # 旧版 0 次结算断点没有设备摘要，要求玩家明确核对，并且保持相同的起止局。
        if run.info.get('battlePaused') is True or 'pauseDevice' in run.info:
            _check_pause_device(run)
        else:
            require(run.info.get('last')==run.last,'旧战斗断点的结束局已变化，请按原范围恢复。')
        # to_team 和出击前分别重读原战斗。此处不多取一帧，以免错过瞬时结算。
        run.in_battle = run.live_battle = True
        run.log(f'已确认第 {run.first} 局仍在战斗，沿用当前队伍继续。')
    if ds.enabled() and relaunch.battle_prompt(entry):
        require(allow_battle, '未能对应此战斗的手帐记录，未操作续战。')
        run.bundle['_resume_login']=run.first
        run.in_battle = True
    if run.bundle.get('_resume_fight')==run.first and not run.in_battle:
        result=navigation.rv.detect_frame(entry)
        require(not result.get('proof') and not _reward_kind(entry),
                '仍在上一场结算页，请先核对并补记这一局，未重复出击。')
        if run.ack and (navigation.last_quest(entry,run.quest) or navigation.assist_page(entry)
                        or dev.snap()[2]=='confirm'):
            run.log('已按玩家核实的未通关进度恢复。')
            run.bundle.pop('_resume_fight',None)
            run.checkpoint('ready')
            run.info=dict(run.info,state='ready',pending=False)
    popup = navigation.apguard.panel(entry)
    if (popup == 'list' and not startup_exit and run.info.get('apListPaused') is True
            and run.info.get('state') == 'paused' and run.info.get('pending') is False
            and run.info.get('next') == run.first and run.first > 1):
        _check_pause_device(run)
        entry = _close_paused_ap_list(run)
    elif popup:
        raise RuntimeError('启动时已有行动力回复窗口，无法核对来源。' + navigation.apguard.STOP)
    run.initial_assist = navigation.assist_page(entry)
    # 梦火成功回执可能已写入，而上次进程仍停在 pending=feeds。
    # 只放行已确认恢复且该时点已无待开放目标的梦火断点，不放行未核实的战斗。
    feed_resolved = (run.ack and run.info.get('state') == 'feeds' and not due
                     and bool(feed_message(run.bundle, run.first - 1)))
    run.returned = bool(startup_exit or from_inventory or (run.first > 1 and run.info.get('next') == run.first
                        and (not run.info.get('pending') or feed_resolved)
                        and navigation.last_quest(entry, run.quest)))
    if not run.returned and _acknowledged_map(run,entry,due):
        run.returned=True
        run.log(f'已按核对过的未结算断点找到原关卡，从第 {run.first} 局重新选助战。')
    if run.returned and feed_resolved and not startup_exit:
        run.log(f'梦火断点已核对，从关卡列表返回第 {run.first} 局，不重复开放。')
    return entry


def _reward_kind(image):
    result = navigation.rv.detect_frame(image)
    return next((k for k in ('bond_reward', 'bond_summary') if result.get(k)), None)


def _claim_scores(run, entry, current, *, order=None):
    # 沿用原局的出击顺序。旧存档没有映射时，只补记进度和方案估算。
    if order is None:order = run.info.get('scoreOrder')
    if isinstance(order,tuple):order=list(order)
    if (not run.bundle.get('_scores') or not isinstance(order, list) or len(order) != 5
            or not all(type(i) is int for i in order) or sorted(order) != list(range(5))):
        return None
    from bondscore import Observations
    obs = Observations(run.quest.get('bond'))
    for frame in (entry,current):
        try:obs.see(frame)
        except Exception:continue
    rows = obs.result()
    return [rows[i] for i in order] if rows else None


def claim(run: Run, entry, due) -> Result:
    if not run.bundle.get('_claim_bond'):
        return SKIP
    seen = _reward_kind(entry)
    require(run.ack and can_claim(run.info, run.first) and not due and seen
            and not run.cancelled() and not bridge.state()['device_running'],
            '未核对到本局牵绊结算页，未补记也未重刷。')
    current = run.dev.snap()[1]
    require(_reward_kind(current) == seen and not run.cancelled()
            and not bridge.state()['device_running'], '未核对到本局牵绊结算页，未补记也未重刷。')
    rows = _claim_scores(run, entry, current) if seen == 'bond_summary' else None
    if run.meter:
        run.meter.claim(run.first,run.dev.refill_apple)
    run.number += 1
    if rows:
        run.progress(run.number, rows)
        run.log(f'补记第 {run.first} 局 · 读到 {sum(bool(x) for x in rows)} 位的羁绊加点与 NEXT。')
        if run.bundle.get('_catch_up'):
            run.bundle.setdefault('_score_history', {})[run.first] = rows
    else:
        run.progress(run.number)
        if run.bundle.get('_scores'):
            run.log('补记未取得可对应的羁绊读数，按方案估算。')
    run.checkpoint('ready' if run.number <= run.last else 'done')
    run.log(f'已按确认补记第 {run.first} 局的牵绊结算，不重复出击。')
    end = run.step['end']
    goals = run.bundle.get('_goals', {}).get(end) if run.bundle.get('_end_on_cap') else None
    if seen == 'bond_reward':
        card = navigation.bond_card_action(entry)
        if card and card[0] == navigation.BOND_UP:
            navigation.BondCardTask().step(run.dev, entry, card)
        if goals and run.first < end <= run.last:
            sid = stagegoals.reward_target(entry, run.step, goals)
            if sid and set(goals) == {sid}:
                run.bundle['_cut'](run.first, end, goals)
                run.skipped = end - run.first
                run.number = end + 1
                run.log(f'升绊奖励确认目标已满 Lv.{goals[sid]}，省下 {run.skipped} 局。')
                run.checkpoint('ready' if run.number <= run.last else 'done')
    msg = feed_message(run.bundle, run.number - 1)
    if msg:
        return feed_task.manual(run, msg)
    if run.number > run.last:
        return Result(Action.FINISH, '已补记本段最后一局，未重新出击。')
    return NEXT


def _grand_entry_start(run, image, due):
    """自动运行可从目标的入场框开始，或接回旧版同一局的断点。"""
    if due or run.quest.get('ap') not in (40,'40'):return False
    expected=navigation.questguard.grand_dialog_title(run.quest.get('name'))
    if not expected:return False
    info=run.info
    new=not info and run.first==1
    paused=(run.first>1 and info and info.get('state')=='paused' and info.get('next')==run.first
            and info.get('pending') is False and info.get('last')==run.last
            and str(info.get('reason','')).startswith('换段时未能确认结算'))
    if (not (new or paused) or run.number!=run.first or run.in_battle or run.live_battle or run.sent
            or any(info.get(k) for k in ('resumeLogin','battlePaused','unsettledBattle','apListPaused'))
            or (run.meter and run.meter.pending) or run.dev.bbc_active or run.cancelled() or run.returned):return False
    decision=navigation._grand_read(image,expected)
    # 新方案没有此前的选关记录，只接清晰匹配的正常入场，不接补给或模糊画面。
    return bool(decision and (not new or decision==('任务开始','')))


def to_team(run: Run, entry, due) -> Result:
    dev, info, bundle = run.dev, run.info, run.bundle
    if run_recovery.if_full(run).action is Action.NEXT:
        run.returned = True

    def back(**kwargs):
        try:
            navigation.back_to_team(dev, run.quest, run.step, run.cfg, **kwargs)
        except navigation.ReturnPaused:
            # 已结算且还未选下一关。保留正常暂停断点，不把手动操作报成识别故障。
            control = bundle.get('_pause_control')
            if (control and control.mode == 'now' and run.cancelled() and run.number > run.first
                    and not (run.sent or run.feeding or run.in_battle or run.live_battle)
                    and dev.bbc_active is False and not (run.meter and run.meter.pending)
                    and bridge.same_config(bridge.bbc_idle(), run.cfg)):
                from widget_control import RoundPause
                raise RoundPause(immediate=True) from None
            raise

    try:
        if run.in_battle:
            if run.live_battle:
                require(navigation.rv.detect_frame(dev.snap()[1])['kind']=='battle', '原战斗画面已变化，请核对本局。')
            else:
                require(ds.enabled() and relaunch.battle_prompt(dev.snap()[1]), '未看到原战斗续接提示。')
            run.returned = False
        elif getattr(run,'prepared_route',None) in ('confirm','assist','list'):
            route,run.prepared_route=run.prepared_route,''
            dev.guard()
            require(run_recovery.prep_page(run,dev.snap())==route,'恢复时画面再次变化，未点击。')
            if route=='assist':
                navigation.select_support(dev,run.step,run.cfg)
            elif route=='list':
                back(verified_list=True)
        elif run.number == run.first and run.initial_assist and not run.returned:
            navigation.select_support(dev, run.step, run.cfg)
        elif run.returned:
            run.services.refresh_apple(dev)
            back(verified_list=True)
            run.returned = False
        elif run.number > run.first:
            run.refresh()
            run.services.refresh_apple(dev)
            back()
        elif (run.ack and run.first > 1 and bundle.get('_strict_slots') and info.get('next') == run.first
              and info.get('state') == 'uncertain' and info.get('pending') and not due
              and navigation.rv.bond_reward(entry) and navigation.rv.bond_reward(dev.snap()[1])):
            run.services.refresh_apple(dev)
            run.log(f'已核对存档，处理上一局的升绊奖励，从第 {run.first} 局恢复，不重复计数。')
            back()
        elif not info and run.first==1 and _grand_entry_start(run,entry,due):
            bridge.assist_ready()
            run.services.refresh_apple(dev)
            back(resume_grand=True)
        elif info and info['next'] == run.first and info['state'] in ('ready', 'done', 'paused') and not info['pending']:
            _, image, page = dev.snap()
            screen = navigation.rv.detect_frame(image)
            if page != 'confirm' and ((screen['kind'] in ('victory', 'loot', 'repeat') and screen['proof'])
                                      or (run.first > 1 and (screen['kind'] == 'friend' or screen.get('bond_reward')))):
                back()
            elif (not page and screen['kind']=='unknown' and _grand_entry_start(run,image,due)):
                bridge.assist_ready()
                run.services.refresh_apple(dev)
                back(resume_grand=True)
            elif (page != 'confirm' and bundle.get('_session') and screen['kind']=='unknown'
                  and (navigation.last_quest(image,run.quest) or navigation.scroll_list(dev,image,run.quest))):
                back(verified_list=True)
    except overflow.Full:
        run_recovery.cleanup(run)
        run.returned = True
        return RETRY
    run.refresh()
    return NEXT
