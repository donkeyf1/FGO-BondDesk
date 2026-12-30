"""梦火节点与原队补刷。补刷有独立序号，不能推进正常计划的局号。"""
import bridge
import diagnostics
import lantern
import navigation
import overflow
import run_recovery
import sortie
import stagegoals
from device import require
import widget_events
from runstate import Action, Interrupt, Result, Run, NEXT, SKIP, feed_message


def extra_count_for(rows, column):
    cell = rows[column] if rows and len(rows) == 5 else None
    if cell and len(cell) == 2:
        gain, left = cell
        if type(gain) is int and type(left) is int and 0 < gain and 0 < left < 10000000:
            return min(10, (left + gain - 1) // gain)
    return 2


def require_extra_progress(history, sid, column):
    def need(row):
        values = row.get('rows')
        if not values or len(values) != 5:
            return None
        cell = values[column]
        if cell and len(cell) == 2 and cell[0] > 0 and 0 < cell[1] < 10000000:
            return cell[1]
        return None

    steps = [v for v in history if v.get('id') == sid]
    recent = [need(x) for x in steps[-3:]]
    observed = [x for x in recent if x is not None]
    require(len(recent) < 2 or any(x is not None for x in recent[-2:]),
            '补刷连续两局未读到目标进度，请检查满绊状态和开放名单筛选。')
    require(len(observed) < 2 or observed[-1] < observed[-2],
            '补刷后 NEXT 未下降或已升级，请核对开放名单与目标等级。')


def _extra_batch(run, at, feed, column, history):
    sid = int(feed['id'])
    team = sortie.prepare(run, extra=True)
    order = stagegoals.columns(run.step, team)
    detector = stagegoals.CapDetector(run.step, order, {sid: feed['level'] - 1})
    flags = {}
    count = 1
    if bridge.cap_available():
        flags['cap_column'] = order[column] + 1
        rows = history[-1].get('rows') if history else run.bundle.get('_score_history', {}).get(at)
        count = extra_count_for(rows, column)
        if run.meter:
            count = run.meter.batch(count)
        if history and history[-1]['id'] == sid and not (rows and rows[column]):
            count = 1
        run.log(f"补刷本批最多 {count} 局，由 BBC 满绊停止，按实际结算。")
    else:
        run.log('当前 BBC 助战版不支持临时满绊设置，本次沿用单局补刷。')
    before = len(history)

    def record(won, evidence, rows=None):
        require(1 <= won <= count and len(history) == before + won - 1, '补刷结算序号不符。')
        ordinal = before + won
        run.bundle['_record_extra'](at, ordinal, rows, sid)
        history.append(dict(id=sid, rows=rows))
        run.extra_count += 1
        if run.meter:
            run.meter.settled(run.dev.refill_apple)
        run.log(f'第 {at} 局后补刷第 {ordinal} 局已结算，{evidence}。')

    batch = sortie.Batch(team, count, order, record, detector, flags, extra=True)
    if callable(run.bundle.get('_update_scores')):
        def update_scores(won, rows):
            ordinal = before + won
            if len(history) == ordinal and run.bundle['_update_scores'](at, rows, ordinal, sid):
                history[-1]['rows'] = rows
        batch.update_scores = update_scores
    return batch


def extra_battle(run: Run, at: int, feed: dict) -> bool:
    widget_events.phase('running')
    diagnostics.phase('梦火前补刷')
    bundle, step, dev = run.bundle, run.step, run.dev
    sid = int(feed['id'])
    ids = [int(s['id']) for s in step['slots'] if s.get('id')]
    require(bundle.get('_catch_up') and at > 0 and step['end'] == at and run.number == at + 1
            and sid in ids and len(ids) == 5 and run.lanterns
            and callable(bundle.get('_record_extra')), '当前时点不适合自动补刷，请核对原编队与梦火。')
    history = bundle.setdefault('_extras', {}).setdefault(str(at), [])
    column = ids.index(sid)
    require_extra_progress(history, sid, column)
    require(not run.cancelled() and not bridge.state()['device_running'], '已请求暂停或 BBC 还在运行。')
    run.log(f"{feed['name']} 尚未开放，沿用第 {at} 局原队补刷，目标 Lv.{feed['level']-1}。")
    run.refresh()
    run.services.refresh_apple(dev)
    try:
        navigation.back_to_team(dev, run.quest, step, run.cfg, verified_list=True)
    except overflow.Full:
        run_recovery.cleanup(run)
        navigation.back_to_team(dev, run.quest, step, run.cfg, verified_list=True)

    report = sortie.launch(run, _extra_batch(run, at, feed, column, history))
    if run.bundle.get('_pause_control'):
        run.bundle['_pause_control'].boundary()
    run.refresh()
    require(not run.cancelled(), '已暂停。')
    run.checkpoint('feeds', '正在复核补刷后的羁绊等级。', True)
    full = report.interruption is Interrupt.FULL
    if full:
        run_recovery.cleanup(run)
    else:
        try:
            navigation.back_to_team(dev, run.quest, step, run.cfg, stop_at_list=True)
        except overflow.Full:
            run_recovery.cleanup(run)
    run.checkpoint('feeds', '正在核对补刷后的梦火开放名单。', True)
    return not full and report.tracker.capped


@widget_events.scoped(None)
def feed_at(run: Run, at: int, initial: bool, verified=False) -> Result:
    """只有名单明确回报羁绊不足才允许补刷。提交后的异常保留 feeds 状态。"""
    events = [f for f in run.bundle['feeds'] if f['afterRun'] == at]
    if not events:
        return SKIP
    if run.bundle.get('_pause_control'):
        run.bundle['_pause_control'].boundary()
    if not run.lanterns:
        return manual(run, feed_message(run.bundle, at))
    widget_events.phase('lantern')
    run.feeding = True
    diagnostics.phase('梦火开放')
    run.checkpoint('feeds', '正在核对梦火，若中断请先确认实际开放等级。', True)
    try:
        lantern.to_list(run.dev, run.bundle, run.step, run.cfg, initial)
    except overflow.Full:
        run_recovery.cleanup(run)
        run.checkpoint('feeds', '满仓处理后正在核对梦火。', True)
    capped = set()
    while True:
        require(not run.cancelled(), '已暂停。')
        widget_events.phase('lantern')
        diagnostics.phase('梦火开放')
        try:
            lantern.handle(run.dev, run.bundle, events, run.lanterns)
            break
        except lantern.NeedBond as missing:
            f = missing.feed
            if verified or f['id'] in capped or not run.bundle.get('_catch_up'):
                raise
            if extra_battle(run, at, f):
                capped.add(f['id'])
    run.feeding = False
    run.checkpoint('done' if run.number > run.last else 'ready')
    run.returned = True
    return NEXT


def manual(run: Run, message: str) -> Result:
    run.checkpoint('feeds', message, True)
    return Result(Action.PAUSE, message)


def due_on_start(run: Run) -> str:
    due = feed_message(run.bundle, run.first - 1)
    profile = run.bundle.get('_profile') or (run.lanterns or {}).get('profile')
    if due and profile:
        import local_data as records
        events = [f for f in run.bundle['feeds'] if f['afterRun'] == run.first - 1]
        receipts = [records.feed_record(profile, f['id'], f.get('level')) for f in events]
        if run.lanterns:
            require(all(not row or row.get('state') == 'done' for row in receipts),
                    '上一次梦火结果待核实，禁止重复使用。')
        if events and all(row and row.get('state') == 'done' for row in receipts):
            run.log('该时点的梦火已有全部成功回执，跳过强化。')
            return ''
    if run.ack and not run.lanterns and run.info.get('state') == 'feeds' and run.info.get('next') == run.first:
        return ''
    return due
