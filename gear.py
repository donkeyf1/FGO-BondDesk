"""国服确认页。御主服以本地 BBC 的 SN 和男女图标为准，道具只操作茶壶。"""
import json
import time
from pathlib import Path

import cv2
import numpy as np

import deskcfg
from device import require
from theme_match import foreground_match

with np.load(Path(__file__).with_name('gear.npz'),allow_pickle=False) as archive:
    REF=dict(archive)


def match(a,x,y,key,limit=13):
    t=REF[key]
    crop=a[y:y+t.shape[0],x:x+t.shape[1]]
    if crop.shape!=t.shape:return False
    if cv2.absdiff(crop,t).mean()<limit:return True
    return key in ('header','title','skill') and foreground_match(crop,t)


def selector(a):
    return match(a,1044,3,'header',22) and match(a,78,18,'close') and match(a,562,324,'skill',18)


def panel(a):
    return match(a,485,102,'title',18) and match(a,575,540,'done')


def resources(sn):
    root=deskcfg.path('bbc')
    try:
        meta=json.loads((root/'master_info.json').read_text(encoding='utf-8-sig'))
        names=[n for n,v in meta.items() if type(sn) is int and v.get('SN')==sn and Path(n).name==n]
        require(len(names)==1,f'未识别 BBC 御主服编号 {sn}，请核对脚本或关闭自动切换。')
        name=names[0]
        icons=[cv2.imdecode(np.fromfile(root/'assets'/'masterequip'/f'{name}_{i}.png',np.uint8),-1)
               for i in (0,1)]
        require(all(t is not None and t.ndim==3 and t.shape[2]==4 and (t[:,:,3]>200).sum()>300
                    for t in icons),'BBC 御主服图标损坏，请检查资源。')
        return name,icons
    except (OSError,ValueError,AttributeError,cv2.error) as e:
        raise RuntimeError('无法读取当前 BBC 的御主服资料，请检查资源或关闭自动切换。') from e


def score(area,icons,scale):
    best=(999,None)
    for t in icons:
        h,w=t.shape[:2]
        # 确认页小图标按宽、高分别取整，决战服实测是 37×53 而非 36×53。
        for offset,dw in ([(0,0)] if scale==1 else
                          [(dy,dx) for dy in (0,-1,1,-2,2) for dx in ((0,-1,1) if scale==.37 else (0,))]):
            height=round(h*scale)+offset
            width=round(w*height/h)+dw
            visible=int(height*.66) if scale==.5 else height
            if visible>area.shape[0] or width>area.shape[1]:continue
            tmp=t if scale==1 else cv2.resize(t,(width,height),interpolation=cv2.INTER_AREA)
            if scale==.5: # 缩略栏未选中的服装半亮，下方有等级文字
                tmp=tmp[:visible].copy()
                tmp[:,:,:3]//=2
            mask=(tmp[:,:,3]>200).astype(np.uint8)
            count=int(mask.sum())
            if count<100:continue
            dist=cv2.matchTemplate(area,tmp[:,:,:3],cv2.TM_SQDIFF,mask=mask)
            low,_,(x,_),_=cv2.minMaxLoc(dist)
            rms=(max(0,low)/(count*3))**.5
            if rms<best[0]:best=rms,x+width//2
    return best


def preview(a,icons):
    return score(a[156:317,585:758],icons,1)[0]


def equipped(a,icons):
    return score(a[647:712,20:93],icons,.37)[0]


def on_team(frame):
    return frame[2]=='confirm' and not panel(frame[1]) and not selector(frame[1])


def tap(dev,point,valid,delay=.55):
    dev.guard()
    require(valid(dev.peek()) and not dev.cancelled(),'操作前页面或开关变化，已停止。')
    dev.run('shell','input','tap',*point)
    time.sleep(delay)


def wait_selector(dev,*,previous=None,icons=None,seconds=10):
    """打开、滚动或选中后只重取截图，不重复点击。"""
    deadline=time.monotonic()+seconds
    last=None
    samples=0
    attempts=0
    while True:
        require(not dev.cancelled(),'已请求暂停。')
        a=dev.peek()[1]
        samples+=1
        if selector(a):
            strip=a[614:666,552:1210]
            moved=previous is None or cv2.absdiff(strip,previous).mean()>3
            ready=icons is None or preview(a,icons)<24
            if moved and ready and last is not None and cv2.absdiff(last,strip).mean()<3:
                if samples>3:dev.log(f'御主装备页已稳定，共核对 {samples} 帧。')
                return a
            last=strip.copy() if moved and ready else None
        else:
            last=None
        if time.monotonic()>=deadline:
            reason='目标御主服预览' if icons is not None else ('服装列表滚动' if previous is not None else '御主装备页')
            import ds_recovery
            if attempts<3 and ds_recovery.fallback(dev,a,reason):
                attempts+=1
                deadline=time.monotonic()+10
                continue
            if selector(a):
                import diagnostics
                diagnostics.recognition(a,'master','御主服核验超时')
            raise RuntimeError(f'{reason}超过 {seconds} 秒未稳定，已检查 {samples} 帧，未重复点击。')
        time.sleep(.16)


