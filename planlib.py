"""读取 FGO 羁绊规划器的「导出 CSV」，按局数和游戏站位查看换队要求。"""

import csv


_FIELDS = {
    "id": "从者ID", "name": "从者", "ce": "普通礼装", "grand": "冠位礼装",
    "form": "战斗形象", "class": "职阶", "condition": "礼装形象条件",
}
_REQUIRED = ("起始局", "结束局", "位置", "茶壶", *_FIELDS.values())


def _number(value, field, line):
    if not value.isascii() or not value.isdigit() or len(value) > 15 or int(value) < 1:
        raise ValueError(f"第 {line} 行的{field}必须是正整数")
    return int(value)


def _read_rows(reader):
    header = reader.fieldnames or []
    missing = [key for key in _REQUIRED if key not in header]
    if missing:
        raise ValueError("规划表缺少列 " + "、".join(missing) + "，请使用规划器的「导出 CSV」")
    if len(header) != len(set(header)):
        raise ValueError("规划表包含重复列名")
    steps = {}
    for row in reader:
        line = reader.line_num
        if None in row or None in row.values():
            raise ValueError(f"第 {line} 行的列数和表头不一致")
        row = {key: value.strip() for key, value in row.items()}
        if not row["起始局"] and not row["结束局"]:
            continue  # 零局参考编成不安排战斗
        start = _number(row["起始局"], "起始局", line)
        end = _number(row["结束局"], "结束局", line)
        if end < start:
            raise ValueError(f"第 {line} 行的结束局小于起始局")
        pos = _number(row["位置"], "位置", line)
        if pos > 6:
            raise ValueError(f"第 {line} 行的位置超出 1 至 6")
        if row["茶壶"] not in ("", "使用"):
            raise ValueError(f"第 {line} 行的茶壶设置无法识别")
        tea = row["茶壶"] == "使用"
        key = (start, end)
        if key not in steps:
            steps[key] = dict(start=start, end=end, slots=[None] * 6, tea=tea)
        step = steps[key]
        if step["tea"] != tea:
            raise ValueError(f"第 {line} 行与同一段的茶壶设置不一致")
        slot = {k: row[v] for k, v in _FIELDS.items()}
        if slot["name"] == "助战":
            if slot["id"]:
                raise ValueError(f"第 {line} 行的助战不应有从者ID")
        elif slot["name"] in ("", "空位"):
            slot["name"] = ""
            if any(slot.values()):
                raise ValueError(f"第 {line} 行的空位含有从者或礼装信息")
        else:
            slot["id"] = str(_number(slot["id"], "从者ID", line))
        previous = step["slots"][pos - 1]
        if previous is not None and previous != slot:
            raise ValueError(f"第 {line} 行的 {pos} 号位在同一段内重复且内容不同")
        step["slots"][pos - 1] = slot

    if not steps:
        raise ValueError("规划表没有可执行的局数，零局参考编成不能用于刷本")
    expected = 1
    for (start, end), step in steps.items():
        if start != expected:
            raise ValueError(f"规划局数不连续，应从第 {expected} 局开始，实际为第 {start} 局")
        expected = end + 1
        slots = [s if s is not None else dict.fromkeys(_FIELDS, "") for s in step["slots"]]
        ids = [s["id"] for s in slots if s["id"]]
        if len(ids) != len(set(ids)):
            raise ValueError(f"第 {start} 局有重复的自有从者ID")
        if sum(s["name"] == "助战" for s in slots) > 1:
            raise ValueError(f"第 {start} 局有多个助战位置")
        if not any(s["name"] for s in slots):
            raise ValueError(f"第 {start} 局的编成全为空位")
        step["slots"] = slots
    return list(steps.values())


def read_plan(path) -> list[dict]:
    """按 CSV 中的段落顺序返回连续的闭区间，位置 1 对应 slots[0]。"""
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as stream:
            return _read_rows(csv.DictReader(stream, strict=True))
    except UnicodeError as exc:
        raise ValueError("无法按 UTF-8 读取规划表，请从规划器重新导出 CSV") from exc
    except csv.Error as exc:
        raise ValueError("规划表 CSV 格式错误，请检查分隔符和引号") from exc
    except OSError as exc:
        raise ValueError(f"无法打开规划表 {path}，请检查文件位置和读取权限") from exc


def project(step, support_slot=2) -> list[dict]:
    """在副本中把助战移到指定的游戏位置，保持其余槽位的相对顺序。"""
    if type(support_slot) is not int or not 1 <= support_slot <= 6:
        raise ValueError("助战位置必须是 1 至 6 的整数")
    slots = [s.copy() for s in step["slots"]]
    if len(slots) != 6:
        raise ValueError("编成必须包含六个位置，未使用的位置应留空")
    source = next((i for i, s in enumerate(slots) if s["name"] == "助战"), None)
    if source is not None:
        slots.insert(support_slot - 1, slots.pop(source))
    return slots


def _label(slot, show_id):
    name = slot["name"] or "空位"
    if slot["class"]:
        name += f"（{slot['class']}）"
    if show_id and slot["id"]:
        name += f" #{slot['id']}"
    return name


def describe_changes(oldslots, newslots) -> list[str]:
    """每个发生变化的位置输出一行，保留礼装满破信息。"""
    if len(oldslots) != 6 or len(newslots) != 6:
        raise ValueError("比较编成时两队都必须包含六个位置")
    changes = []
    for pos, (old, new) in enumerate(zip(oldslots, newslots), 1):
        parts = []
        if any(old[k] != new[k] for k in ("id", "name", "class")):
            same = old["name"] == new["name"] and old["class"] == new["class"]
            parts.append(f"{_label(old, same)} → {_label(new, same)}")
        for key, label, empty in (("ce", "礼装", "无"), ("grand", "冠位礼装", "无"),
                                  ("form", "形象", "未限定"), ("condition", "形象条件", "无")):
            if old[key] != new[key]:
                parts.append(f"{label} {old[key] or empty} → {new[key] or empty}")
        if parts:
            changes.append(f"{pos} 号位  " + "，".join(parts))
    return changes
