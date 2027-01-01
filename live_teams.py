"""实机测试器的本地编队模型。使用手帐自定义队伍格式，不涉及游戏操作。"""
from copy import deepcopy
import re

import live_plan
from planbundle import SLOT_KEYS


FORMAT = 'bond-desk-teams/1'
SUPPORT = '助战'
LIMIT = 999999
MAX = 500
MLB = ' · 满破'
_NO_INDEX = object()


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _position(support):
    _check(type(support) is int and 1 <= support <= 6, '请选择 1 至 6 号助战位。')
    return support - 1


def fresh(support=3):
    slots = [dict(servant=None, ce=None, rewardCe=None) for _ in range(6)]
    slots[_position(support)] = SUPPORT
    return dict(format=FORMAT, name='我的队伍', segments=[dict(start=1, end=10, slots=slots)])


def _parts(doc, index=_NO_INDEX):
    _check(type(doc) is dict and doc.get('format') == FORMAT, '需要手帐自定义队伍。')
    parts = doc.get('segments')
    _check(type(parts) is list and 1 <= len(parts) <= MAX, '请设置 1 至 500 个区间。')
    if index is not _NO_INDEX:
        _check(type(index) is int and 0 <= index < len(parts), '请选择有效的编队。')
    return parts


def _support(part, index):
    label = f'第 {index+1} 段'
    live_plan.segment_tea(part, label)
    slots = part['slots']
    _check(type(slots) is list and len(slots) == 6, label + '需要六个位置。')
    _check(slots.count(SUPPORT) == 1, label + '需要且只能有一个助战位。')
    return slots.index(SUPPORT)


def set_support(doc, support):
    """各段整格对调，携带通常和报酬提升礼装。"""
    target = _position(support)
    parts = _parts(doc)
    positions = [_support(part, i) for i, part in enumerate(parts)]
    for part, old in zip(parts, positions):
        slots = part['slots']
        slots[old], slots[target] = slots[target], SUPPORT


def _in_range(value):
    return type(value) is int and 1 <= value <= LIMIT


def range_issue(doc, index):
    parts = _parts(doc, index)
    part = parts[index]
    if not isinstance(part, dict):
        return '起止局无效'
    a, b = part.get('start'), part.get('end')
    if not _in_range(a) or not _in_range(b) or a > b:
        return '起止局无效'
    if not index:
        return '' if a == 1 else '应从第 1 局开始'
    prev = parts[index-1]
    if not isinstance(prev, dict) or not _in_range(prev.get('end')):
        return '请核对上一段结束局'
    start = prev['end'] + 1
    if start > LIMIT:
        return '已超出局数上限'
    if a == start:
        return ''
    return ('重叠' if a < start else '缺局') + f'，应从第 {start} 局开始'


def append_segment(doc, index):
    parts = _parts(doc, index)
    _check(len(parts) < MAX, '最多可设置 500 个区间。')
    source = parts[index]
    _support(source, index)
    _support(parts[-1], len(parts)-1)
    last = parts[-1]['end']
    _check(_in_range(last) and last < LIMIT, '请先核对末段结束局，最多安排 999999 局。')
    start, end = source['start'], source['end']
    _check(_in_range(start) and _in_range(end) and start <= end, '请先核对所选段的起止局。')
    parts.append(dict(start=last+1, end=min(LIMIT, last+end-start+1), slots=deepcopy(source['slots'])))
    return len(parts)-1


def remove_segment(doc, index):
    parts = _parts(doc, index)
    _check(len(parts) > 1, '至少保留一个区间。')
    kept = parts[:index]
    if index < len(parts)-1:
        if kept:
            _support(kept[-1], index-1)
            _check(_in_range(kept[-1]['end']), '请先核对上一段结束局。')
        next_run = kept[-1]['end'] + 1 if kept else 1
        for i, part in enumerate(parts[index+1:], index+1):
            _support(part, i)
            a, b = part['start'], part['end']
            _check(_in_range(a) and _in_range(b) and a <= b, f'第 {i+1} 段起止局无效，请修正后再删除。')
            end = next_run + b - a
            _check(end <= LIMIT, f'第 {i+1} 段顺延后超过 999999 局。')
            kept.append(dict(part, start=next_run, end=end))
            next_run = end + 1
    doc['segments'] = kept
    return min(index, len(kept)-1)


