"""只读校验羁绊换队 JSON。无浏览器访问、游戏访问或网络访问。"""
import csv
import io
import json
from pathlib import Path

from planlib import _read_rows

SCHEMA = "fgo-bond-rotation/1"
LIMIT = 32 * 1024 * 1024
SLOT_KEYS = ("id", "name", "ce", "grand", "form", "class", "condition")


def _require(ok, message):
    if not ok:
        raise ValueError("换队 JSON 格式错误，" + message)


def _obj(value, keys, label, optional=()):
    _require(type(value) is dict and set(keys) <= value.keys() <= set(keys) | set(optional),
             f"{label}字段缺失或含有未知字段")


def _integer(value, low, high, label):
    _require(type(value) is int and low <= value <= high, f"{label}应为 {low} 至 {high} 的整数")


def _text(value, label, empty=False):
    _require(type(value) is str and (value or empty) and value.strip() == value
             and len(value) <= 32768 and all(ch.isprintable() or ch == "　" for ch in value),
             f"{label}内容无效")


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs), "同一对象中有重复字段")
    return obj


def _validate(data):
    _obj(data, ("format", "quest", "steps", "feeds", "feedCount", "runs", "csv"), "文件")
    _require(data["format"] == SCHEMA, "版本不支持，请使用配套导出器")
    quest = data["quest"]
    _obj(quest, ("name",), "关卡", ("id", "phase", "ap", "bond"))
    _text(quest["name"], "关卡名称")
    for key in ("id", "phase", "ap", "bond"):
        if key in quest:
            _integer(quest[key], 0, 10**12, f"关卡 {key}")

    runs, steps, feeds = data["runs"], data["steps"], data["feeds"]
    _integer(runs, 1, 10**12, "总局数")
    _require(type(steps) is list and 0 < len(steps) <= 20000, "分段数量无效")
    _require(type(data["csv"]) is str and data["csv"], "缺少内嵌 CSV")
    reader = csv.DictReader(io.StringIO(data["csv"].removeprefix("\ufeff"), newline=""), strict=True)
    parsed = _read_rows(reader)
    _require(len(steps) == len(parsed) and parsed[-1]["end"] == runs, "总局数或段数与内嵌 CSV 不一致")
    names = {}
    boundaries = {0}
    for i, (step, expected) in enumerate(zip(steps, parsed), 1):
        label = f"第 {i} 段"
        _obj(step, ("start", "end", "slots", "tea"), label)
        _integer(step["start"], 1, runs, label + "起始局")
        _integer(step["end"], step["start"], runs, label + "结束局")
        _require(type(step["tea"]) is bool, label + "茶壶设置无效")
        _require(type(step["slots"]) is list and len(step["slots"]) == 6, label + "需要六个槽位")
        for slot in step["slots"]:
            _obj(slot, SLOT_KEYS, label + "槽位")
            for k in SLOT_KEYS:
                _text(slot[k], label + "槽位 " + k, empty=True)
            if slot["id"]:
                _require(names.setdefault(slot["id"], slot["name"]) == slot["name"],
                         label + "同一从者 ID 对应多个名称")
        _require(step == expected, label + "内容与内嵌 CSV 不一致")
        boundaries.add(step["end"])

    _require(type(feeds) is list, "缺少梦火列表")
    _integer(data["feedCount"], 0, 20000, "梦火总数")
    _require(len(feeds) == data["feedCount"], "梦火总数与列表不一致")
    seen, previous, levels, counts = set(), 0, {}, {}
    for i, feed in enumerate(feeds, 1):
        label = f"第 {i} 个梦火"
        _obj(feed, ("id", "name", "afterRun", "count"), label, ("level", "filledAfter"))
        when, sid = feed["afterRun"], feed["id"]
        _integer(when, previous, runs, label + "使用时点")
        _integer(sid, 1, 10**15 - 1, label + "从者 ID")
        _integer(feed["count"], 1, 1, label + "数量")
        _text(feed["name"], label + "目标名称")
        _require(when in boundaries, label + "时间不在分段边界")
        _require(names.get(str(sid)) == feed["name"], label + "从者与编成不匹配")
        _require((when, sid) not in seen, label + "与已有安排重复")
        seen.add((when, sid))
        counts[sid] = counts.get(sid, 0) + 1
        _require(counts[sid] <= 5, label + "超出单人可用数量")
        if "level" in feed:
            level = feed["level"]
            _integer(level, 11, 15, label + "解锁等级")
            _require(sid not in levels or level == levels[sid] + 1, label + "解锁等级不连续")
            levels[sid] = level
        if "filledAfter" in feed:
            _integer(feed["filledAfter"], when + 1, runs, label + "刷满时间")
        previous = when
    return data


def read_bundle(path) -> dict:
    """返回含 steps、feeds、quest、runs、feedCount、csv、format 的已核对字典。"""
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(LIMIT + 1)
        _require(len(raw) <= LIMIT, "文件大于 32 MiB")
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
        return _validate(data)
    except OSError as exc:
        raise ValueError(f"无法读取规划文件 {path}") from exc
    except (UnicodeError, json.JSONDecodeError, RecursionError, csv.Error) as exc:
        raise ValueError("换队 JSON 或内嵌 CSV 无法解析，请从规划器重新导出") from exc