def master(dev,cfg):
    name,icons=resources(cfg.get('master_equip'))
    cur=dev.wait(('confirm',))
    require(on_team(cur),'请先关闭出击道具窗口，返回队伍确认页。')
    if equipped(cur[1],icons)<26:
        dev.log('已核对御主服 · '+name)
        return
    dev.log('正在核对并切换御主服 · '+name)
    tap(dev,(115,677),on_team,.8)
    choose_master(dev,name,icons)


# 720p 下服装轮播有七个完整格，两侧另有半格。只比对衣服主体，不把等级数字和动态背景当作翻页依据。
_CENTERS=tuple(range(642,1123,80))


def _row(a):
    return tuple(a[621:664,x-18:x+18].copy() for x in _CENTERS)


def _same_icon(a,b):
    if a.shape!=b.shape or max(cv2.meanStdDev(a)[1].ravel())<5:return False
    # 惯性停止后轮播可能停在相邻的 1–2 像素。只在服装主体内做双向对齐，
    # 不把边缘露出的背景、描边或等级数字当作一件新衣服。
    if cv2.absdiff(a,b).mean()<9 and cv2.matchTemplate(a,b,cv2.TM_CCOEFF_NORMED)[0,0]>.89:return True
    for origin,target in ((a,b),(b,a)):
        body=origin[3:-3,4:-4]
        if not body.size:return False
        _,corr,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(target,body,cv2.TM_CCOEFF_NORMED))
        if corr<.89 or abs(x-4)>2 or abs(y-3)>1:return False
        if cv2.absdiff(body,target[y:y+body.shape[0],x:x+body.shape[1]]).mean()>9:return False
    return True


def _advance(before,after):
    """仅唯一、连续的重叠才确认移动格数，防止滑动惯性越过未检查的服装。"""
    shifts=[n for n in range(len(before)) if all(_same_icon(x,y) for x,y in zip(before[n:],after))]
    return shifts[0] if len(shifts)==1 else None


def _target_x(a,icons):
    distance,center=score(a[605:669,602:1162],icons,.5)
    if center is None or distance>=13:return None
    x=602+center
    return x if min(abs(x-c) for c in _CENTERS)<=8 else None


def _same_page(a,b):
    return selector(b) and (cv2.absdiff(a[614:666,552:1210],b[614:666,552:1210]).mean()<4 or
                            _advance(_row(a),_row(b))==0)


def _select_visible(dev,a,icons):
    if preview(a,icons)<24:return a
    x=_target_x(a,icons)
    if x is None:return None
    def still_target(frame):
        if not _same_page(a,frame[1]):return False
        live=_target_x(frame[1],icons)
        return live is not None and abs(live-x)<=2
    tap(dev,(x,649),still_target)
    return wait_selector(dev,icons=icons)


def _slide(dev,a):
    dev.guard()
    require(_same_page(a,dev.peek()[1]) and not dev.cancelled(),'御主服列表已变化，未滑动。')
    dev.run('shell','input','swipe',1060,646,850,646,620)
    time.sleep(.48)
    # 起点和终点都在缩略栏内。无位移也是有效结果，交给单步回查，避免等待滚动超时。
    return wait_selector(dev)


def _walk(dev,a,icons,left):
    # 惯性过大时先逆向补查；若列表不会回绕，到达边界后改向一次。
    for direction in (left,not left):
        origin=_row(a)
        for _ in range(34):
            tap(dev,(530 if direction else 1233,650),lambda f:_same_page(a,f[1]),.35)
            b=wait_selector(dev)
            if _same_page(a,b):break
            a=b
            hit=_select_visible(dev,a,icons)
            if hit is not None:return hit
            if _advance(origin,_row(a))==0:return a
        else:break
    return a


def _find_master(dev,a,icons):
    first=_row(a)
    for page in range(9):
        hit=_select_visible(dev,a,icons)
        if hit is not None:return hit
        b=_slide(dev,a)
        current=_row(b)
        moved=_advance(_row(a),current)
        if moved is None:
            # 模拟器偶尔连续返回同一张惯性动画中间帧。先同屏复读，不能补滑第二次。
            time.sleep(.32)
            b=wait_selector(dev)
            current=_row(b)
            moved=_advance(_row(a),current)
        if not moved:
            dev.log('御主服整排滑动未确认重叠，改用单步逐格核对。')
            hit=_select_visible(dev,b,icons)
            return hit if hit is not None else _walk(dev,b,icons,left=moved is None)
        dev.log(f'御主服整排识别 · 第 {page+2} 屏，移动 {moved} 件，重叠 {len(first)-moved} 件。')
        # 已检查过的首两件再次成对进入新区域，且中间每次翻动都有重叠，才可认定遍历完整。
        if any(_same_icon(first[0],current[i]) and _same_icon(first[1],current[i+1])
               for i in range(len(first)-moved-1,len(first)-1)):
            hit=_select_visible(dev,b,icons)
            return hit if hit is not None else b
        a=b
    hit=_select_visible(dev,a,icons)
    return hit if hit is not None else _walk(dev,a,icons,left=False)


