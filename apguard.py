"""换段回关补给。仅供已核对关卡的自动任务使用，不接管 BBC 的战斗。"""
from dataclasses import dataclass
import time
import cv2
from device import require
import bridge,supply

FRUIT={'gold':'黄金果实','silver':'白银果实','blue':'青铜果实','copper':'赤铜果实'}
STOP='请手动核对行动力，回到原关卡的助战选择页或队伍确认页后，从未结算局继续。'


def panel(a):
    if getattr(a,'shape',None)!=(720,1280,3):return ''
    from navigation import REF,search,title_hit
    def hit(key,x,y):
        t=REF[key]
        rect=(x-4,y-4,x+t.shape[1]+4,y+t.shape[0]+4)
        if key in ('recoverHeader','apAmountHeader'):
            return title_hit(a,rect,t,.9)
        score,left,top=search(a,rect,t)
        # 相关系数不随整体变暗而降低。按钮独立核对亮度，不能把灰掉的决定当成可点。
        roi=a[top:top+t.shape[0],left:left+t.shape[1]]
        return score>.9 and roi.mean()>=.80*t.mean()
    if hit('apAmountHeader',499,48):
        if hit('apAmountCancel',379,557) and hit('apAmountDecide',778,557):return 'amount'
        return 'header'
    if not hit('recoverHeader',535,37):return ''
    if hit('apCancel',380,537) and hit('apDecide',780,537):return 'confirm'
    if hit('apClose',572,591):return 'list'
    return 'header'


def _rows(a):
    # 单个消耗说明是可选定位点。多枚消耗、数字缺失或动画遮挡时仍按图标查找。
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
    # 常规苹果路径始终排除圣晶石。
    from navigation import REF
    patch=cv2.resize(a[y-40:y+95,300:450],(50,45),interpolation=cv2.INTER_AREA)
    scores=[]
    for kind in (*FRUIT,'stone'):
        ref=REF['fruit_'+kind]
        error=cv2.minMaxLoc(cv2.matchTemplate(patch,ref,cv2.TM_SQDIFF))[0]
        scores.append(((max(0.,error)/ref.size)**.5,kind))
    scores.sort()
    if scores[0][0]<26 and scores[1][0]-scores[0][0]>14:return scores[0][1]