def valid_draft(doc):
    """检查本地草稿结构，旧草稿可打开修正。写回前额外检查礼装占用。"""
    try:
        parts = _parts(doc)
        if doc.keys() != {'format', 'name', 'segments'}:
            return False
        name = doc['name']
        if type(name) is not str or len(name) > 60 or re.search(r'[\x00-\x1f\ud800-\udfff]', name):
            return False
        people, cards, _ = live_plan._tables()
        support = _support(parts[0], 0)
        for i, part in enumerate(parts):
            if _support(part, i) != support:
                return False
            if any(type(part[k]) is not int or not 0 <= part[k] <= LIMIT for k in ('start', 'end')):
                return False
            for slot in part['slots']:
                if slot == SUPPORT:
                    continue
                if type(slot) is not dict or slot.keys() != {'servant', 'ce', 'rewardCe'}:
                    return False
                for key, value in slot.items():
                    known = people.ids if key == 'servant' else cards.ids
                    if value is not None and (type(value) is not int or value not in known):
                        return False
        return True
    except (ValueError, OSError):
        return False


def compile_team(doc, *, owned=None):
    """复用文件导入的名录与校验，生成与导入相同的局段。"""
    parts = _parts(doc)
    support = _support(parts[0], 0)
    for i, part in enumerate(parts):
        label = f'第 {i+1} 段'
        _check(_support(part, i) == support, f'{label}助战位置须与首段一致，请统一为 {support+1} 号位。')
        issue = range_issue(doc, i)
        _check(not issue, label + issue + '。')
        for j, slot in enumerate(part['slots'], 1):
            if slot != SUPPORT:
                _check(type(slot) is dict and slot.get('servant') is not None, f'{label}第 {j} 位请选择从者。')
    steps = live_plan._custom(doc, owned=owned)
    for i, step in enumerate(steps, 1):
        seen = {}
        for j, row in enumerate(step['slots'], 1):
            sid = row['id']
            if sid:
                if sid in seen:
                    raise ValueError(f'第 {i} 段第 {j} 位与第 {seen[sid]} 位重复上阵了「{row["name"]}」。')
                seen[sid] = j
    return steps


def from_steps(steps, name='我的队伍'):
    """把能完整往返的测试段转换为整数 ID。保留原始步骤对象，不就地降级。"""
    _check(type(steps) in (list, tuple) and 1 <= len(steps) <= MAX, '自定义队伍需要 1 至 500 段。')
    people, cards, _ = live_plan._tables()
    doc = dict(format=FORMAT, name=name, segments=[])

    def card(text, where):
        if not text:
            return None
        _check(text.endswith(MLB), where + '仅支持满破礼装。')
        return cards.find(text[:-len(MLB)], where)['id']

    for i, step in enumerate(steps, 1):
        label = f'第 {i} 段'
        _check(type(step) is dict and step.keys() == {'start', 'end', 'slots', 'tea'}, label + '含有无法转换的分段字段。')
        _check(type(step['tea']) is bool, label + '茶壶设置无效。')
        rows = step['slots']
        _check(type(rows) is list and len(rows) == 6, label + '需要六个位置。')
        slots = []
        for j, row in enumerate(rows, 1):
            where = f'{label}第 {j} 位'
            _check(type(row) is dict and row.keys() == set(SLOT_KEYS) and all(type(x) is str for x in row.values()),
                   where + '含有无法转换的站位字段。')
            _check(not row['form'] and not row['condition'], where + '包含形象条件，无法转为自定义队伍。')
            if row['name'] == SUPPORT:
                _check(not any(v for k, v in row.items() if k != 'name'), where + '包含自定义队伍无法保留的助战信息。')
                slots.append(SUPPORT)
                continue
            sid = people.find(row['id'], where + '从者')['id']
            slots.append(dict(servant=sid, ce=card(row['ce'], where + '通常礼装'),
                              rewardCe=card(row['grand'], where + '报酬礼装')))
        part = dict(start=step['start'], end=step['end'], slots=slots)
        if step['tea']:
            part['tea'] = True
        doc['segments'].append(part)
    rebuilt = compile_team(doc)
    for i, (source, target) in enumerate(zip(steps, rebuilt), 1):
        for j, (a, b) in enumerate(zip(source['slots'], target['slots']), 1):
            _check(a == b, f'第 {i} 段第 {j} 位与本机图鉴不一致，无法无损转换。')
    return doc