def choose_master(dev,name,icons):
    a=wait_selector(dev)
    if preview(a,icons)>=24:a=_find_master(dev,a,icons)
    require(selector(a) and preview(a,icons)<24,'没有核实目标御主服「'+name+'」，保留预览，请检查是否持有。')
    tap(dev,(90,40),lambda f:selector(f[1]) and preview(f[1],icons)<24,1.2)
    final=dev.wait(('confirm',),10)
    # 已在装备页按目标服装的大图复核两次。确认页的缩略图只用于下次跳过重复选择。
    require(on_team(final),'选择御主服后未返回队伍确认页，请检查游戏弹窗。')
    dev.log('已选中御主服 · '+name+'，已返回队伍确认页。')


def tea_switch(a):
    """定位道具设置中唯一的茶壶，不依赖道具个数或次序。"""
    if not panel(a):return None
    m=cv2.matchTemplate(a[278:497,285:990],REF['pot'],cv2.TM_CCOEFF_NORMED)
    _,s,_,(x,y)=cv2.minMaxLoc(m)
    if s<.93:return None
    m[max(0,y-12):y+13,max(0,x-19):x+20]=0
    if m.max()>.90:return None
    x+=285+127
    y+=278+28
    for state,key in ((False,'off'),(True,'on')):
        if match(a,x-22,y-22,key,18):return (x,y),state
    return None


def tea_state(a):
    import navigation
    if not match(a,760,650,'tea',10):return None
    button=a[657:701,862:906]
    if cv2.absdiff(button,navigation.REF['off']).mean()<8:return False
    if (button[:,:,2].astype('int16')-button[:,:,0]>80).mean()>.23:return True
    return None


def tea_frame(dev):
    deadline=time.monotonic()+8
    last=None
    while time.monotonic()<deadline:
        frame=dev.peek()
        require(on_team(frame),'出击道具核验时离开队伍确认页，未点击。')
        a=frame[1]
        state=tea_state(a)
        if state is not None and state is last:return a,state
        last=state
        time.sleep(.14)
    return None,None


def stock(a,runs,empty):
    require(not empty(a),'本段需要茶壶，当前持有 0 个，未启动 BBC。')
    import lantern
    reads=lantern.read(a,[(808,676,853,696),(810,675,853,697)])
    nums=[int(t) for t,c in reads if t.isdecimal() and len(t)<=3 and c>=.87]
    require(nums and len(set(nums))==1,'无法核实茶壶库存，请检查游戏持有数。')
    require(nums[0]>=runs,f'本段需要 {runs} 个茶壶，当前持有 {nums[0]} 个，未启动 BBC。')
    return nums[0]


def set_tea(dev,want,runs,empty):
    a,state=tea_frame(dev)
    if state is None:
        require(not want,'本段需要茶壶，但未找到可用的茶壶开关。')
        dev.log('未看到茶壶开关，保留其他出击道具设置。')
        return
    if want:dev.log(f'本段预计使用 {runs} 个茶壶，已核对库存 {stock(a,runs,empty)} 个。')
    if state!=want:_switch_tea(dev,state,want)
    dev.log('茶壶已核对 · '+('开' if want else '关')+'，其他道具沿用游戏设置。')


def _switch_tea(dev,state,want):
    # 单一道具直接切换，多种道具弹出菜单。动画期间不对轮播区重发点击。
    # BBC 空闲检查和库存 OCR 可能跨过一轮图标，先重取稳定的茶壶帧。
    dev.guard()
    _,live=tea_frame(dev)
    require(live is state and not dev.cancelled(),'茶壶状态已改变，未点击。')
    dev.run('shell','input','tap',884,679)
    time.sleep(.85)
    frame=dev.snap()
    if panel(frame[1]):
        loc=tea_switch(frame[1])
        require(loc is not None and loc[1]==state,'未核实独立茶壶开关，未调整其他道具。')
        point=loc[0]
        tap(dev,point,lambda f:tea_switch(f[1])==loc)
        tap(dev,(640,564),lambda f:tea_switch(f[1])==(point,want),.84)
    else:
        require(on_team(frame),'未识别出击道具设置页，不重复操作。')
    _,after=tea_frame(dev)
    require(after is want,'未核实茶壶开关切换结果，不重复点击。')
