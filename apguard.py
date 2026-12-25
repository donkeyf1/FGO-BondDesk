"""换段回关补给。仅供已核对关卡的自动任务使用，不接管 BBC 的战斗。"""
from dataclasses import dataclass
import time
import cv2
from device import require
import bridge

FRUIT={'gold':'黄金果实','silver':'白银果实','blue':'青铜果实','copper':'赤铜果实'}
STOP='请手动核对行动力，回到原关卡的助战选择页或队伍确认页后，从未结算局继续。'


def panel(a):
    if getattr(a,'shape',None)!=(720,1280,3):return ''
    from navigation import REF,search
    def hit(key,x,y):
        t=REF[key]
        return search(a,(x-4,y-4,x+t.shape[1]+4,y+t.shape[0]+4),t)[0]>.9
    if hit('apAmountHeader',499,48):
        if hit('apAmountCancel',379,557) and hit('apAmountDecide',778,557):return 'amount'
        return 'header'
    if not hit('recoverHeader',535,37):return ''
    if hit('apCancel',380,537) and hit('apDecide',780,537):return 'confirm'
    if hit('apClose',572,591):return 'list'
    return 'header'


def _rows(a):
    # 以消耗说明为行锚，滚动后也只读取完整可见的道具名。
    from navigation import REF
    scores=cv2.matchTemplate(a[174:554,447:681],REF['apRow'],cv2.TM_CCOEFF_NORMED)
    rows=[]
    for _ in range(4):
        _,v,_,(x,y)=cv2.minMaxLoc(scores)
        if v<.84:break
        scores[max(0,y-50):y+51,:]=-1
        if 448<=447+x<=462 and 189<=174+y<=527:rows.append(174+y-48)
    return sorted(rows)


def _icon(a,y):
    # 仅比较完整行左侧的小图。圣晶石参与排除，绝不能成为选择目标。
    from navigation import REF
    patch=cv2.resize(a[y-40:y+95,300:450],(50,45),interpolation=cv2.INTER_AREA)
    scores=[]
    for kind in (*FRUIT,'stone'):
        ref=REF['fruit_'+kind]
        error=cv2.minMaxLoc(cv2.matchTemplate(patch,ref,cv2.TM_SQDIFF))[0]
        scores.append(((max(0.,error)/ref.size)**.5,kind))
    scores.sort()
    if scores[0][0]<26 and scores[1][0]-scores[0][0]>14:return scores[0][1]


def _find(a,apple):
    from navigation import REF,search
    rows=_rows(a)
    require(rows,'未识别到完整的行动力回复列表。'+STOP)
    require(apple in FRUIT,'只能选择 BBC 指定的苹果。')
    icons={y:_icon(a,y) for y in rows}
    hits=[y for y in rows if icons[y]==apple]
    require(len(hits)<=1,'补给列表出现重复果实，未选择。'+STOP)
    if hits:return hits[0]
    rows=[y for y in rows if icons[y] is None]
    if not rows:return None
    if apple in ('gold','silver'):
        tpl=REF['apGold' if apple=='gold' else 'apSilver']
        hits=[y for y in rows if search(a,(445,y-24,585,y+25),tpl)[0]>.93]
    else:
        from lantern import read
        result=read(a,[[448,y-25,585,y+19] for y in rows])
        hits=[y for y,(name,score) in zip(rows,result) if name==FRUIT[apple] and score>=.86]
    require(len(hits)<=1,'补给列表出现重复果实，未选择。'+STOP)
    return hits[0] if hits else None


@dataclass(frozen=True, eq=False)
class Submitted:
    apple: str
    count: int
    stock: object

    def enough(self, cost):
        # 固定回复量只用于阻止多点，百分比果实不猜测玩家的 AP 上限。
        return self.count * {'blue':40,'copper':10}.get(self.apple,0) >= cost


def _stock(a,row):
    # 同种果实列表右侧的持有量。仅比较图像，防止回包前重复点旧列表。
    return cv2.cvtColor(a[row-18:row+18,785:890],cv2.COLOR_BGR2GRAY)


