"""离线核验国服 16∶9 队伍确认页。仅解码传入的图片并读取本机 MaaFgo 素材。

recognized 表示六个位置的从者均已识别。助战独立核验，support 为 1 至 6
或 None。score 为模板相关系数，不是概率。这里不判断礼装、关卡和出击条件。
"""

import json
import re
from functools import lru_cache
from pathlib import Path

import cv2
import frameio
import numpy as np


_X = (40, 240, 440, 655, 855, 1055)
_CARD = (slice(30, 154), slice(39, 147))


def _decode(data):
    if not data:
        return None
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


def _image(path):
    return frameio.template(path)


def _unrecognized(reason):
    return {"recognized": False, "slots": [], "support": None, "reason": reason}


def _normalize_screen(raw, button):
    # BBC 有时会把旋转后的竖向图像横向压缩存成 1280×720。
    h, w = raw.shape[:2]
    if min(h, w) < 360 or abs(max(h, w) / min(h, w) - 16 / 9) > 0.05:
        return None
    for rotation in (None, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE,
                     cv2.ROTATE_180):
        frame = raw if rotation is None else cv2.rotate(raw, rotation)
        frame = cv2.resize(frame, (1280, 720))
        roi = frame[636:710, 1086:1251]
        _, score, _, (x, y) = cv2.minMaxLoc(
            cv2.matchTemplate(roi, button, cv2.TM_CCOEFF_NORMED)
        )
        if score < 0.90 or abs(x - 15) > 5 or abs(y - 13) > 5:
            continue
        # 半透明弹窗或暗屏可能保留文字轮廓，但按钮已经不可见。
        patch = roi[y:y + button.shape[0], x:x + button.shape[1]]
        if cv2.absdiff(patch, button).mean() < 20:
            return frame
    return None


def _sample(card):
    return cv2.resize(card[_CARD], (27, 31), interpolation=cv2.INTER_AREA)


def _features(samples):
    a = np.stack(samples).astype(np.float32)
    a -= a.mean(axis=(1, 2), keepdims=True)
    a = a.reshape(len(a), -1)
    return a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-6)


# 国服的“灵衣固定”蓝标会遮住卡面右下角。保留整段上部和左侧可见区域。
_VISIBLE=np.ones((31,27),dtype=bool)
_VISIBLE[9:,13:]=False

def _fixed_badge(card):
    patch=card[77:135,108:178].astype(np.int16)
    if patch.shape!=(58,70,3):return False
    b,g,r=cv2.split(patch)
    blue=(b>=85)&(b-r>39)&(b-g>10)&(g<169)
    white=(patch.min(2)>170)&(np.ptp(patch,axis=2)<62)
    return bool(blue.mean()>.33 and white.mean()>.026 and
                all(blue[ys,xs].mean()>.18 and white[ys,xs].mean()>.008
                    for ys in (slice(0,29),slice(29,58)) for xs in (slice(0,35),slice(35,70))))

def _partial_features(samples):
    return _features([s[_VISIBLE].reshape(-1,1,3) for s in samples])

def _partial_match(card,sample,templates,matrix,groups,minimum):
    if not _fixed_badge(card):return None
    row=matrix @ _partial_features([sample])[0]
    best=int(np.argmax(row))
    if groups[best] is None:return None
    score=float(row[best])
    gap=score-max((float(v) for j,v in enumerate(row) if groups[j]!=groups[best]),default=1.0)
    diff=cv2.absdiff(sample,templates[best])
    # 只接受误差集中在蓝标处、其余卡面高度一致的匹配。不能用方案中的人选猜身份。
    if (score<.93 or gap<minimum or diff[_VISIBLE].mean()>=15 or
            diff[12:26,17:27].mean()<23):return None
    return best,score,gap


@lru_cache(maxsize=1)
def _load_gallery(root):
    path = root / "agent/custom/servant_list.json"
    data = json.loads(path.read_text(encoding="utf-8-sig"))["servants"]
    by_filename = {}
    by_prefix = {}
    for entry in data:
        sid = str(entry["id"])
        for filename in entry.get("images") or []:
            by_filename[filename] = entry
        if sid.endswith("00"):
            by_prefix[sid[:-2]] = entry

    samples, entries = [], []
    for p in sorted((root / "resource/base/image/NarrowFigures").glob("f_*.png")):
        match = re.fullmatch(r"f_(\d+)\d{3}d?\.png", p.name)
        entry = by_filename.get(p.name)
        if entry is None and p.name in ('f_8002000.png','f_8002100.png'):
            entry=by_prefix.get('8001')
        if entry is None and match:
            entry = by_prefix.get(match.group(1))
        # 保留无对应角色的图片参与比较，避免把它们误认成最相近的已知角色。
        samples.append(_sample(_image(p)))
        entries.append(entry)
    if not entries:
        raise ValueError("未找到 NarrowFigures 从者图像")
    return entries, samples, _features(samples)

