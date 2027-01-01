"""实机测试器的单向导入。只取编队，不能从文件取得任何操作授权。"""
import csv
from functools import lru_cache
import io
import json
from pathlib import Path
import re
import unicodedata

import planbundle
import planlib


def _check(ok, reason):
    if not ok:
        raise ValueError(reason)


def _key(text):
    return re.sub(r'[\s·・]', '', unicodedata.normalize('NFKC', text)).lower()


class _Lookup:
    def __init__(self, entries):
        self.ids = {}
        self.names = {}
        for entry in entries:
            self.ids[entry['id']] = entry
            key = _key(entry['name'])
            self.names[key] = None if key in self.names else entry

    def find(self, value, where):
        if isinstance(value, str):
            value = value.strip()
            _check(0 < len(value) <= 120, f'{where}不能为空或超过 120 字。')
            if re.fullmatch('[0-9]+', value):
                value = int(value)
            else:
                key = _key(value)
                if key in self.names and self.names[key] is None:
                    raise ValueError(f'{where}遇到同名项，请使用手帐 ID。')
                if self.names.get(key):
                    return self.names[key]
        if type(value) is int and value > 0 and value in self.ids:
            return self.ids[value]
        raise ValueError(f'{where}无法识别，请使用名称表中的完整名称或手帐 ID。')


@lru_cache(maxsize=1)
def _tables():
    root = Path(__file__).resolve().parent / 'web'

    def read(name):
        value = (root / name).read_text('utf-8-sig').split('=', 1)[1].lstrip()
        return json.JSONDecoder().raw_decode(value)[0]

    catalog = read('catalog.js')
    # 和自定义队伍编辑器共用名单，保留已实装但资料包 CN 标签尚未更新的礼装。
    cards = (c for c in catalog['ces'] if c['id'] > 0 and len(c['variants']) > 1 and c['variants'][1])
    return _Lookup(catalog['servants']), _Lookup(cards), read('quest-classes.js')['icons']


def card_stars(card):
    return card.get('rarity') or {5: 3, 9: 4, 12: 5}.get(card.get('cost'), 0)


@lru_cache(maxsize=1)
def shared_families():
    """与 web/engine.js 的 ceStock 一致，按图鉴 identity 归组，不从标题推断。"""
    groups = {}
    for sid, card in _tables()[1].ids.items():
        family = card.get('identity')
        groups.setdefault(sid if family is None else family, []).append(sid)
    return {sid: tuple(ids) for ids in groups.values() if len(ids) > 1 for sid in ids}


def card_limit(sid, owned=None, *, mlb=True):
    """五星只能满破一张或未满破至多五张，完整持有清单中没有的按零张。"""
    owned = owned or {}
    count = owned.get('ce' if mlb else 'ce_unmerged', {}).get(sid)
    if sid in shared_families():
        return 1 if count is None else min(count, 1)
    if card_stars(_tables()[1].ids[sid]) == 5:
        if owned.get('ce', {}).get(sid, 0):
            return int(mlb)
        if mlb and owned.get('ce_unmerged', {}).get(sid, 0):
            return 0
        cap = 1 if mlb else 5
        if count is None:
            return 0 if owned.get('ce_complete') else cap
        return min(count, cap)
    return count


def check_equipment(slots, where, *, draft=False, owned=None):
    """只在一个区间的自有栏内检查实名礼装。草稿存 ID，执行段存礼装名。"""
    taken = {}
    for pos, slot in enumerate(slots, 1):
        if slot == '助战' or slot.get('name') == '助战':
            continue
        for field, title in [('ce', '通常礼装'), ('rewardCe' if draft else 'grand', '报酬提升礼装')]:
            value = slot.get(field)
            if not value:
                continue
            cards = _tables()[1]
            mlb = draft or value.endswith(' · 满破')
            card = cards.ids[value] if draft else cards.names.get(_key(value.removesuffix(' · 满破')))
            if not card or re.fullmatch('其它[一二三四五]星', card['name']):
                continue
            limit = card_limit(card['id'], owned, mlb=mlb)
            if limit is None:
                continue
            family = shared_families().get(card['id'])
            key = (family[0], None) if family else (card['id'], mlb)
            used = taken.setdefault(key, [])
            place = f'第 {pos} 位{title}'
            opposite = taken.get((card['id'], not mlb))
            if opposite and card_stars(card) == 5:
                raise ValueError(f"{where}{place}与{opposite[0]}的五星礼装「{card['name']}」不能混用满破和未满破。")
            if not limit:
                status = '满破' if mlb else '未满破'
                raise ValueError(f"{where}{place}「{card['name']}」当前没有可用{status}库存。")
            if len(used) >= limit:
                status = '同系列合计' if family else ('满破' if mlb else '未满破')
                raise ValueError(f"{where}{place}重复使用礼装「{card['name']}」，{status}可用 {limit} 张，已由{'、'.join(used)}占用。")
            used.append(place)


