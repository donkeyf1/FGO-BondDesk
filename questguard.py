"""优先匹配上次执行，否则按方案全名查找国服关卡。"""
import re
import time
import unicodedata
import cv2
import numpy as np
from device import require


def origin(point):
    x,y=point[0]-254,point[1]-43
    require(0<=x<=770 and 58<=y<=594,'关卡卡片显示不完整，请手动回到本关的队伍确认页。')
    return x,y

def sample(frame,point):
    # 即使画面接近黑屏，归一化相关系数也可能很高，另核对标记的白底亮度。
    if point is None:return None
    x,y=origin(point)
    marker=frame[y:y+23,x:x+61]
    light=float(np.percentile(cv2.cvtColor(marker,cv2.COLOR_BGR2GRAY),85))
    return (point,light) if light>=190 else None


def same_marker(a,b):
    return bool(a and b and abs(a[1]-b[1])<=12 and
                all(abs(x-y)<=2 for x,y in zip(a[0],b[0])))


class QuestRoute:
    def __init__(self,log):
        self.log=log

    def check(self,frame,point,refresh):
        # 每次回关只跟随当前唯一标记。刷新会重新检查 BBC、页面与标记唯一性。
        previous=sample(frame,point)
        for attempt in range(8):
            frame,point=refresh()
            current=sample(frame,point)
            if same_marker(previous,current):
                self.log('已识别唯一且稳定的「上次执行」标记，自动继续。')
                return frame,point
            if attempt==0:self.log('正在等待「上次执行」标记稳定。')
            previous=current
        raise RuntimeError('「上次执行」标记未稳定或已消失，未选择关卡。请检查关卡列表。')


class NamedPoint(tuple):
    """按名称找到的关卡。不能拿它做白色标记的亮度复核。"""


_DUEL = '冠位钻研战〔狂战士〕'
_DUEL_LEVELS = ('i', 'ii', 'iii')

_GRAND_CLASSES = dict(saber='剑士', archer='弓兵', lancer='枪兵', rider='骑兵',
                      caster='魔术师', assassin='暗匿者', berserker='狂战士')


def grand_dialog_title(text):
    """入场框的职阶与难度。与列表窄框的 OCR 匹配分开，不把残缺的标题当成正确难度。"""
    if not isinstance(text,str):return None
    title=re.sub(r'\s+','',unicodedata.normalize('NFKC',text)).casefold()
    hit=re.fullmatch(r'冠位钻研战[〔\[]([^〕\]]+)[〕\]](i|ii|iii|iv|v|vi|vii)',title)
    if not hit:return None
    role=_GRAND_CLASSES.get(hit[1],hit[1])
    if role in _GRAND_CLASSES.values():return role,hit[2]


def card_name(text):
    if not isinstance(text,str) or len(text)>125:return ''
    text=unicodedata.normalize('NFKC',text).translate(str.maketrans('〈〉・','<>·'))
    text=re.sub(r'\s+','',text).removeprefix('每日替换')
    text=text.casefold().replace('旋涡','漩涡')
    # 规划器记录 Berserker，国服的关卡卡片显示狂战士。仅归一这组已验证的名称。
    duel=re.fullmatch(r'冠位钻研战[〔\[](?:狂战士|berserker)[〕\]](.*)',text)
    if duel:
        if duel[1] in _DUEL_LEVELS:return _DUEL+duel[1]
        # 未写难度不能匹配 OCR 丢掉级别的卡片。其余有效等级保留原有整行匹配。
        if duel[1] not in ('iv','v','vi','vii'):return ''
    text=re.sub(r'^大蛇·冰封领域(?=追忆战[α-ω]$)','大蛇·冻土',text)
    if text.endswith('追忆战'):return ''
    return text if len(text)>=2 else ''


def duel_name(text):
    """仅将实测过的戴冠战 OCR 标题转换为可与规划器比较的名称。"""
    if not isinstance(text,str) or len(text)>125:return ''
    title=card_name(re.sub(r'[｜|]\s*$','Ⅰ',text))
    return title if title.startswith(_DUEL) and title[len(_DUEL):] in _DUEL_LEVELS else ''