@lru_cache(maxsize=1)
def _badge_gallery(root):
    entries,samples,_=_load_gallery(root)
    return _partial_features(samples),[str(e['id']) if e else None for e in entries]


@lru_cache(maxsize=1)
def _upper_gallery(root):
    _,samples,_=_load_gallery(root)
    return _features([im[:20] for im in samples])

def _upper_agrees(sample,root,entries,templates,entry):
    # 下缘的活动加成可能遮住暗色卡面。独立比对未遮挡部分并排除相近从者。
    scores=_upper_gallery(root) @ _features([sample[:20]])[0]
    top=int(np.argmax(scores))
    if entries[top] is not entry or scores[top]<.955:return False
    rival=max((float(v) for j,v in enumerate(scores) if entries[j] is not entry),default=1.)
    return scores[top]-rival>.14 and cv2.absdiff(sample[:20],templates[top][:20]).mean()<10

def _identify(frame, root):
    entries, template_samples, gallery = _load_gallery(root)
    samples = [_sample(frame[224:, x:]) for x in _X]
    scores = _features(samples) @ gallery.T
    slots = []
    for i, row in enumerate(scores):
        order = np.argsort(-row)
        best = int(order[0])
        entry = entries[best]
        # 不同灵基、灵衣可能共用同一张脸。只和其他从者比较分差。
        rival = next((float(row[j]) for j in order[1:] if entries[j] is not entry), 1.0)
        score = float(row[best])
        margin = score - rival
        mae = cv2.absdiff(samples[i], template_samples[best]).mean()
        valid = bool(entry and score >= 0.87 and margin >= 0.075 and mae < 25)
        if not valid and entry and score>=.70 and margin>.13 and mae<14:
            valid=bool(_upper_agrees(samples[i],root,entries,template_samples,entry))
        if not valid:
            card=frame[224:, _X[i]:]
            if _fixed_badge(card):
                match=_partial_match(card,samples[i],template_samples,*_badge_gallery(root),.10)
                if match:
                    best,score,margin=match
                    entry=entries[best]
                    valid=True
        slots.append({
            "slot": i + 1, "recognized": valid,
            "id": str(entry["id"]) if valid else "",
            "name": entry["name"] if valid else "未识别",
            "collection_no": entry.get("collection_no") if valid else None,
            "score": round(score, 4), "margin": round(margin, 4),
        })
    return slots


@lru_cache(maxsize=4)
def _support_icons(root):
    folder = root / "BBchannel/assets/battle/CH"
    plus = cv2.resize(_image(folder / "assist1.png"), (48, 21), interpolation=cv2.INTER_AREA)
    last = cv2.resize(_image(folder / "assist.png"), (29, 22), interpolation=cv2.INTER_AREA)
    return plus,last


def _support(frame, root):
    try:
        plus,last=_support_icons(root)
    except (OSError, ValueError, cv2.error):
        return None
    hits = []
    for i, x in enumerate(_X, 1):
        _, a, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(
            frame[172:214, x + 75:x + 141], plus, cv2.TM_CCOEFF_NORMED))
        _, b, _, (r, t) = cv2.minMaxLoc(cv2.matchTemplate(
            frame[172:214, x + 127:x + 176], last, cv2.TM_CCOEFF_NORMED))
        if a >= 0.78 and b >= 0.78 and abs(r - u - 2) <= 4 and abs(t - v) <= 3:
            hits.append(i)
    return hits[0] if len(hits) == 1 else None


def inspect_team(image_bytes: bytes, maa_root: Path) -> dict:
    """返回六位从者及助战位置。无法确认的槽位不提供推测的从者 ID。"""
    try:
        raw = _decode(image_bytes)
        if raw is None:
            return _unrecognized("截图无法解码")
        root = maa_root if hasattr(maa_root,'bbc') else Path(maa_root).resolve()
        button = _image(root / "resource/cn/image/battle/开始任务.png")
        frame = _normalize_screen(raw, button)
        if frame is None:
            return _unrecognized("未识别到国服 16∶9 队伍确认页，或界面被遮挡")
        slots = _identify(frame, root)
        support = _support(frame, root)
        uncertain = [str(p["slot"]) for p in slots if not p["recognized"]]
        reason = ""
        if uncertain:
            reason = "无法确认第 " + "、".join(uncertain) + " 位从者"
        elif support is None:
            reason = "已识别六位从者，未能唯一确认助战位置"
        return {"recognized": not uncertain, "slots": slots, "support": support, "reason": reason}
    except (OSError, ValueError, TypeError, KeyError, cv2.error) as exc:
        return _unrecognized(f"无法核验截图或读取本地模板（{exc}）")