def choices(a):
    """以可用道具图标为准。固定文字仅帮助居中，数量及 AP 不参与判断。"""
    from navigation import REF,search
    known=_rows(a)
    found={}
    def add(kind,y):
        if kind not in FRUIT:return
        previous=found.get(kind)
        require(previous is None or abs(previous-y)<55,'补给列表出现重复果实，未选择。'+STOP)
        if previous is None:found[kind]=y
    for y in known:
        kind=_icon(a,y)
        if not kind:
            # 金银果实有流光，可用亮色名称兜底。灰色禁用行不参与。
            for key,name in [('gold','apGold'),('silver','apSilver')]:
                if (a[y-12:y+12,585:645].mean()>140 and
                        search(a,(445,y-24,585,y+25),REF[name])[0]>.93):
                    kind=key
                    break
        add(kind,y)
    # 赤铜等道具在缺口较大时会显示「消耗 2/3/4 个」，旧的整行说明模板会失配。
    # 扫描左侧固定图标列，取连续匹配区间的中点，允许列表有少量滚动偏移。
    for y in range(132,478,6):
        if any(abs(y-v)<60 for v in found.values()):continue
        kind=_icon(a,y)
        if kind not in FRUIT:continue
        band=[z for z in range(y,min(y+49,478),6) if _icon(a,z)==kind]
        if len(band)>=2:add(kind,band[len(band)//2])
    return found


def _find(a,apple):
    require(apple in FRUIT,'只能选择 BBC 指定的苹果。')
    return choices(a).get(apple)


@dataclass(frozen=True)
class Submitted:
    apple: str
    count: int  # 提交次数，仅用于诊断，实际消耗数量由游戏决定。


def _same(a,b,kind):
    if panel(b)!=kind:return False
    if kind=='confirm':return True
    if kind=='amount':
        fruit=_icon(a,137)
        return fruit in FRUIT and _icon(b,137)==fruit
    return kind=='list'


def _check(dev,apple):
    require(not dev.cancelled(),'已请求暂停。')
    cfg=dev.guard()
    require(bridge.settings().get('apple_type')==apple,'BBC 补给设置发生变化，停止回关补给。')
    require(not dev.cancelled(),'已请求暂停。')
    return isinstance(cfg,dict) and cfg.get('allowOtherApple') in (1,True,'1')


def _press(dev,a,apple,kind,*action,chosen=None):
    _check(dev,apple)
    b=dev.snap()[1]
    require(_same(a,b,kind),'行动力回复窗口已变化，未继续点击。'+STOP)
    if kind=='list' and chosen:
        row=_find(b,chosen)
        require(row and abs(row+28-action[-1])<=18,'果实所在行已移动，未点击。'+STOP)
    other=_check(dev,apple)
    require(not chosen or chosen==apple or other,'BBC 已禁用其他苹果，停止补给。')
    dev.run('shell','input',*action)


def _scroll(dev,a,apple,bottom):
    y1,y2=(503,153) if bottom else (153,503)
    _press(dev,a,apple,'list','swipe',725,y1,725,y2,520)
    time.sleep(1)
    a=dev.snap()[1]
    require(panel(a)=='list','滚动后补给列表已变化。'+STOP)
    return a


class MissingApple(RuntimeError):pass

def choose(dev,a,apple,allow_other):
    # 先遍历首选所在页。在确认首选用尽后，才按游戏列表顺序寻找其他可用苹果。
    visible=choices(a)
    if apple in visible:return a,apple,visible[apple]
    lower=apple in ('blue','copper')
    if lower or allow_other or any(f in visible for f in ('blue','copper')):
        a=_scroll(dev,a,apple,lower)
        visible=choices(a)
        if apple in visible:return a,apple,visible[apple]
    if not allow_other:
        raise MissingApple(f'未找到 BBC 指定的{FRUIT[apple]}，BBC 未允许其他苹果，已暂停。'+STOP)
    if lower:
        a=_scroll(dev,a,apple,False)
        visible=choices(a)
    for page in range(2):
        if apple in visible:return a,apple,visible[apple]
        for fallback in FRUIT:
            if fallback in visible:
                dev.log(f'{FRUIT[apple]}不可用，BBC 允许其他苹果，改用{FRUIT[fallback]}。')
                return a,fallback,visible[fallback]
        if page==0:
            a=_scroll(dev,a,apple,True)
            visible=choices(a)
    raise MissingApple('未找到可用苹果，绝不使用圣晶石。'+STOP)


def replenish(dev,a,*,previous=None):
    """只确认本次点选的苹果，沿用游戏默认用量。由后续游戏画面决定是否还需要补给。"""
    apple=getattr(dev,'refill_apple',None)
    require(apple in FRUIT,'本次未能核实 BBC 果实类型。'+STOP)
    require(panel(a)=='list','未确认补给列表，不接管已有的确认框。'+STOP)
    allow_other=_check(dev,apple)
    if previous is None:dev.log(f'换段回关 AP 不足，优先使用 BBC 所选的{FRUIT[apple]}。')
    m=supply.meter(dev)
    if m and m.strategy=='direct':return supply.stone(dev,a,apple,m,previous)
    try:a,chosen,row=choose(dev,a,apple,allow_other)
    except MissingApple:
        if not m or m.strategy!='after':raise
        m.check()
        current=dev.snap()[1]
        require(panel(current)=='list' and supply.exhausted(dev,current,apple),'未确认四种苹果全部耗尽，不自动碎石。')
        return supply.stone(dev,dev.snap()[1],apple,m,previous)
    _press(dev,a,apple,'list','tap',610,row+28,chosen=chosen)
    for _ in range(14):
        time.sleep(.35)
        require(not dev.cancelled(),'已请求暂停。')
        b=dev.snap()[1]
        kind=panel(b)
        if kind=='confirm':break
        if kind=='amount' and _icon(b,137)==chosen:break
    else:raise RuntimeError('未出现所选苹果的确认框，不重复选择。'+STOP)
    _press(dev,b,apple,kind,'tap',840,582 if kind=='amount' else 564,chosen=chosen)
    if m:m.apple(b,chosen,kind=='amount')
    dev.log(f'已确认{FRUIT[chosen]}，沿用游戏默认用量，等待回关。')
    time.sleep(1.4)
    return Submitted(chosen,1 if previous is None else previous.count+1)
