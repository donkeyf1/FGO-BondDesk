"""国服 16∶9 概念礼装识别。仅读取截图与规划器本地图库，所有坐标按 1280×720 返回。

列表支持标准 8 列，翻页后重新核实目标所在行。队伍栏只识别当前露出的那张图，冠位栏会轮显。
未确认的图案或满破标记返回未知，不能按空槽或未满破解释。
"""
import json
import re
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np


from deskcfg import WEB as PLANNER
from deskcfg import path as _path
MAA = _path('maa')
_SLOTS = (40, 240, 440, 655, 855, 1055)
_COLS = (99, 238, 378, 518, 658, 797, 937, 1077)
_ROWS = (381, 530)
_NCC = cv2.TM_CCOEFF_NORMED


def _screen(data):
    if not data:
        return None
    im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if im is None:
        return None
    h, w = im.shape[:2]
    if h < 540 or abs(w / h - 16 / 9) > 0.02:
        return None
    return cv2.resize(im, (1280, 720)) if (w, h) != (1280, 720) else im


@lru_cache(maxsize=8)
def _gallery(root, width):
    text = (root / "catalog.js").read_text(encoding="utf-8-sig")
    catalog = json.JSONDecoder().raw_decode(text.split("=", 1)[1].lstrip())[0]
    entries = []
    for ce in catalog["ces"]:
        cid = str(int(ce["id"]))
        path = root / "portraits" / f"ce-{cid}.png"
        if not path.is_file():
            continue
        image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if image is not None:
            entries.append((ce["name"], cid, cv2.resize(image, (width, width))))
    if len(entries) < 2:
        raise ValueError("规划器礼装图库不可用")
    return entries


def _identify(patch, width, x0, y0, offset=2):
    h, w = patch.shape[:2]
    matches = []
    for name, cid, image in _gallery(Path(PLANNER), width):
        # 名单卡片固定裁切，队伍栏与预览图按各张礼装的构图上下移动。
        top, bottom = (y0-offset, y0+h+offset) if width == 119 else (0, width)
        region = image[top:bottom, x0-offset:x0+w+offset]
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(region, patch, _NCC))
        matches.append((score, name, cid, image, x-offset, y+top-y0))
    matches.sort(key=lambda hit: hit[0], reverse=True)
    score, name, cid, image, dx, dy = matches[0]
    margin = score - matches[1][0]
    x, y = x0+dx, y0+dy
    error = cv2.absdiff(patch, image[y:y+h, x:x+w]).mean()
    if score < .86 or margin < .075 or error > 21:
        return None
    return {"name": name, "id": cid, "score": round(score, 4),
            "margin": round(margin, 4)}, image, dx, dy


@lru_cache(maxsize=4)
def _strips(root, planner, width):
    # 部分礼装在横幅中使用了与方形头像不同的取景范围。
    entries = []
    names = {name: cid for name, cid, _ in _gallery(planner, width)}
    for name, cid in names.items():
        path = root / "resource/base/image/lizhuang/满破" / (name + ".png")
        if not path.is_file():
            continue
        image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if image is None or image.shape[:2] != (44, 158):
            continue
        strip = cv2.resize(image, (width, round(44 * width / 158)))
        # 避开模板本身的突破标识，满破需在实际画面上独立验证。
        patch = strip[4:-4, 45:150] if width == 188 else strip[4:-4, 12:124]
        entries.append((name, cid, patch))
    return entries


def _banner(patch, width):
    x, y = (40, 55) if width == 188 else (6, 56)
    match = _identify(patch, width, x, y, 4)
    if match:
        return match[0]
    # 英灵极点等礼装的横幅展示比方形头像更宽，使用实测 0.795 倍比例。
    if width == 157:
        match = _identify(patch[:, 16:121], 125, 6, 0, 4)
    else:
        match = _identify(patch, 149, 20, 0, 4)
    if match:
        return match[0]
    # 迦勒底之人的方形图略向右裁切，横幅和头像约相差 15%。
    if width == 157:
        match = _identify(patch[:, 16:121], 134, 14, 0, 6)
    else:
        match = _identify(patch, 160, 29, 0, 6)
    if match:
        return match[0]
    matches = []
    for name, cid, strip in _strips(Path(MAA), Path(PLANNER), width):
        _, score, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(patch, strip, _NCC))
        h, w = strip.shape[:2]
        error = cv2.absdiff(patch[v:v+h, u:u+w], strip).mean()
        matches.append((score, name, cid, error, u, v))
    if len(matches) < 2:
        return None
    matches.sort(reverse=True)
    score, name, cid, error, u, v = matches[0]
    margin = score - matches[1][0]
    cx, cy = (5, 15) if width == 188 else (6, 4)
    if score >= .86 and margin >= .10 and error < 20 and abs(u-cx) < 4 and abs(v-cy) < 4:
        return {"name": name, "id": cid, "score": round(score, 4), "margin": round(margin, 4)}
    return None