def locations(a):
    """从 720p 列表的情报圆钮和卡片边缘推算标题框。只找完整行。"""
    if getattr(a,'shape',None)!=(720,1280,3):return []
    roi=cv2.cvtColor(a[166:690,1110:1252],cv2.COLOR_BGR2GRAY)
    rings=cv2.HoughCircles(roi,cv2.HOUGH_GRADIENT,1,70,param1=90,param2=23,minRadius=15,maxRadius=21)
    rows=[]
    if rings is not None:
        for x,y,_ in rings[0]:
            left,top=int(x+1110)-581,int(y+166)-109
            if 534<=left<=664 and 86<=top<=566:rows.append((left,top))
    # 下方菜单会盖住圆钮。红色活动卡与每日卡还可以通过标题栏定位。
    b,g,r=cv2.split(a[:,750:1118].astype(np.int16))
    red=np.flatnonzero(((r>120)&(r-g>60)&(r-b>60)).sum(axis=1)>240)
    for band in np.split(red,np.flatnonzero(np.diff(red)>16)+1):
        if len(band)<27 or not 54<=np.ptp(band)<=75 or not 90<=band[0]<=566:continue
        y=int(band[0])
        rows=[p for p in rows if abs(p[1]-y)>9]
        rows.append((625,y))
    rows.sort(key=lambda v:v[1])
    # 两个已定位的等距行给出菜单后面第三行的位置。仍须单独核实标题与 AP。
    for (x,y),(u,v) in zip(rows,rows[1:]):
        if abs(u-x)<=4 and 184<=v-y<=191 and 2*v-y<=566 and not any(abs(t-2*v+y)<18 for _,t in rows):
            rows.append((u,2*v-y))
            break
    return sorted(rows,key=lambda v:v[1]) if len(rows)<=5 else []


def _duel_level(a,x,y):
    """在单独的级别区域数完整竖笔。遮挡、斜笔、残字均不作难度依据。"""
    mask=(a[y+14:y+43,x+342:x+461].min(axis=2)>138).astype(np.uint8)
    parts=cv2.connectedComponentsWithStats(mask)[2][1:]
    if not 1<=len(parts)<=3:return ''
    centers=[]
    for u,v,w,h,area in parts:
        if not (1<=w<=2 and 5<=v<=10 and 12<=h<=17 and area>=.8*w*h):return ''
        centers.append(u+(w-1)/2)
    centers.sort()
    if abs(np.mean(centers)-15)>2:return ''
    if any(not 3<=d<=5.5 for d in np.diff(centers)):return ''
    return _DUEL_LEVELS[len(parts)-1]


_duel_ocr=None


def _duel_cards(a,rows,read):
    """窄框保留罗马数字。OCR 会把 Ⅰ 读成全角竖线，须和独立笔画检查一致。"""
    global _duel_ocr
    # 入场弹窗遮住卡片后仍能找到底下的情报圆钮。没有有效笔画时不能点击或滚动。
    levels=[_duel_level(a,x,y) for x,y in rows]
    if not any(levels):return ()
    boxes=[(970,0,1275,64)]
    for x,y in rows:
        boxes.extend([(x+151,y+16,x+371,y+42),(x+151,y+14,x+372,y+43),
                      (x+155,y+84,x+228,y+119)])
    # 红色页眉有背景动画。只把白色标题交给 OCR；关卡名称和 AP 保留完整原图。
    # 连续复查相同文字框时避免再次启动 OCR 进程。只复用文字，不缓存点击位置。
    header_mask=(a[:64,970:1275].min(axis=2)>144).astype(np.uint8)*255
    pixels=(header_mask.tobytes(),*(a[y:b,x:r].tobytes() for x,y,r,b in boxes[1:]))
    cached=_duel_ocr
    if (cached and cached[0] is read and time.monotonic()-cached[1]<=8
            and cached[2]==pixels):
        values=cached[3]
    else:
        cached=_duel_ocr=None
        image=a.copy()
        image[:64,970:1275]=header_mask[...,None]
        values=read(image,boxes,details=True)
    if len(values)!=len(boxes):return ()
    header,scores=values[0]
    if header!='冠位戴冠战' or len(scores)!=len(header) or min(scores)<.90:return ()
    cards=[]
    for i,(x,y) in enumerate(rows):
        one,two,(ap,confidence)=values[1+3*i:4+3*i]
        titles=[]
        for text,scores in (one,two):
            if len(text)!=len(scores) or not scores:continue
            # 括号和细竖线经常是最低分，中文标题和职阶仍须逐字高置信。
            if any(q<(.90 if '\u4e00'<=c<='\u9fff' else .50) for c,q in zip(text,scores)):continue
            if title:=duel_name(text):titles.append(title)
        if len(titles)!=2 or titles[0]!=titles[1]:continue
        cost=bool(re.fullmatch(r'AP\s*40',ap.strip()) and len(confidence)==len(ap) and min(confidence)>=.80)
        cards.append((titles[0],x+307,y+70,cost and titles[0]==_DUEL+levels[i]))
    if not cached and len({c[0] for c in cards if c[3]})==len(rows):
        _duel_ocr=(read,time.monotonic(),pixels,values)
    return tuple(cards)


