"""把已脱敏的本机日志整理成离线恢复记录，不读取设备或额外文件。"""
from html import escape
import json
import re


_ID = re.compile(r'[0-9a-fA-F]{12}')
_PHOTO = re.compile(r'(recovery|game)-[0-9]{8}-[0-9]{6}-[0-9a-f]{8}\.png')
_STATUS = {'resolved': '已恢复', 'paused': '已暂停', 'recheck': '交回本地复查，结果待确认',
           'stopped': '已停止', 'unknown': '缺少结束记录，结果未知'}
_ACTION = {'tap': '点击', 'swipe': '滑动', 'DOWN': '按下', 'MOVE': '拖动', 'UP': '抬起'}
_CONTEXT = ('task', 'stage', 'run', 'module', 'scene', 'source')


def _fields(data, keys):
    return {k: data[k] for k in keys if type(data.get(k)) in (int, str, bool)}


def _operation(item):
    op = _fields(item, ('seq', 'action', 'durationMs', 'source', 'sent'))
    xy = item.get('xy')
    if (isinstance(xy, list) and len(xy) in (2, 4)
            and all(type(v) is int and 0 <= v < (1280, 720)[i % 2] for i, v in enumerate(xy))):
        op['xy'] = xy
    return op


def _case(rid, rows, files):
    # 只复制展示所需的固定字段。不要把请求、模型回复或其它嵌套数据带入报告。
    events = []
    current = None
    awaiting = []
    for row in rows:
        entry = _fields(row, _CONTEXT + ('time', 'event', 'message', 'page', 'command'))
        events.append(entry)
        cp = row.get('checkpoint')
        if isinstance(cp, dict):
            entry['checkpoint'] = _fields(cp, ('credited', 'following', 'kind'))
        kind = entry.get('event')
        if kind == 'DS结束' and isinstance(row.get('outcome'), str) and row['outcome'] in _STATUS:
            entry['outcome'] = row['outcome']
            if type(row.get('elapsedMs')) is int and 0 <= row['elapsedMs'] <= 86400000:
                entry['elapsedMs'] = row['elapsedMs']
        if kind == '手帐操作':
            op = _operation(row)
            entry.update(op)
            if current is not None and 'xy' in op and type(op.get('seq')) is int:
                current['marks'].append(op)
                entry['beforeImage'] = current['file']
                awaiting.append(entry)
        elif kind == '恢复验证':
            entry.update(_operation(row), **_fields(row, ('result',)))
        if kind == '异常恢复':
            # 即使该次截图失效，也不能把操作错标到更早的画面。
            current = None
            pending, awaiting = awaiting, []
        frames = row.get('frames')
        if not isinstance(frames, list):
            continue
        entry['frames'] = []
        for frame in frames:
            if not isinstance(frame, dict):
                continue
            name = frame.get('file')
            if not isinstance(name, str) or not _PHOTO.fullmatch(name) or name not in files:
                continue
            picture = _fields(frame, ('file', 'page', 'ageMs'))
            picture['marks'] = []
            if name.startswith('recovery-'):
                if kind == '异常恢复' and current is None:
                    for operation in pending:
                        operation['afterImage'] = name
                current = picture
            elif isinstance(frame.get('marks'), list):
                picture['marks'] = [_operation(m) for m in frame['marks'] if isinstance(m, dict)]
            entry['frames'].append(picture)

    start = next((e for e in events if e.get('event') == 'DS介入'), {})
    end = next((e for e in reversed(events) if e.get('event') == 'DS结束'), {})
    status = end.get('outcome', 'unknown')
    case = _fields(events[0], _CONTEXT)
    case.update(_fields(start, _CONTEXT))
    if 'elapsedMs' in end:case['elapsedMs']=end['elapsedMs']
    build=next((r.get('build') for r in rows if isinstance(r.get('build'),str)
                and _ID.fullmatch(r['build'])),None)
    if build:case['build']=build
    case.update(recoveryId=rid, time=start.get('time', events[0].get('time', '—')),
                reason=start.get('message') or '缺少介入原因记录', events=events,
                outcome=status, result=end.get('message', ''))
    return case