def _stock_changed(before,after):
    # 对齐滚动产生的少量偏移。相同数字在有轻微偏移时也视为未更新。
    crop=before[3:-3,3:-3]
    _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(after,crop,cv2.TM_SQDIFF))
    h,w=crop.shape
    return (cv2.absdiff(crop,after[y:y+h,x:x+w])>70).sum()>35


def _single(a,apple):
    from navigation import REF,search
    return (_icon(a,137)==apple and search(a,(734,349,796,392),REF['apOne'])[0]>.93
            and any(search(a,(398,276,448,326),REF['apMin_'+k])[0]>.9 for k in ('copper','silver')))


def _same(a,b,kind):
    if panel(b)!=kind:return False
    # 确认框来自本次选中的果实，复查标题及两个按钮即可，不比较 AP 数字或正文。
    if kind=='confirm':return True
    if kind=='amount':
        apple=_icon(a,137)
        return apple in FRUIT and _single(a,apple) and _single(b,apple)
    diff=cv2.absdiff(a[112:568,300:973],b[112:568,300:973])
    return diff.mean()<4 and (diff.max(axis=2)>40).mean()<.004


def _check(dev,apple):
    require(not dev.cancelled(),'已请求暂停。')
    dev.guard()
    require(bridge.settings().get('apple_type')==apple,'BBC 补给设置发生变化，停止回关补给。')
    require(not dev.cancelled(),'已请求暂停。')


def _press(dev,a,apple,kind,*action):
    _check(dev,apple)
    b=dev.snap()[1]
    require(_same(a,b,kind),'行动力回复窗口已变化，未继续点击。'+STOP)
    _check(dev,apple)
    dev.run('shell','input',*action)


def replenish(dev,a,cost,previous=None):
    """仅确认本次选果后出现的弹窗。列表尚未更新时返回 None，等待游戏响应。"""
    apple=getattr(dev,'refill_apple',None)
    require(apple in FRUIT and type(cost) is int and 1<=cost<=100,
            '本次未能核实 BBC 果实类型或关卡消耗。'+STOP)
    if previous is not None:
        require(isinstance(previous,Submitted) and previous.apple==apple and not previous.enough(cost),
                '已提交补给，无法继续选择。'+STOP)
    require(panel(a)=='list','未确认补给列表，不接管已有的确认框。'+STOP)
    _check(dev,apple)
    if previous is None:dev.log(f'换段回关 AP 不足，核对 BBC 所选的{FRUIT[apple]}。')
    row=_find(a,apple)
    if not row and apple in ('copper','blue'):
        _press(dev,a,apple,'list','swipe',725,503,725,153,520)
        time.sleep(1)
        a=dev.snap()[1]
        require(panel(a)=='list','滚动后补给列表已变化。'+STOP)
        row=_find(a,apple)
    require(row,f'未找到 BBC 指定的{FRUIT[apple]}，不会改用其他道具。'+STOP)
    stock=_stock(a,row)
    if previous is not None and not _stock_changed(previous.stock,stock):
        return None
    _press(dev,a,apple,'list','tap',610,row+28)
    for _ in range(8):
        time.sleep(.35)
        require(not dev.cancelled(),'已请求暂停。')
        b=dev.snap()[1]
        kind=panel(b)
        if kind in ('confirm','amount'):break
    else:raise RuntimeError('未出现补给确认框，可能库存不足，不重复选择。'+STOP)
    if kind=='amount':
        require(_single(b,apple),'果实种类或使用数量未核实为指定果实 1 个，未确认。'+STOP)
    _press(dev,b,apple,kind,'tap',840,582 if kind=='amount' else 564)
    dev.log(f'已按 BBC 设置点击「决定」使用{FRUIT[apple]}，等待游戏返回，不重复确认。')
    time.sleep(1.4)
    return Submitted(apple,1 if previous is None else previous.count+1,stock)