def _diamonds(card):
    # 四颗突破星的中心都有从亮黄渐变到蓝白的竖条，区别于下方金色稀有度星。
    profile = np.float32([[39, 255, 255], [88, 255, 255], [150, 255, 255],
                          [171, 255, 255], [133, 199, 199], [123, 184, 184],
                          [159, 214, 165], [213, 213, 154]])
    n = 0
    for x in (60, 75, 90, 105):
        errors = [np.abs(card[y:y+8, u].astype(np.float32) - profile).mean()
                  for y in (83, 84, 85) for u in range(x-1, x+2)]
        n += int(min(errors) < 20)
    return n


def _list_page(frame):
    if frame is None:
        return False
    # 标准礼装选择界面的“决定”按钮两端。弹窗、暗屏或其它界面不做判断。
    for x in (1056, 1187):
        blue, green, red = frame[280:325, x:x+21].mean(axis=(0, 1))
        if not (blue > 175 and 115 < green < 197 and red < 76):
            return False
    return True


def scan_ce(data: bytes) -> list[dict]:
    """列出当前首屏匹配到的礼装。available 只表示卡面可见且无装备标识。"""
    frame = _screen(data)
    if not _list_page(frame):
        return []
    return _scan_rows(frame, _ROWS)


def _scan_rows(frame, rows):
    hits = []
    for row, y in enumerate(rows, 1):
        for col, x in enumerate(_COLS, 1):
            card = frame[y:y+119, x:x+119]
            # 此窄带避开等级、装备中提示、消耗及突破星。
            match = _identify(card[23:42, 4:115], 119, 4, 23)
            if not match:
                continue
            info, image, dx, dy = match
            center = card[48:78, 16:57]
            raw = image[48+dy:78+dy, 16+dx:57+dx]
            error = float(cv2.absdiff(center, raw).mean())
            # 未选卡的金色“礼装”条在选中后会被白色“卸除”按钮覆盖。
            blue, green, red = frame[y+121:y+128, x+10:x+40].mean(axis=(0, 1))
            gold = bool(blue < 75 and green > 135 and red > 187)
            white = float((card[102:115, 5:115].min(axis=2) > 161).mean())
            current = bool(white > .56 and min(blue, green, red) > 165)
            diamonds = _diamonds(card)
            hits.append(dict(info, x=x+59, y=y+46, row=row, col=col,
                             diamonds=diamonds, mlb=True if diamonds == 4 else None,
                             equipped=current or error > 38, current=current,
                             available=error < 20 and gold))
    return hits


def _locate_rows(frame, name):
    # 滚动后行首不再固定。窄条仅生成候选坐标，必须再做全图库比对、满破和占用检查。
    for label,_,image in _gallery(Path(PLANNER),119):
        if label!=name:
            continue
        rows=[]
        strip=image[23:42,4:115]
        for x in _COLS:
            m=cv2.matchTemplate(frame[381:635,x+2:x+117],strip,_NCC)
            for _ in range(2):
                _,score,_,(_,v)=cv2.minMaxLoc(m)
                if score<.84:
                    break
                m[max(v-50,0):v+51,:]=-1
                y=381+v-23
                if 361<=y<=589 and not any(abs(y-r)<=3 for r in rows):
                    rows.append(y)
        return sorted(rows)
    return []


def first_choice(data, name, mode):
    """仅在目标名称、满破要求和可用状态都符合时取首个候选。"""
    hits=[h for h in find_ce(data,name) if h[mode]]
    if not hits:return None
    top=min(h['y'] for h in hits)
    return min((h for h in hits if h['y']<=top+10),key=lambda h:h['x'])

def find_ce(data: bytes, name: str) -> list[dict]:
    """按姓名精确查找，含“· 满破”后缀的请求会要求四星齐全。"""
    bare = re.sub(r"\s*·\s*满破\s*$", "", name.strip())
    frame=_screen(data)
    if not _list_page(frame):
        return []
    rows=_locate_rows(frame,bare)
    rows=[next((r for r in _ROWS if abs(r-y)<=2),y) for y in rows]
    matches=_scan_rows(frame,rows or _ROWS)
    return [hit for hit in matches if hit["name"] == bare
            and (bare == name.strip() or hit["mlb"] is True)]


