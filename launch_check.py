"""出击前检查开关、茶壶授权和最终队伍。"""
import cv2
import device
import navigation
from device import require

# 1280×720 国服确认页左侧两种持有量字形，匹配完整的 0/9 或单独的 0。
_ZERO_MARKS=(
    (819,681,'000000000000000000000800001e043c0019867300186370c00c3130600c08983006064c180303631c0181b0fe00c090030030580180186c00c0067619c001e207c0000000000000000000'),
    (834,677,'000000000000000000000000001c00000019800000186000000c3000000c08000006060000030300000181800000c080000070400000186000000c70000003f00000000000000000000000'),
)


def empty_item(a):
    import numpy as np
    for x,y,bits in _ZERO_MARKS:
        ref=np.unpackbits(np.frombuffer(bytes.fromhex(bits),dtype=np.uint8))[:18*33].reshape(18,33)
        # 单个数字前不能有十位，不能把 10 识别为 0。
        if (a[y:y+18,808:x].min(2)>123).sum()>2:continue
        cut=a[y:y+18,x:x+33].min(2)
        area=16 if x==834 else 33
        diff=((cut>143)!=ref)[:,:area]
        if diff[:,:16].sum()<=6 and diff.sum()<=11:return True
    return False


def _off_nearby(a):
    region=a[645:713,840:928]
    ref=navigation.REF['off']
    _,score,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(region,ref,cv2.TM_CCOEFF_NORMED))
    return score>=.93 and cv2.absdiff(region[y:y+44,x:x+44],ref).mean()<12


def verify_launch(dev, team, *, clock):
    import gear
    if team.get('allow_items') is True and 'tea' in team:
        import diagnostics
        import teapot
        diagnostics.phase('茶壶开关')
        teapot.set_tea(dev,team['tea'],team['runs'],empty_item)
        diagnostics.phase('出击准备')
    started=clock.monotonic()
    allowed=team.get('allow_items') is True
    seen_zero=False
    stable=None
    streak=0
    previous=started
    uncertain='未能稳定核实出击道具开关或零库存。编队已通过，请核对队伍确认页右下角。若关卡没有道具按钮，请导出含截图日志。'
    for i in range(48):
        if i:clock.sleep(.18)
        _,a,k=dev.snap()
        require(k=='confirm','已离开队伍确认页，未启动 BBC。')
        if allowed:
            require(not gear.panel(a),'出击道具设置页仍未关闭。')
            if 'tea' in team:
                # 复用最终核对阵容的这一帧。其他道具轮显时不等、不点、不改。
                visible=teapot.tea_state(a)
                require(visible is None or visible is team['tea'], '出击前茶壶开关已变化，未启动 BBC。')
            else:dev.log('已允许游戏自动使用出击道具，未改变游戏开关。')
            break
        now=clock.monotonic()
        require(now-started<=12,uncertain)
        if now-previous>1.25:
            streak=0
            stable=None
        previous=now
        button=a[657:701,862:906]
        if cv2.absdiff(button,navigation.REF['off']).mean()<7:
            enabled=False
        elif (button[:,:,2].astype('int16')-button[:,:,0]>80).mean()>.23:
            if not empty_item(a):
                raise RuntimeError('游戏内出击道具已开启且未核实为零。请关闭自动使用，或在手帐中允许自动使用出击道具。')
            enabled=True
            seen_zero=True
        elif _off_nearby(a):
            enabled=False
        else:
            # 轮显动画不能计入稳定时长，也不能作为最后一帧放行。
            streak=0
            continue
        icon=a[650:676,760:796]
        if not streak or enabled!=last_enabled or cv2.absdiff(icon,anchor).mean()>=8:
            anchor=icon.copy()
            last_enabled=enabled
            since=now
            streak=1
            continue
        streak+=1
        if now-since<.30:continue
        # 两种图标都须持续稳定；只有一种时从其首个有效帧起连续观察 5 秒。
        if stable is not None and cv2.absdiff(anchor,stable).mean()>40:break
        stable=anchor
        if streak>=6 and now-since>=5:break
    else:raise RuntimeError(uncertain)
    if seen_zero:dev.log('已核实开启的出击道具持有量为 0，保留原开关。')
    require(device.roster(a,team['support'],team.get('own_only',False))==team['target_ids'],'启动前队伍发生变化。')
    dev.guard()