def scan(a,target):
    """返回本屏的关卡全名、中心和可点击证据。绝不单凭 AP 或排名判断。"""
    if not target or getattr(a,'shape',None)!=(720,1280,3):return ()
    import lantern, navigation, apguard, relaunch, diagnostics
    if not lantern.ispage(a,'main') or not (rows:=locations(a)):return ()
    if navigation.assist_page(a) or apguard.panel(a) or relaunch.battle_prompt(a):return ()
    if target.startswith(_DUEL) and target[len(_DUEL):] in _DUEL_LEVELS:
        cards=_duel_cards(a,rows,lantern.read)
    else:
        cards=_standard_cards(a,rows,target,lantern.read)
    diagnostics.detail('quest',candidates=len(rows),ocr=len(cards),
                       matched=sum(title==target and ok for title,_,_,ok in cards))
    return tuple(cards)


def _standard_cards(a,rows,target,read):
    boxes=[(1040,0,1275,66)]
    # 活动前缀让整行改成小字并延伸到推荐等级左边。仍完整保留活动名、职阶和难度。
    event_daily='每日替换' in target and '搜集种火<' in target
    for x,y in rows:
        if event_daily:
            first,second=(x+152,y+13,x+480,y+44),(x+155,y+15,x+478,y+44)
            difficulty=(x+445,y+14,x+482,y+45)
        else:
            first,second=(x+155,y+14,x+466,y+44),(x+152,y+12,x+474,y+42)
            difficulty=(x+410,y+8,x+468,y+45)
        boxes.extend([first,second,
                      (x+150,y+11,x+395,y+43),(x+155,y+84,x+228,y+119),
                      (x+150,y+80,x+244,y+120),difficulty])
    values=read(a,boxes)
    if len(values)!=len(boxes):return ()
    daily=values[0][0].strip()=='每日任务' and values[0][1]>=.88
    if ('搜集种火<' in target or '修炼场' in target or '打开宝物库之门' in target) and not daily:return ()
    cards=[]
    for i,(x,y) in enumerate(rows):
        one,two,short,ap,wide,level=values[1+6*i:7+6*i]
        names=[(card_name(t),q) for t,q in (one,two,short)]
        title=names[0][0]
        # 第三组小框只用来补强短标题，不能把被截断的长关名当命中。
        if not title or names[1][0]!=title or min(one[1],two[1])<.50:continue
        strong=max(q for text,q in names if text==title)>=.84
        if '搜集种火<' in title:
            strong=strong and level[1]>=.88 and level[0].strip()==title[-2:]
        cost=any(q>=.80 and re.fullmatch(r'AP\s*[1-9]\d?',t.strip()) for t,q in (ap,wide))
        cards.append((title,x+307,y+70,bool(cost and strong)))
    return cards


def named(cards,target):
    hits=[(x,y,valid) for title,x,y,valid in cards if title==target]
    if len(hits)==1 and hits[0][2]:return NamedPoint(hits[0][:2])


def direction(cards,target):
    """同组按实际难度排列确定滚动方向。没有规律的列表只沿已确认的滚动条搜索。"""
    if not cards or not target or any(t==target for t,*_ in cards):return 0
    for levels in (('初级','中级','上级','超级','极级'),tuple('αβγδεζηθ')):
        suffix=next((s for s in levels if target.endswith(s)),None)
        if not suffix:continue
        family=target[:-len(suffix)]
        ranks=[levels.index(t[len(family):]) for t,*_ in cards if t.startswith(family) and t[len(family):] in levels]
        if not ranks:continue
        wanted=levels.index(suffix)
        order=-1 if len(ranks)>1 and ranks[0]>ranks[-1] else 1
        if len(ranks)==1 and len(suffix)==1:return 0
        if ranks!=sorted(set(ranks),reverse=order<0):return 0
        return order if wanted>max(ranks) else -order if wanted<min(ranks) else 0
    return 0


def scrollbar(a):
    """返回列表滑块的位置。战斗、地图和单卡弹层无此滑块。"""
    strip=a[88:607,1250:1263]
    ys=np.flatnonzero((strip.min(axis=2)>195).sum(axis=1)>=9)
    groups=[g for g in np.split(ys,np.flatnonzero(np.diff(ys)>4)+1) if len(g)>24]
    if len(groups)==1 and len(groups[0])<465:return int(groups[0][0]),int(groups[0][-1])
