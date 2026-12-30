"""国服 16∶9 概念礼装识别。仅读取截图与规划器本地图库，所有坐标按 1280×720 返回。

列表支持中图 7 列与小图 8 列，翻页后重新核实目标所在行。队伍栏只识别当前露出的那张图，冠位栏会轮显。
未确认的图案或满破标记返回未知，不能按空槽或未满破解释。
"""
import json
import re
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from threading import Lock

import cv2
import frameio
import cardlayout
import numpy as np


from deskcfg import WEB as PLANNER
from deskcfg import path as _path
MAA = _path('maa')
_SLOTS = (40, 240, 440, 655, 855, 1055)
_COLS = (99, 238, 378, 518, 658, 797, 937, 1077)
_ROWS = (381, 530)
_NCC = cv2.TM_CCOEFF_NORMED


def _screen(data: bytes | np.ndarray):
    if isinstance(data, np.ndarray):
        return data if data.dtype == np.uint8 and data.shape == (720, 1280, 3) else None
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
        image = frameio.template(path,'礼装图库')
        if image is not None:
            entries.append((ce["name"], cid, cv2.resize(image, (width, width))))
    if len(entries) < 2:
        raise ValueError("规划器礼装图库不可用")
    return entries


def _identify(patch, width, x0, y0, offset=2, *, gallery=None):
    h, w = patch.shape[:2]
    matches = []
    if gallery is None:
        gallery = _gallery(Path(PLANNER), width)
    for name, cid, image in gallery:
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
        image = frameio.template(path,'礼装图库')
        if image is None or image.shape[:2] != (44, 158):
            continue
        strip = cv2.resize(image, (width, round(44 * width / 158)))
        # 避开模板本身的突破标识，满破需在实际画面上独立验证。
        patch = strip[4:-4, 45:150] if width == 188 else strip[4:-4, 12:124]
        entries.append((name, cid, patch))
    return entries


_BANNER_LIMIT = 128
_banner_hits = OrderedDict()
_banner_lock = Lock()


def _banner(patch, width):
    # 只复用同一图库、同一裁切的完整像素匹配。空栏、冲突和满破仍逐帧核对。
    if patch.dtype != np.uint8 or patch.nbytes > 32768:
        return _match_banner(patch, width)
    key = (Path(PLANNER), Path(MAA), width, patch.shape, patch.tobytes())
    with _banner_lock:
        hit = _banner_hits.get(key)
        if hit is not None:
            _banner_hits.move_to_end(key)
            return dict(hit)
    result = _match_banner(patch, width)
    if result:
        with _banner_lock:
            _banner_hits[key] = tuple(result.items())
            _banner_hits.move_to_end(key)
            if len(_banner_hits) > _BANNER_LIMIT:
                _banner_hits.popitem(last=False)
    return result


def _match_banner(patch, width):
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


# 变更弹窗标题及「否」「是」按钮的低分辨率笔画。姓名另行核对。
_TRANSFER_MARKS=((470, 115, 340, '0000000000000000000000bc7c5b0704817190fe7f84822388cc04091fa141f8ae0e17c180a1dc912a8b400000f603090006a8007e3fcfe51010e87fb547c3f0504b29952241a92216040e62497ca11218c910e06038928831e09c603198c4e00000000000000000000000'), (418, 544, 44, '0007f0300ec2403e0821043f8000'), (818, 544, 44, '0007f0fe1fc000ff8de1b06f8000'))