def preview_ce(data: bytes) -> dict:
    """确认点击后左上卡片下方的小图。不能核验时返回 recognized=False。"""
    frame = _screen(data)
    if _list_page(frame):
        score = _blank_score(cv2.resize(frame[301:346, 102:203], (188, 85)))
        if score > .68:
            return {"recognized": True, "empty": True, "name": "", "id": "",
                    "score": round(score, 4)}
        match = _banner(frame[302:345, 80:202], 157)
        if match:
            return dict(match, recognized=True, empty=False)
    return {"recognized": False, "name": "", "id": "", "empty": False}


def _blank_score(card):
    # 空槽中央的灰色双菱形标志。单纯低亮度或不认识的卡图不能判空。
    shape = np.zeros((64, 49), np.uint8)
    for y in (23, 38):
        points = np.int32([[24, y-19], [39, y], [24, y+19], [9, y]])
        cv2.polylines(shape, [points], True, 255, 4, lineType=cv2.LINE_AA)
    mask = (shape * np.linspace(.35, 1.1, 64)[:, None]).clip(0, 255).astype(np.uint8)
    area = cv2.cvtColor(card[:, 60:128], cv2.COLOR_BGR2GRAY)
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, mask, _NCC))
    return score if abs(x-10) <= 2 and abs(y-12) <= 2 and area.mean() < 130 else 0.


def _star(card):
    profile = np.float32([[23,242,242], [22,250,250], [25,255,255],
                          [51,255,255], [94,255,255], [140,255,255],
                          [171,255,255], [167,250,250], [129,193,193],
                          [123,184,184], [136,195,168], [164,205,148],
                          [203,203,146], [245,245,175], [242,242,172]])
    error = min(float(np.abs(card[y:y+15, x].astype(np.float32)-profile).mean())
                for y in (61,62,63) for x in (173,174,175))
    return True if error < 19 else None


def _inspect_card(card, slot):
    result = dict(slot=slot, recognized=False, empty=False, name="", id="",
                  score=0., margin=0., mlb=None)
    if card is None:
        return result
    score = _blank_score(card)
    if score > .68:
        return dict(result, recognized=True, empty=True, score=round(score, 4))
    result["mlb"] = _star(card)
    match = _banner(card[5:80, 40:155], 188)
    if match:
        result.update(match, recognized=True)
    return result


def inspect_ce(data: bytes, slot: int) -> dict:
    """核验队伍栏当前显示礼装，slot 从 1 起。调用方需先确认处于队伍页。"""
    if slot not in range(1, 7):
        raise ValueError("位置须为 1 到 6")
    frame = _screen(data)
    x = _SLOTS[slot-1]
    return _inspect_card(None if frame is None else frame[435:520, x:x+188], slot)


def _grand_dialog(frame):
    if frame is None:
        return False
    # 两枚白色按钮、卡片左右的深蓝区域及其位置，避免把队伍页误判为选择弹窗。
    for x in (304, 706):
        strip = frame[539:585, x:x+269]
        if not .68 < (strip.min(axis=2) > 171).mean() < .94:
            return False
    for x in (225, 1000):
        blue, green, red = frame[210:370, x:x+55].mean(axis=(0, 1))
        if blue < red + 18 or red > 82 or green > 102:
            return False
    return True


def inspect_grand(data: bytes) -> dict:
    """冠位从者的三栏弹窗，只读左侧通常礼装与右侧报酬提升礼装，跳过牵绊礼装。"""
    frame = _screen(data)
    dialog = _grand_dialog(frame)
    ce = _inspect_card(frame[268:353, 296:484] if dialog else None, 1)
    grand = _inspect_card(frame[268:353, 796:984] if dialog else None, 3)
    if dialog and not grand['recognized']:
        # 冠位的空栏中央还有“报酬提升礼装”字样，不能使用通常栏空位阈值。
        ref=np.load(Path(__file__).with_name('grand_empty.npy'),allow_pickle=False)
        actual=cv2.resize(frame[268:353,796:984],(94,42),interpolation=cv2.INTER_AREA)
        score=float(cv2.matchTemplate(actual,ref,_NCC)[0,0])
        if score>.94 and cv2.absdiff(actual,ref).mean()<8:
            grand.update(recognized=True,empty=True,score=score)
    return dict(dialog=dialog, recognized=ce["recognized"] and grand["recognized"],
                ce=ce, grand=grand)
