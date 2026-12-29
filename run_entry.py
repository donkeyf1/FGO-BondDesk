"""自动周回的进入、断点补记和回关导航。这里只选助战，不启动战斗。"""
import re
import bridge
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
                and re.search(r'只核实到 0/[1-9][0-9]* 次结算', info.get('reason', '')))


def inspect_entry(run: Run, startup_exit, due):
    dev = run.dev
    if not startup_exit and ds.enabled() and run.first > 1:
        page = relaunch.known(dev.snap()[1], run.quest)
        startup_exit = bool(page and page[0] in (
            '加载完成', '标题页', '游戏公告', '游玩指引', '友情点数', '终端中的终章', '终章光谱节点'))
    if startup_exit:
        require(not run.meter or not run.meter.pending, '补给待核实，不重复提交。')
        run.in_battle = relaunch.resume(dev, run.quest, allow_battle=not due and relaunch.can_resume(run.info, run.first))
    entry = _entry_frame(dev)[1]
    if ds.enabled() and relaunch.battle_prompt(entry):
        require(not due and relaunch.can_resume(run.info, run.first), '未能对应此战斗的手帐记录，未操作续战。')
        run.in_battle = True
    if navigation.apguard.panel(entry):
        raise RuntimeError('启动时已有行动力回复窗口，无法核对来源。' + navigation.apguard.STOP)
    run.initial_assist = navigation.assist_page(entry)
    # 梦火成功回执可能已写入，而上次进程仍停在 pending=feeds。
    # 只放行已确认恢复且该时点已无待开放目标的梦火断点，不放行未核实的战斗。
    feed_resolved = (run.ack and run.info.get('state') == 'feeds' and not due
                     and bool(feed_message(run.bundle, run.first - 1)))
    run.returned = bool(startup_exit or (run.first > 1 and run.info.get('next') == run.first
                        and (not run.info.get('pending') or feed_resolved)
                        and navigation.last_quest(entry, run.quest)))
    if run.returned and feed_resolved and not startup_exit:
        run.log(f'梦火断点已核对，从关卡列表返回第 {run.first} 局，不重复开放。')
    return entry


def _reward_kind(image):
    result = navigation.rv.detect_frame(image)
    return next((k for k in ('bond_reward', 'bond_summary') if result.get(k)), None)


def claim(run: Run, entry, due) -> Result:
    if not run.bundle.get('_claim_bond'):
        return SKIP
    seen = _reward_kind(entry)
    require(run.ack and can_claim(run.info, run.first) and not due and seen
            and not run.cancelled() and not bridge.state()['device_running']
            and _reward_kind(run.dev.snap()[1]) == seen and not run.cancelled()
            and not bridge.state()['device_running'], '未核对到本局牵绊结算页，未补记也未重刷。')
    run.number += 1
    run.progress(run.number)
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


def to_team(run: Run, entry, due) -> Result:
    dev, info, bundle = run.dev, run.info, run.bundle
    if run_recovery.if_full(run).action is Action.NEXT:
        run.returned = True

    def back(**kwargs):
        navigation.back_to_team(dev, run.quest, run.step, run.cfg, **kwargs)

    try:
        if run.in_battle:
            require(ds.enabled() and relaunch.battle_prompt(dev.snap()[1]), '未看到原战斗续接提示。')
            run.returned = False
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
        elif info and info['next'] == run.first and info['state'] in ('ready', 'done') and not info['pending']:
            _, image, page = dev.snap()
            screen = navigation.rv.detect_frame(image)
            if page != 'confirm' and ((screen['kind'] in ('victory', 'loot', 'repeat') and screen['proof'])
                                      or (run.first > 1 and screen['kind'] == 'friend')):
                back()
            elif (page != 'confirm' and bundle.get('_session') and screen['kind']=='unknown'
                  and (navigation.last_quest(image,run.quest) or navigation.scroll_list(dev,image,run.quest))):
                back(verified_list=True)
    except overflow.Full:
        run_recovery.cleanup(run)
        run.returned = True
        return RETRY
    run.refresh()
    return NEXT