def transfer_dialog(a):
    if a is None or a.shape!=(720,1280,3):return False
    if min((a[544:582,x:x+190].min(2)>155).mean() for x in (345,745))<.74:return False
    for x,y,w,bits in _TRANSFER_MARKS:
        mask=a[y:y+40,x:x+w].min(2)
        ink=mask>207 if y==115 else mask<100
        grid=cv2.resize(ink.astype('float32'),(w//4,10),interpolation=cv2.INTER_AREA)>.38
        ref=np.unpackbits(np.frombuffer(bytes.fromhex(bits),np.uint8))[:grid.size]
        if (grid.reshape(-1)!=ref).mean()>.105:
            if y!=115:return False
            # 仅标题可排除明亮背景。两枚按钮上的黑字及按钮亮度仍需逐一匹配。
            edges=(mask>232) & (cv2.erode(mask,np.ones((7,7),np.uint8))<119)
            grid=cv2.resize(edges.astype('float32'),(w//4,10),interpolation=cv2.INTER_AREA)>.30
            if (grid.reshape(-1)!=ref).mean()>.105:return False
            from theme_match import foreground_match
            if not foreground_match(grid.astype(np.uint8)*255,ref.reshape(grid.shape)*255):return False
    return True


def _list_page(frame):
    if frame is None:
        return False
    # 标准礼装选择界面的“决定”按钮两端。弹窗、暗屏或其它界面不做判断。
    for x in (1056, 1187):
        blue, green, red = frame[280:325, x:x+21].mean(axis=(0, 1))
        if not (blue > 175 and 115 < green < 197 and red < 76):
            return False
    return True


# 中图每列约 160.3px，小图 139.7px。只变换列表区域，不移动预览、筛选和决定。
_RATIO = 139.7 / 160.3
_TO_SMALL = np.float32([[_RATIO, 0, 158-166*_RATIO], [0, _RATIO, 21-15*_RATIO]])


def _list_pixels(frame):
    if cardlayout.size(frame) != '中':
        return frame
    view = frame.copy()
    view[360:] = cv2.warpAffine(frame[360:], _TO_SMALL, (1280, 360))
    # 第八列不存在，不把滚动条、右侧装饰当作卡片。
    view[360:, 1061:] = 0
    return view


def _to_screen(hits, medium):
    if not medium:
        return hits
    result = []
    for hit in hits:
        x = round(166 + (hit['x']-158)/_RATIO)
        y = round(375 + (hit['y']-381)/_RATIO)
        if x > 1160 or not 405 <= y <= 613:
            continue
        result.append(dict(hit, x=x, y=y, remove_y=round(375 + (hit['y']+65-381)/_RATIO)))
    return result


def click_y(hit, remove=False):
    return hit.get('remove_y', hit['y']+65) if remove else hit['y']


def scan_ce(data: bytes | np.ndarray) -> list[dict]:
    """列出当前首屏匹配到的礼装。available 只表示卡面可见且无装备标识。"""
    frame = _screen(data)
    if not _list_page(frame):
        return []
    view = _list_pixels(frame)
    return _to_screen(_scan_rows(view, _ROWS), view is not frame)


_list_art = (None, None)


def _strip_matcher():
    """每套图库只缓存 192 个精确的 19×111 卡面窄条。重新加载图库即失效。"""
    global _list_art
    entries = _gallery(Path(PLANNER),119)
    owner, lookup = _list_art
    if owner is not entries:
        @lru_cache(maxsize=192)
        def lookup(pixels):
            patch = np.frombuffer(pixels,np.uint8).reshape(19,111,3)
            return _identify(patch,119,4,23,gallery=entries)
        _list_art = (entries,lookup)
    return lookup


def _scan_rows(frame, rows, *, wanted=None):
    match_art = _strip_matcher()
    hits = []
    for row, y in enumerate(rows, 1):
        for col, x in enumerate(_COLS, 1):
            card = frame[y:y+119, x:x+119]
            # 此窄带只识别卡名。坐标、装备状态、卸除按钮及满破星始终从当前帧读取。
            match = match_art(card[23:42, 4:115].tobytes())
            if not match:
                continue
            info, image, dx, dy = match
            if wanted is not None and info['name']!=wanted:
                continue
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


# 队伍详情中「卸除」字样的二值笔画，不含卡面或账号数据。
_REMOVE_TEXT=np.unpackbits(np.frombuffer(bytes.fromhex(
    '00000000000180000000c01807c03f0e01fffe07f1e03fffe0733f03fec60777'
    'b8338c6077f1c338c6077ffe3ffc6076ffe7ffc607e3f83ffc607e0e01b8c607'
    '77f83b8c6077ffe3bfe6073ffe3bfe60731e03b8fe07b7fc3b8fe07fffc3bbdc'
    '07feee3ffc0070eee7ffc0070de63c0c00301c000000000000000000000000'
),np.uint8))[:23*44].reshape(23,44)


def remove_button(frame,*,medium=None):
    # 在原图上找白色按钮，避免缩小后再二值化丢失笔画。中图各列存在一像素取整差。
    if not _list_page(frame):return None
    if medium is None:medium=cardlayout.size(frame)=='中'
    centers=([round(166+i*160.3) for i in range(7)] if medium else [x+59 for x in _COLS])
    ink=(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)<146).astype(np.float32)
    glyph=_REMOVE_TEXT.astype(np.float32)
    templates=([cv2.resize(glyph,(w,h)) for w in (50,51) for h in (26,27)] if medium else [glyph])
    found=[]
    for x in centers:
        for tpl in templates:
            h,w=tpl.shape
            x0=x-w//2-5
            scores=cv2.matchTemplate(ink[378:706 if medium else 666,x0:x0+w+10],tpl,_NCC)
            for _ in range(2):
                _,score,_,(u,v)=cv2.minMaxLoc(scores)
                if score<.79:break
                scores[max(0,v-20):v+21,:]=-1
                cx,cy=x+u-5,378+v+h//2
                if any(abs(cx-hit['x'])<=3 and abs(cy-click_y(hit,True))<=3 for hit in found):continue
                edge,inner=(54,30) if medium else (47,25)
                left=frame[cy-9:cy+10,cx-edge:cx-inner]
                right=frame[cy-9:cy+10,cx+inner:cx+edge]
                if any((band.min(axis=2)>155).mean()<.88 for band in (left,right)):continue
                found.append(dict(x=cx,y=cy-(75 if medium else 65),remove_y=cy,current=True))
    return found[0] if len(found)==1 else None


def first_choice(data, name, mode):
    """仅在目标名称、满破要求和可用状态都符合时取首个候选。"""
    if mode=='remove':
        return remove_button(_screen(data))
    if isinstance(name,ExistingCard):
        return name.current_hit(_screen(data)) if mode=='current' else None
    matches=find_ce(data,name)
    # 尚未打开的冠位可能持有目标卡。同一帧只扫描一次，优先空闲副本。
    if mode=='available_or_transfer':
        mode='available' if any(h['available'] for h in matches) else 'transfer'
    if mode=='transfer':
        occupied=[h for h in matches if h['equipped'] and not h['current'] and h['mlb'] is True]
        return occupied[0] if len(occupied)==1 else None
    hits=[h for h in matches if h[mode]]
    if not hits:return None
    top=min(h['y'] for h in hits)
    return min((h for h in hits if h['y']<=top+10),key=lambda h:h['x'])

def find_ce(data: bytes | np.ndarray, name: str) -> list[dict]:
    """按姓名精确查找，含“· 满破”后缀的请求会要求四星齐全。"""
    bare = re.sub(r"\s*·\s*满破\s*$", "", name.strip())
    frame=_screen(data)
    if not _list_page(frame):
        return []
    source=frame
    frame=_list_pixels(frame)
    rows=_locate_rows(frame,bare)
    rows=[next((r for r in _ROWS if abs(r-y)<=2),y) for y in rows]
    matches=_to_screen(_scan_rows(frame,rows or _ROWS,wanted=bare),frame is not source)
    return [hit for hit in matches if bare == name.strip() or hit["mlb"] is True]


def preview_ce(data: bytes | np.ndarray) -> dict:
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


def _warning(card):
    # 1280×720 下三角标在 188×85 的礼装横幅中央闪烁，检查两条边、底边和叹号。
    b,g,r=cv2.split(card.astype(np.int16))
    red=(r>145)&(r-g>37)&(r-b>33)
    yy=np.arange(10,74)
    for shift in (-1,0,1):
        mid=94+shift
        dx=np.rint(.57*yy).astype(int)
        if (red[yy,mid-dx].mean()>.73 and red[yy,mid+dx].mean()>.73 and
                red[78:82,mid-37:mid+37].mean()>.49 and red[28:55,mid-2:mid+2].mean()>.8
                and red[60:68,mid-2:mid+2].mean()>.64 and
                red[27:54,mid-13:mid-6].mean()<.55 and red[27:54,mid+6:mid+13].mean()<.55):
            return True
    return False


def _sides(card):
    # 两侧在同一卡图、同一缩放、同一偏移下分别达标。中间图标与右下满破星不参与相似度。
    scores={}
    for w,x0,left,right in ((188,0,8,179),(149,-20,25,163),(160,-11,16,166),(140,-24,29,161)):
        bands=[(left,45),(143,right)]
        patches=[card[6:60,l:r] for l,r in bands]
        for name,cid,img in _gallery(Path(PLANNER),w):
            mats=[cv2.matchTemplate(img[:,l+x0-3:r+x0+3],p,_NCC) for (l,r),p in zip(bands,patches)]
            _,score,_,(dx,y)=cv2.minMaxLoc((mats[0]+mats[1])*.5)
            if score<=scores.get(cid,(-1,))[0]:continue
            error=max(cv2.absdiff(img[y:y+54,l+x0-3+dx:r+x0-3+dx],p).mean() for (l,r),p in zip(bands,patches))
            scores[cid]=(score,name,cid,min(m[y,dx] for m in mats),error)
    ranked=sorted(scores.values(),reverse=True)
    if len(ranked)<2:return None
    score,name,cid,weaker,error=ranked[0]
    margin=score-ranked[1][0]
    if score>.92 and weaker>.87 and error<19 and margin>.075:
        return dict(name=name,id=cid,score=round(score,4),margin=round(margin,4))


class ExistingCard:
    '''只代表当前自有槽的原卡，不作为可选目标，也不持久化画面。'''
    def __init__(self,card):
        self.art=card.copy()
    def __str__(self):return '原有满破礼装（待按卡面核实）'
    def __eq__(self,other):
        return isinstance(other,ExistingCard) and cv2.absdiff(self.art[5:80,10:166],other.art[5:80,10:166]).mean()<7
    def matches_preview(self,frame):
        if not _list_page(frame):return False
        preview=frame[302:345,80:202]
        for width in (157,159):
            ref=cv2.resize(self.art,(width,round(width*85/188)))
            _,score,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(ref,preview,_NCC))
            if score>.92 and abs(x-6)<=3 and cv2.absdiff(ref[y:y+43,x:x+122],preview).mean()<18:return True
        return False

    def current_hit(self,frame):
        if not self.matches_preview(frame):return None
        # 只有当前装备同时满足原卡面、四颗突破星及白色卸除按钮才允许卸除。
        source=frame
        frame=_list_pixels(frame)
        patch=cv2.resize(self.art,(119,54))[4:39,12:101]
        hits=[]
        for x in _COLS:
            scores=cv2.matchTemplate(frame[380:638,x+10:x+103],patch,_NCC)
            for _ in range(2):
                _,score,_,(u,v)=cv2.minMaxLoc(scores)
                if score<.91:break
                scores[max(0,v-48):v+49,:]=-1
                xx=x+10+u
                if cv2.absdiff(frame[380+v:415+v,xx:xx+89],patch).mean()>19:continue
                for y in range(max(365,380+v-69),min(580,380+v-3)):
                    card=frame[y:y+119,x:x+119]
                    if (card[102:115,5:115].min(axis=2)>161).mean()<=.56:continue
                    if frame[y+121:y+128,x+10:x+40].mean(axis=(0,1)).min()<=165:continue
                    if _diamonds(card)!=4:continue
                    hits.append(dict(x=x+59,y=y+46,current=True))
                    break
        hits=_to_screen(hits,frame is not source)
        return hits[0] if len(hits)==1 else None


@lru_cache(maxsize=1)
def _grand_blank_ref():
    return np.load(Path(__file__).with_name('grand_empty.npy'),allow_pickle=False)


def reward_placeholder(card):
    # 确认页的空报酬栏透出从者立绘，不能按弹窗整块像素或通常礼装空栏识别。
    # 只在已判明是冠位报酬轮显时调用。字样左右两半、中央菱形和亮度同时核验。
    if card is None or card.shape!=(85,188,3) or _warning(card) or _star(card):return False
    thumb=cv2.resize(card,(94,42),interpolation=cv2.INTER_AREA)
    actual=cv2.cvtColor(thumb,cv2.COLOR_BGR2GRAY)
    ref=cv2.cvtColor(_grand_blank_ref(),cv2.COLOR_BGR2GRAY)
    if actual.mean()>=130 or actual[14:29,13:80].std()<30:return False
    # 文字和菱形上下两端分开判断，避免轮显过渡时文字尚在、下张卡面已经出现。
    for roi,cutoff in ((np.s_[14:29,13:46],.91),(np.s_[14:29,47:80],.91),
                       (np.s_[4:39,34:60],.91),(np.s_[5:15,36:58],.60),(np.s_[28:39,36:58],.60)):
        if cv2.matchTemplate(actual[roi],ref[roi],_NCC)[0,0]<cutoff:return False
    return True


def _inspect_card(card, slot):
    result = dict(slot=slot, recognized=False, empty=False, name="", id="",
                  score=0., margin=0., mlb=None)
    if card is None:
        return result
    result['conflict']=_warning(card)
    score = _blank_score(card)
    if not result['conflict'] and score > .68:
        return dict(result, recognized=True, empty=True, score=round(score, 4))
    result["mlb"] = _star(card)
    match = _sides(card) if result['conflict'] else _banner(card[5:80, 40:155], 188)
    if match:
        result.update(match, recognized=True)
    return result


def inspect_ce(data: bytes | np.ndarray, slot: int) -> dict:
    """核验队伍栏当前显示礼装，slot 从 1 起。调用方需先确认处于队伍页。"""
    if slot not in range(1, 7):
        raise ValueError("位置须为 1 到 6")
    frame = _screen(data)
    x = _SLOTS[slot-1]
    return _inspect_card(None if frame is None else frame[435:520, x:x+188], slot)


def _grand_dialog(frame):
    if frame is None:
        return False
    # 仍核对两个按钮的亮度，同时核对概念礼装选择、报酬提升礼装和决定三个锚点。
    for x in (304, 706):
        strip = frame[539:585, x:x+269]
        if not .68 < (strip.min(axis=2) > 171).mean() < .94:
            return False
    from device import matches
    return matches(frame, 'dialog')


def inspect_grand(data: bytes | np.ndarray) -> dict:
    """冠位从者的三栏弹窗，只读左侧通常礼装与右侧报酬提升礼装，跳过牵绊礼装。"""
    frame = _screen(data)
    dialog = _grand_dialog(frame)
    ce = _inspect_card(frame[268:353, 296:484] if dialog else None, 1)
    grand = _inspect_card(frame[268:353, 796:984] if dialog else None, 3)
    if dialog and not grand['recognized'] and not grand.get('conflict'):
        # 冠位的空栏中央还有“报酬提升礼装”字样，不能使用通常栏空位阈值。
        ref=_grand_blank_ref()
        actual=cv2.resize(frame[268:353,796:984],(94,42),interpolation=cv2.INTER_AREA)
        score=float(cv2.matchTemplate(actual,ref,_NCC)[0,0])
        if score>.94 and cv2.absdiff(actual,ref).mean()<8:
            grand.update(recognized=True,empty=True,score=score)
    return dict(dialog=dialog, recognized=ce["recognized"] and grand["recognized"],
                ce=ce, grand=grand)
