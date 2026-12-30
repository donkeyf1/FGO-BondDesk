"""普通分段的目标、结算和段末决策。出击调用与补刷共享的 sortie。"""
from dataclasses import dataclass
from typing import Any

import bridge
import diagnostics
import feed_task
import lantern
import navigation
import overflow
import relaunch
import run_recovery
import sortie
import stagegoals
import watch
from device import require
from runstate import Run, Result, Action, Interrupt, NEXT, RETRY, SKIP, feed_message


@dataclass
class Goals:
    targets: dict
    remaining: dict
    detector: Any
    flags: dict
    names: str


def plan_goals(run: Run, order) -> Goals:
    bundle, step = run.bundle, run.step
    goals = bundle.get('_goals', {}).get(step['end']) if bundle.get('_end_on_cap') else None
    if not goals or not (run.number < step['end'] or (bundle.get('_catch_up') and feed_message(bundle, run.end))):
        return Goals({}, {}, None, {}, '')
    done = run.stage_hits.setdefault(step['end'], set())
    remaining = {sid: lv for sid, lv in goals.items() if sid not in done}
    detector = stagegoals.CapDetector(step, order, remaining)
    flags = {}
    if 'fullFriendshipStop' in run.cfg and bridge.cap_available():
        own = [int(slot['id']) for slot in step['slots'] if slot['id']]
        flags['cap_column'] = sorted(order[own.index(sid)] + 1 for sid in remaining)
        detector.track_partial = len(remaining) > 1
    else:
        run.log('沿用 BBC 当前满绊设置，更新助战版后可自动指定目标位置。')
    names = '、'.join(f"{s['name']} Lv.{goals[int(s['id'])]}" for s in step['slots']
                      if s['id'] and int(s['id']) in goals)
    run.log('本段满绊目标为 ' + names + '。')
    return Goals(goals, remaining, detector, flags, names)


def commit_run(run: Run, start, won, evidence, rows=None):
    require(run.number == start + won - 1 and run.number <= run.end, '结算顺序异常。')
    completed = run.number
    run.bundle.pop('_resume_fight',None)
    run.bundle.pop('_resume_login',None)
    if completed == run.end and run.bundle.get('_catch_up'):
        run.bundle.setdefault('_score_history', {})[completed] = rows
    run.number += 1
    if run.meter:
        run.meter.settled(run.dev.refill_apple)
    run.checkpoint('running', '已记录结算，尚未确认 BBC 停止。', True)
    run.log(f'第 {completed} 局已结算，{evidence}。')
    if rows:
        run.progress(run.number, rows)
        run.log(f'第 {completed} 局 · 读到 {sum(bool(x) for x in rows)} 位的羁绊加点与 NEXT。')
    else:
        run.progress(run.number)
        if run.bundle.get('_scores'):
            run.log(f'第 {completed} 局 · 已先结算，后续画面有读数时自动校准，其余按方案估算。')


def verify_caps(run: Run, goals: Goals, start, tracker) -> Result:
    if not goals.detector or not getattr(tracker, 'needs_cap_check', False):
        return SKIP
    diagnostics.phase('提前满绊')
    require(start + tracker.won == run.number and start < run.number <= run.end and not run.cancelled(),
            '结算与目标段不一致，未核对等级。')
    run.refresh()
    run.sent = False
    run.checkpoint('paused', '已记录本批结算，正在核对目标等级。')
    try:
        navigation.back_to_team(run.dev, run.quest, run.step, run.cfg, stop_at_list=True)
    except overflow.Full:
        run_recovery.cleanup(run)
    verified = lantern.check_caps(run.dev, run.quest, run.step, goals.remaining,
                                  allow_partial=bool(goals.flags and len(goals.remaining) > 1))
    run.returned = True
    if isinstance(verified, set) and verified != set(goals.remaining):
        tracker.partial_caps = verified
    else:
        tracker.capped = True
    return NEXT


def _resume_same_stage(run: Run, message: str) -> Result:
    run.sent = False
    run.checkpoint('ready')
    run.log(message)
    return RETRY


def finish_batch(run: Run, start, count, goals: Goals, tracker) -> Result:
    if getattr(tracker,'takeover_settled',False) is True:
        require(start<run.number==start+tracker.won and run.number<=run.end and
                not run.cancelled() and not bridge.state()['device_running'],
                '超时后的局数未能核实，未重新出击。')
        return _resume_same_stage(run,f'停止时已看见本局结算，从第 {run.number} 局继续。')
    if getattr(tracker, 'reward_stop', False) is True:
        require(run.bundle.get('_strict_slots') and not goals.detector and start < run.number == start + tracker.won
                and run.number <= run.end and not run.cancelled() and not bridge.state()['device_running'],
                '升绊奖励与本段结算进度不符，未重新出击。')
        return _resume_same_stage(run, f'自定义编队按指定局数执行，处理升绊奖励后从第 {run.number} 局续刷。')

    verify_caps(run, goals, start, tracker)
    partial = getattr(tracker, 'partial_caps', None)
    if goals.flags and partial and run.number <= run.end:
        require(set(partial) < set(goals.remaining) and start < run.number == start + tracker.won
                and not bridge.state()['device_running'] and not run.cancelled(),
                '部分目标满绊，但结算或停止状态不符。')
        hits = run.stage_hits[run.step['end']]
        hits.update(partial)
        return _resume_same_stage(run, f'本段已核实 {len(hits)}/{len(goals.targets)} 位满绊，忽略已达标站位，从第 {run.number} 局继续。')

    reached = bool(goals.detector and tracker.capped and start < run.number <= run.step['end'])
    if (run.meter and run.meter.limit and not reached and run.number == start + count <= run.end
            and tracker.won == count):
        require(not bridge.state()['device_running'] and not run.cancelled(), '本批已结束，等待恢复。')
        return _resume_same_stage(run, f'本批已结算，继续本段第 {run.number} 局。')
    require(run.number == start + tracker.won and (run.number == run.end + 1 or reached),
            'BBC 结束时核实局数与本段不符。')
    require(not bridge.state()['device_running'], 'BBC 尚未停止。')
    run.sent = False
    require(not run.cancelled(), '已请求暂停。')
    return finish_stage(run, goals, run.number - start, reached, tracker)