def _esc(value):
    return escape(str(value))


def _log(entry):
    parts = [str(entry.get('message', ''))]
    if entry.get('event') == '手帐操作':
        xy = entry.get('xy', [])
        coords = ' → '.join(f'({x}, {y})' for x, y in zip(xy[::2], xy[1::2]))
        sent = '已发送' if entry.get('sent') is True else '发送结果未知'
        action = _ACTION.get(entry.get('action'), '输入')
        parts.extend([f"#{entry.get('seq', '—')} {action} {coords or '位置未知'}", sent])
    cp = entry.get('checkpoint')
    if cp:
        parts.append(f"已保存第 {cp.get('credited', '—')} 局，下一计划局号 {cp.get('following', '—')}")
    parts.extend(str(entry[k]) for k in ('source', 'page', 'command') if entry.get(k))
    text = _esc(' · '.join(filter(None, parts)))
    for key, title in (('beforeImage', '操作前'), ('afterImage', '操作后')):
        if key in entry:
            text += f'　<a href="{entry[key]}">{title}</a>'
    return text


def _pictures(events, overlay):
    previous = []
    history = []
    for event in events:
        if event.get('event') == '异常恢复' and not any(
                frame['file'].startswith('recovery-') for frame in event.get('frames', [])):
            previous = []
        for frame in event.get('frames', []):
            name = frame['file']
            svg, notes = overlay(frame['marks'])
            label = [_esc(event.get('time', '—'))]
            recent = name.startswith('game-')
            if recent:
                label.append(_esc(frame.get('page', '最近画面')))
                if 'ageMs' in frame:
                    label.append(f"记录前 {_esc(frame['ageMs'])} ms")
            else:
                if previous:
                    label.append('操作后 ' + '、'.join(previous))
                previous = ['#' + str(m['seq']) for m in frame['marks']]
                if previous:
                    label.append('操作前')
                label.append(_esc(event.get('message', '恢复画面')))
            figure = (f'<figure><a href="{name}"><img loading="lazy" alt="查看原图" src="{name}">{svg}</a>'
                      f'<figcaption>{" · ".join(label)}{notes}</figcaption></figure>')
            if recent:
                history.append(figure)
            else:
                yield figure
    if history:
        yield '<details><summary>关联的近期游戏画面</summary>' + ''.join(history) + '</details>'


_HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DeepSeek 恢复索引</title><style>
body{font:16px/1.65 system-ui;color:#17334b;background:#f0f5f8;max-width:1100px;margin:auto;padding:1em}
section{background:white;border-radius:12px;padding:1em;margin:1.2em 0;overflow-wrap:anywhere}
h2{font-size:1.2em;margin:0}b,summary{color:#12695d}summary{cursor:pointer;font-weight:bold}
strong{display:block;padding:.7em;background:#fff0d7;border-radius:.4em}
.resolved{background:#dff5e9}figure{display:inline-block;width:min(490px,96%);margin:10px;vertical-align:top}
figure a{display:block;position:relative}img{display:block;width:100%}
svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
table{border-collapse:collapse;width:100%}td,th{padding:.4em;border-bottom:1px solid #dce5ed;text-align:left}
figcaption,table{font-size:14px}td:first-child{width:13em}td:nth-child(2){width:6em}
@media(max-width:640px){td:first-child{width:7em}td:nth-child(2){width:4em}}
</style><body><h1>DeepSeek 恢复索引</h1>"""


def _section(case, overlay, attach):
    events = case['events']
    yield f"<section><b>{_esc(case['time'])} · 介入编号 {case['recoveryId']}</b>"
    yield f"<h2>触发问题 · {_esc(case['reason'])}</h2>"
    yield '<p>' + '　'.join(k + ' ' + _esc(case.get(key, '—')) for k, key in
                          zip(('任务', '阶段', '局号', '模块', '场景', '位置'), _CONTEXT)) + '</p>'
    status = case['outcome']
    yield f'<strong class="{status}">{_STATUS[status]}　{_esc(case["result"])}</strong>'
    pictures = ''.join(_pictures(events, overlay))
    yield pictures or ('<p>没有可用的关联截图。</p>' if attach else '<p>此次导出未附图。</p>')
    yield '<details open><summary>操作与复查日志</summary><table><tr><th>时间</th><th>事件</th><th>记录</th></tr>'
    for entry in events:
        yield (f"<tr><td>{_esc(entry.get('time', '—'))}</td><td>{_esc(entry.get('event', '—'))}</td>"
               f"<td>{_log(entry)}</td></tr>")
    yield '</table></details></section>'


def statistics(cases):
    # 一次断点可能多次请求模型，按断点计数。用户停止和待复查不计作失败或成功。
    from collections import defaultdict
    by=defaultdict(list)
    for case in cases:
        by[(case.get('build','—'),str(case.get('scene') or '未分类'))].append(case)
    stats=[]
    for (build,scene),group in by.items():
        counts={k:sum(item['outcome']==k for item in group) for k in _STATUS}
        times=[e['elapsedMs'] for e in group if 'elapsedMs' in e]
        decided=counts['resolved']+counts['paused']
        stats.append(dict(build=build,scene=scene,total=len(group),**counts,
                          resolvedPercent=round(100*counts['resolved']/decided,1) if decided else None,
                          timed=len(times),meanMs=round(sum(times)/len(times)) if times else None))
    return stats


def _overview(stats):
    yield '<section><h2>按版本和场景查看恢复情况</h2><p>同一断点计一次。恢复率仅统计流程已推进或已暂停的记录。待复查、缺少结果和手动停止单独列出。平均用时含本地复查，仅统计有用时记录的断点。</p>'
    yield '<table><tr><th>构建</th><th>场景</th><th>介入</th><th>推进</th><th>暂停</th><th>待查</th><th>手动停止</th><th>恢复率</th><th>平均用时</th></tr>'
    for row in stats:
        ratio='—' if row['resolvedPercent'] is None else str(row['resolvedPercent'])+'%'
        duration='—' if row['meanMs'] is None else f"{row['meanMs']/1000:.1f} 秒"
        cells=(row['build'],row['scene'],row['total'],row['resolved'],row['paused'],
               row['recheck']+row['unknown'],row['stopped'],ratio,duration)
        yield '<tr>'+''.join('<td>'+_esc(v)+'</td>' for v in cells)+'</tr>'
    yield '</table></section>'


def write(z, events, added, attach, overlay):
    """仅当存在恢复记录时写入两个索引，返回主索引是否应显示入口。"""
    groups = {}
    for row in events:
        rid = row.get('recoveryId') if isinstance(row, dict) else None
        if isinstance(rid, str) and _ID.fullmatch(rid):
            groups.setdefault(rid, []).append(row)
    if not groups:
        return False
    files = added if attach else set()
    cases = []
    for rid, rows in groups.items():
        rows.sort(key=lambda row: str(row.get('time', '')))
        cases.append(_case(rid, rows, files))
    cases.sort(key=lambda case: str(case['time']), reverse=True)
    parts = [_HEAD, f'<p>共 {len(cases)} 次介入，最新在前。每次介入的日志按时间顺序排列。</p>']
    stats=statistics(cases)
    parts.extend(_overview(stats))
    z.writestr('ds-summary.json',json.dumps(stats,ensure_ascii=False,indent=2))
    if attach:
        parts.append('<p>请先解压整个 ZIP。点击图片查看原图。圆圈标记手帐操作，实心点表示滑动终点。'
                     '红色表示已发送，黄色表示发送结果未知。模型建议与实际操作请按日志核对。</p>')
    for case in cases:
        parts.extend(_section(case, overlay, attach))
    z.writestr('DeepSeek恢复索引.html', ''.join(parts) + '</body></html>')
    z.writestr('ds-recoveries.json', json.dumps(cases, ensure_ascii=False, indent=2))
    return True