def segment_tea(part, where):
    """与手帐自定义编队共用的可选计划标记。它不代表任何游戏操作授权。"""
    _check(type(part) is dict and part.keys() in ({'start','end','slots'}, {'start','end','slots','tea'}),
           where + '字段错误。')
    flag = part.get('tea', False)
    _check(type(flag) is bool, where + '茶壶设置须为 true 或 false。')
    return flag


def _custom(doc, *, owned=None):
    _check(doc.keys() == {'format', 'name', 'segments'}, '自定义队伍字段错误。')
    name = doc['name']
    _check(isinstance(name, str) and 1 <= len(name.strip()) <= 60 and not re.search(r'[\x00-\x1f]', name),
           '请填写 1 至 60 字的队伍名称。')
    parts = doc['segments']
    _check(isinstance(parts, list) and 1 <= len(parts) <= 500, '自定义队伍须有 1 至 500 段。')
    people, cards, classes = _tables()
    steps = []
    next_run = 1
    for index, part in enumerate(parts, 1):
        where = f'第 {index} 段'
        tea = segment_tea(part, where)
        start, end, slots = part['start'], part['end'], part['slots']
        _check(type(start) is int and type(end) is int and 1 <= start <= end <= 999999, where + '起止局无效。')
        _check(start == next_run, f'{where}应从第 {next_run} 局开始，不能留空或重叠。')
        next_run = end + 1
        _check(type(slots) is list and len(slots) == 6, where + '需要六个位置。')
        entries = []
        for pos, slot in enumerate(slots, 1):
            label = f'{where}第 {pos} 位'
            row = dict.fromkeys(planbundle.SLOT_KEYS, '')
            entries.append(row)
            if slot == '助战':
                row['name'] = '助战'
                continue
            _check(type(slot) is dict and 'servant' in slot and slot.keys() <= {'servant', 'ce', 'rewardCe'},
                   label + '必须设置从者，并且只能附加 ce、rewardCe。')
            person = people.find(slot['servant'], label + '从者')
            row.update(id=str(person['id']), name=person['name'])
            row['class'] = classes.get(str(person['classId']), {}).get('label', '')
            for source, dest, title in [('ce', 'ce', '通常礼装'), ('rewardCe', 'grand', '报酬礼装')]:
                if slot.get(source) is None:
                    continue
                card = cards.find(slot[source], label + title)['name']
                row[dest] = card + ' · 满破'
        check_equipment(entries, where, owned=owned)
        steps.append(dict(start=start, end=end, slots=entries, tea=tea))
    return steps


def _parse(path, raw, feeds):
    text = raw.decode('utf-8-sig')
    if path.suffix.lower() == '.csv':
        return planlib._read_rows(csv.DictReader(io.StringIO(text, newline=''), strict=True))
    doc = json.loads(text, object_pairs_hook=planbundle._unique)
    _check(type(doc) is dict, '请导入手帐导出的换队 JSON 或自定义队伍。')
    if doc.get('format') == 'bond-desk-teams/1':
        _check(len(raw) <= 2 * 1024 * 1024, '自定义队伍文件不能超过 2 MiB。')
        return _custom(doc)
    bundle=planbundle._validate(doc)
    feeds.extend(bundle['feeds'])
    return bundle['steps']


def load(path, *, with_feeds=False, owned=None):
    """单次限量读取，沿用规划器原有 JSON / CSV 校验，返回可选的编队段。"""
    path = Path(path)
    _check(path.suffix.lower() in ('.csv', '.json'), '请选择 CSV 或 JSON 文件。')
    try:
        with path.open('rb') as stream:
            raw = stream.read(planbundle.LIMIT + 1)
        _check(len(raw) <= planbundle.LIMIT, '文件不能超过 32 MiB。')
        feeds = []
        steps = _parse(path, raw, feeds)
    except (UnicodeError, json.JSONDecodeError, csv.Error, RecursionError) as exc:
        raise ValueError('无法解析文件，请使用手帐导出的 UTF-8 JSON 或 CSV。') from exc
    except OSError as exc:
        raise ValueError('文件或本地图库读取失败，请核对文件和程序目录。') from exc
    support = None
    for step in steps:
        label = f"第 {step['start']} 局"
        slots = step['slots']
        positions = [i for i, s in enumerate(slots, 1) if s['name'] == '助战']
        _check(len(positions) == 1, label + '需要一个助战位。')
        _check(support in (None, positions[0]), f'{label}的助战位置须与第一段一致。')
        support = positions[0]
        ids = [s['id'] for s in slots if s['id']]
        _check(len(set(ids)) == 5, label + '需要五位不同的自有从者。')
        check_equipment(slots, label, owned=owned)
    return (steps,feeds) if with_feeds else steps