def finish_stage(run: Run, goals: Goals, actual, reached, tracker) -> Result:
    if reached:
        after = run.number - 1
        run.end = run.step['end']
        run.bundle['_cut'](after, run.end, goals.targets)
        run.skipped += run.end - after
        run.number = run.end + 1
        run.log(f'{goals.names} 已核实满绊。计划第 {after} 局后提前收段，省下 {run.end-after} 局。')
        run.checkpoint('ready')
        if run.end > run.last:
            return Result(Action.FINISH, f'目标已满绊，本次实刷 {run.number-run.first-run.skipped} 局。已到所选范围，不执行后续操作。')

    due = feed_message(run.bundle, run.end)
    if due:
        if not run.lanterns:
            if reached:
                due = due.replace(f'第 {run.end} 局后', '本段已提前达标，')
            return feed_task.manual(run, due)
        run.refresh()
        run.services.refresh_apple(run.dev)
        on_list = run_recovery.if_full(run).action is Action.NEXT or run.returned
        result = feed_task.feed_at(run, run.end, on_list, reached or bool(goals.detector and tracker.capped))
        if result.terminal:
            return result
    run.checkpoint('done' if run.end == run.last else 'ready')
    run.log(f'BBC 已停止，确认本批实刷 {actual} 局。')
    return NEXT


def recovered_result(run,start,batch,goals,first_frame):
    """只允许当前批次的原战补记，复用正常进度、补给和段末逻辑。"""
    number=run.number
    def eligible():
        return (run.bundle.get('_resume_fight')==number and run.number==number
                and start<=number<=run.end and not run.sent and not run.feeding
                and not run.cancelled() and not run.dev.bbc_active and not bridge.state()['device_running'])
    require(eligible(),'原战斗状态已变化，未补记结算。')
    run.dev.guard()
    current=run.dev.snap()[1]
    pair=[watch.rv.detect_frame(a) for a in (first_frame,current)]
    require(all(x.get('proof') and x['kind'] in ('victory','repeat','loot') for x in pair)
            and eligible(),'尚未连续看到原战斗结算，请核对本局，未重新出击。')
    rows=None
    if run.bundle.get('_scores') and pair[-1].get('bond_summary'):
        from run_entry import _claim_scores
        rows=_claim_scores(run,first_frame,current,order=batch.order)
    require(eligible(),'已暂停或 BBC 已接管，未补记结算。')
    won=number-start+1
    batch.commit(won,'重登后连续识别到原战斗结算',rows)
    run.in_battle=run.live_battle=run.returned=run.initial_assist=False
    run.last_team=None
    if run.number<=run.end:
        return _resume_same_stage(run,f'原战斗已结算，从第 {run.number} 局续刷。')
    tracker=watch.Evidence(won)
    tracker.won=won
    return finish_batch(run,start,won,goals,tracker)


def execute(run: Run) -> Result:
    start = run.number
    team = sortie.prepare(run)
    order = stagegoals.columns(run.step, team)
    goals = plan_goals(run, order)
    prior = {i - start + 1: rows for i, rows in run.bundle.get('_score_history', {}).items()
             if max(run.step['start'], start - 5) <= i < start and rows}

    def commit(won, evidence, rows=None):
        commit_run(run, start, won, evidence, rows)

    batch = sortie.Batch(team, run.end - start + 1, order, commit, goals.detector, goals.flags, prior)
    if callable(run.bundle.get('_update_scores')):
        def update_scores(won, rows):
            n = start + won - 1
            if n == run.number - 1 and run.bundle['_update_scores'](n, rows):
                if run.bundle.get('_catch_up'):
                    run.bundle.setdefault('_score_history', {})[n] = rows
        batch.update_scores = update_scores
    report = sortie.launch(run, batch)
    if run.bundle.get('_pause_control'):
        run.bundle['_pause_control'].boundary()
    tracker = report.tracker
    if report.interruption:
        try:
            if report.interruption is Interrupt.STALL:
                return run_recovery.stalled(run,report.stalled,team)
            result = run_recovery.recover(run, report.interruption, team)
        except relaunch.RecoveredResult as result_page:
            return recovered_result(run,start,batch,goals,result_page.frame)
        if result.action is not Action.NEXT:
            return result
        # 段末恰好满仓。核对过已提交的结算数，清理后仍需处理这个边界的梦火。
        tracker = watch.Evidence(report.count)
        tracker.won = report.count
    return finish_batch(run, start, report.count, goals, tracker)
