"""逐个核验羁绊上限开放。点击决定之前落盘。无法确定结果的消费绝不重发。"""
import functools,json,re,subprocess,time
from pathlib import Path
import cv2
import numpy as np
import cevision, navigation, device, lantern_picker
from theme_match import foreground_match
from device import require
import local_data as pd

HERE=Path(__file__).resolve().parent
BASE=cevision.MAA
CONTROLS={}
with np.load(HERE/'lantern.npz',allow_pickle=False) as z:
    for key in z.files:
        name,x,y=key.split('_')
        CONTROLS[name]=(int(x),int(y),z[key])

def read(a,boxes,*,details=False):
    cmd=[BASE/'python/python.exe','-B','-X','utf8',HERE/'bond_ocr.py',BASE/'resource/base/model/OCR',json.dumps(boxes)]
    if details:cmd.append('--details')
    try:
        return json.loads(subprocess.check_output(cmd,input=cv2.imencode('.png',a)[1].tobytes(),
            timeout=22,stderr=subprocess.PIPE,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)))
    except Exception:
        raise RuntimeError('MaaFgo 本机文字识别不可用，未继续操作。') from None

def grade(a,name):
    x,y,t=CONTROLS[name]
    h,w=t.shape[:2]
    area=(x-7,y-7,x+w+7,y+h+7)
    score=navigation.search(a,area,t)[0]
    # 「开放」文字会周期性放大。只在原按钮区域内匹配动画，不放宽阈值。
    if name=='open' and score<=.88:
        for scale in (1.07,.94):
            variant=cv2.resize(t,None,fx=scale,fy=scale)
            score=max(score,navigation.search(a,area,variant)[0])
            if score>.88:break
    return score

def _marker(a,name):
    if grade(a,name)>.88:return True
    # 标题和确认问句透出章节底图。只匹配固定位置的字形，仍独立检查两个按钮和目标。
    if name not in ('strength','title','list','popup','question'):return False
    x,y,t=CONTROLS[name]
    h,w=t.shape[:2]
    return foreground_match(a[y:y+h,x:x+w],t)

def ispage(a,*keys):
    return all(_marker(a,n) for n in keys)

def entry(a):
    t=CONTROLS['entry'][2]
    v,x,y=navigation.search(a,(810,98,1207,614),t)
    if v<.89:return
    c=navigation.search(a,(684,y-24,814,y+80),CONTROLS['flame'][2])[0]
    if c>.87:return 980,y+27

def face_templates(sid):
    p=str(sid)[:-2]
    folder=BASE/'resource/base/image/servant_face'
    extras={'f_8002000.png','f_8002100.png'} if str(sid)=='800100' else set()
    files=[*folder.glob('f_'+p+'*.png')]+[folder/n for n in sorted(extras) if (folder/n).is_file()]
    for f in files:
        if f.name in extras or re.fullmatch('f_'+p+r'\d{3}d?\.png',f.name):
            yield cv2.resize(navigation.image(f),(112,112))[25:92,16:97]

class NotEligible(RuntimeError):
    """只表示完整名单中没有可开放的目标，不包含识别组件或页面错误。"""


class NeedBond(RuntimeError):
    def __init__(self,feed):
        self.feed=feed
        super().__init__(f"{feed['name']} 尚未在可开放名单中，请核对羁绊、排序和筛选。")


def people_page(a):
    import filters
    return ispage(a,'title','list') and (ispage(a,'list2') or filters.button(a,'sv') is not None)

def target(a,sid):
    return lantern_picker.locate(a,sid)

class WaitStopped(RuntimeError):
    # 等待耗尽时已向 DS 请求过恢复，无需在外层重复发送。
    pass

PAGE_WAIT=45

def wait(dev,test,seconds=PAGE_WAIT,*,label='梦火页面',stage='梦火页面'):
    stop=time.monotonic()+seconds
    tried=0
    while True:
        raw,a,_=dev.snap()
        if test(a):return a
        if time.monotonic()>=stop:
            if tried<3 and seconds>=4:
                import ds_recovery
                tried+=1
                try:
                    restored=ds_recovery.fallback(dev,a,stage,ready=lambda frame:test(frame[1]),
                                                cause=f'等待{label}超过 {seconds:g} 秒')
                except RuntimeError as exc:
                    # 外层 spend() 见 WaitStopped 后不会再发一轮相同的 AI 请求。
                    dev.log(f'梦火等待超时 · {label} · {seconds} 秒，辅助恢复失败 · {exc}')
                    raise WaitStopped(f'等待{label}超时，辅助恢复失败，未重复点击。{exc}') from exc
                if restored:
                    stop=time.monotonic()+12
                    continue
            hits=[k for k in ('main','menu','strength','title','list','list2','empty','open','popup','success','back')
                  if _marker(a,k)]
            dev.log(f'梦火等待超时 · {label} · {seconds} 秒，识别标记 '+('、'.join(hits) or '无'))
            if hits:
                import diagnostics
                diagnostics.recognition(a,'lantern','梦火超时')
            raise WaitStopped(f'等待{label}超过 {seconds} 秒，已暂停，未重复点击。')
        time.sleep(.38)

def press(dev,test,xy,seconds=PAGE_WAIT):
    deadline=time.monotonic()+seconds
    while True:
        wait(dev,test,max(0,deadline-time.monotonic()))
        dev.guard()
        _,b,_=dev.snap()
        if test(b):break
        require(time.monotonic()<deadline,'梦火页面持续变化，未点击。')
        time.sleep(.3)
    require(not dev.cancelled(),'已暂停。')
    dev.run('shell','input','tap',*xy)
    time.sleep(.8)

def levels(values,level):
    require([x[0].replace(' ','') for x in values]==[f'{level-1}/{level-1}',f'{level-1}/{level}']
            and min(x[1] for x in values)>.80,'开放前后的等级与计划不一致，停止。')

# CN names keyed only by stable catalog ID. No nicknames, substring matches or fuzzy text.
# The full display name can change completely between ascensions.
# Atlas Academy CN nice_servant.json, name + ascensionAdd.overWriteServantName.
CN_DISPLAY_NAMES={
    # 国服羁绊上限开放详情在少年形象下显示短名，从者币行则显示全名。
    '501900': ('诸葛孔明〔埃尔梅罗Ⅱ世〕', '诸葛孔明'),
    '400100': ('美杜莎', '歌果'),
    '400800': ('爱德华·蒂奇', '爱迪·萨奇'),
    '601100': ('荆轲', '匕见'),
    '700300': ('吕布奉先', '虎狼'),
    '600500': ('开膛手杰克', '雾都弃子'),
    '502200': ('玄奘三藏', '西行者'),
    '1000300': ('杀生院祈荒', '瞑生院祈荒'),
    '602700': ('武则天', '周照'),
    '303100': ('哪吒', '莲偶'),
    '703200': ('项羽', '重瞳'),
    '303500': ('秦良玉', '忠贞'),
    '900600': ('始皇帝', '祖政'),
    '603500': ('虞美人', '雏罂'),
    '403100': ('赤兔马', '丹驹'),
    '403200': ('司马懿〔莱妮丝〕', '莱妮丝'),
    '2300300': ('伟大的石像神', '吉娜可·加里吉利'),
    '1100700': ('织田信长', '魔王信长', '织田吉法师'),
    '604000': ('冲田·J·总司', '冲田总司'),
    '2500400': ('杨贵妃', '琰女'),
    '2300400': ('杀生院祈荒', '瞑生院祈荒'),
    '304400': ('虞美人', '雏罂'),
    '105000': ('妖精骑士高文', '巴格斯特'),
    '204300': ('妖精骑士崔斯坦', '芭万·希'),
    '304800': ('妖精骑士兰斯洛特', '梅柳齐娜'),
    '2300500': ('Archetype：Earth', '爱尔奎特·布伦史塔德'),
    '1001400': ('徐福', '方巿'),
    '505200': ('武则天', '周照'),
    '604600': ('呼延灼', '吾绰'),
    '1001500': ('格里戈里·拉斯普京', '言峰绮礼', '言峰神父'),
    '2800500': ('特拉洛克', '特诺奇蒂特兰', '维齐洛波奇特利'),
    '204800': ('杜尔伽', '迦梨'),
    '505300': ('雨之魔女梣', '救世主梣', '水妃摩根'),
    '901700': ('梅柳齐娜', '梅柳齐娜·翁蒂娜'),
    '204900': ('ＵＤＫ－巴格斯特', '巴格斯特', '妖精骑士巴格斯特'),
    '2800600': ('凯特·库·米可科尔', '芭万·希', '妖精骑士崔斯坦'),
    '405200': ('武田晴信', '武田信玄'),
    '1001700': ('响＆千键', '阿昙矶良', '天狼星'),
    '3300200': ('埃列什基伽勒', '安基埃列什基伽勒', '太空埃列什基伽勒'),
    '2300900': ('谜之代行者C.I.E.L', '教教我吧！希耶尔老师', '星之希耶尔'),
    '1101900': ('徐福', '方巿'),
    '2300600': ('ＢＢ迪拜', 'ＢＢ宇宙', '黄金ＢＢ'),
    '2800900': ('Phantasmoon', 'Space PhantasmoonＶ', 'Santasmoon'),
    '106100': ('理查一世', '狮心王理查'),
    '305700': ('比肖内', '比肖内〔乌洛波洛斯转变〕'),
    '4000100': ('Ｕ－奥尔加玛丽', '奥尔加玛丽·阿尼姆斯菲亚'),
    '705200': ('呼延灼', '吾绰'),
    '2301100': ('玉兔', '两仪式', '玉兔辉夜'),
    '306000': ('美游·艾德费尔特', '朔月美游'),
}

def normal_name(value):
    import unicodedata
    value=unicodedata.normalize('NFKC',value).casefold()
    value=re.sub(r'[‐‑‒–—−﹣]','-',value)
    return re.sub(r'[\s·・•‧\[\]【】〔〕()]','',value)

def stage_names(feed):
    names=CN_DISPLAY_NAMES.get(str(feed.get('id')),())
    if normal_name(feed['name']) not in {normal_name(v) for v in names}:return ()
    return names

def verified_name(feed,values):
    expected=normal_name(feed['name'])
    allowed={normal_name(s) for s in stage_names(feed)}
    if not allowed:
        return bool(expected and any(normal_name(v)==expected and c>=.88 for v,c in values))
    found={normal_name(v) for v,c in values if c>=.88}
    return len(values)==2 and len(found)==1 and found<=allowed and all(c>=.88 for _,c in values)

_FACE_WIDTHS=(124,140,108,96,156,88,80,170,74,184,68,63,198,58,214,54,230,50,248,46,268,42)
_SCALES=sorted(_FACE_WIDTHS)
_MATCH_MIN=.89

def _refine_portrait(area,chip,width,x,y):
    """缩图只用于定位。对原图以头像中心为锚点，补齐相邻两档之间的像素宽度。"""
    i=_SCALES.index(width)
    lo=(_SCALES[max(i-1,0)]+width)//2
    hi=(_SCALES[min(i+1,len(_SCALES)-1)]+width+1)//2
    ratio=chip.shape[0]/chip.shape[1]
    cx,cy=2*x+width/2,2*y+round(width*ratio)/2
    best=0.
    for w in sorted(range(lo,hi+1),key=lambda v:abs(width-v)):
        h=round(w*ratio)
        l,t=round(cx-w/2),round(cy-h/2)
        roi=area[max(0,t-5):t+h+5,max(0,l-5):l+w+5]
        if roi.shape[0]<h or roi.shape[1]<w:continue
        tile=cv2.resize(chip,(w,h),interpolation=cv2.INTER_LINEAR)
        score=cv2.minMaxLoc(cv2.matchTemplate(roi,tile,cv2.TM_CCOEFF_NORMED))[1]
        best=max(best,score)
        if best>=_MATCH_MIN:break
    return best

def _feature_portrait(area,chips):
    """头像和立绘裁切不同，特征点只负责估计位置、尺度，不能单独放行。"""
    if not hasattr(cv2,'SIFT_create'):return 0.
    sift=cv2.SIFT_create(contrastThreshold=.025)
    points,features=sift.detectAndCompute(cv2.cvtColor(area,cv2.COLOR_BGR2GRAY),None)
    if features is None or len(points)<8:return 0.
    best=0.
    for chip in chips:
        keys,desc=sift.detectAndCompute(cv2.cvtColor(chip,cv2.COLOR_BGR2GRAY),None)
        if desc is None or len(keys)<8:continue
        pairs=cv2.BFMatcher().knnMatch(desc,features,k=2)
        hits=[m for m,n in pairs if m.distance<.76*n.distance]
        if len({m.trainIdx for m in hits})<8:continue
        src=np.float32([keys[m.queryIdx].pt for m in hits])
        dst=np.float32([points[m.trainIdx].pt for m in hits])
        affine,mask=cv2.estimateAffinePartial2D(src,dst,ransacReprojThreshold=2.)
        if affine is None or mask.sum()<8 or mask.mean()<.65:continue
        if min(np.ptp(src[mask.ravel()>0],axis=0))<12:continue
        scale=affine[0,0]
        if not .45<scale<3.6 or abs(affine[1,0])>.04*scale:continue
        h,w=chip.shape[:2]
        x,y=affine @ np.array([w/2,h/2,1])
        if not (0<=x<area.shape[1] and 0<=y<area.shape[0]):continue
        width=min(_SCALES,key=lambda v:abs(v-w*scale))
        score=_refine_portrait(area,chip,width,round((x-width/2)/2),round((y-round(width*h/w)/2)/2))
        best=max(best,score)
        if best>=_MATCH_MIN:break
    return best

def portrait_match(a,sid):
    """只在开放页左侧立绘中匹配目标 ID 的各灵基头像，避开姓名、星级、职阶及按钮。"""
    require(str(sid).isascii() and str(sid).isdigit() and len(str(sid))>=5,'从者 ID 错误。')
    chips=list(face_templates(sid))
    require(chips,'本机图库缺少梦火目标的从者头像。')
    # 名单的头像是立绘的局部截取，缩放比例随卡面不同。先用缩图定位，再按原图复核。
    area=a[135:598,26:367]
    small=cv2.resize(area,None,fx=.5,fy=.5,interpolation=cv2.INTER_AREA)
    best=0.
    for width in _FACE_WIDTHS:
        for chip in chips:
            if chip.std()<3:continue
            height=round(width*chip.shape[0]/chip.shape[1])
            if height>area.shape[0]:continue
            thumb=cv2.resize(chip,(round(width/2),round(height/2)),interpolation=cv2.INTER_AREA)
            _,score,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(small,thumb,cv2.TM_CCOEFF_NORMED))
            if score<.80:continue
            best=max(best,_refine_portrait(area,chip,width,x,y))
            if best>=_MATCH_MIN:return best
    return max(best,_feature_portrait(area,chips))


def open_enabled(a):
    # 「开放」文字有缩放动画，只取左右两侧底色。游戏自行判断材料和量子是否足够。
    return all(np.median(a[654:683,l:r])>160 for l,r in ((1052,1083),(1192,1220)))

def detail_page(a):
    return ispage(a,'title','open','cost') and (ispage(a,'select') or not open_enabled(a))

class PortraitMismatch(RuntimeError):
    def __init__(self,score):
        self.score=score
        match=f'原图匹配 {score:.2%}，要求 {_MATCH_MIN:.0%}' if score>0 else '未定位到头像'
        super().__init__(f'开放详情的从者卡面与目标不符（{match}），未点击开放。')

def detail_values(a,feed):
    require(detail_page(a),'未识别完整的梦火开放界面。')
    score=portrait_match(a,feed['id'])
    if not score>=_MATCH_MIN:raise PortraitMismatch(score)
    return read(a,[[437,234,565,296],[892,234,1018,296]])

def inspect(a,feed):
    levels(detail_values(a,feed),feed['level'])

def same(a,b,rects):
    for l,t,r,u in rects:
        delta=cv2.absdiff(a[t:u,l:r],b[t:u,l:r])
        if delta.mean()>6 or (delta.max(axis=2)>50).mean()>.025:return False
    return True

def popup(a,b):
    require(ispage(b,'popup','question','decide','cancel') and same(a,b,[(33,153,168,533)]),
            '二次确认框或从者立绘不匹配。')

def success_page(a):
    """只看 720p 结果框内的双箭头和上下等级行，不受立绘、标题或闪光影响。"""
    if getattr(a,'shape',())!=(720,1280,3):return False
    x0,y0,arrow=CONTROLS['arrows']
    h,w=arrow.shape[:2]
    score,x,y=navigation.search(a,(x0-7,y0-7,x0+w+7,y0+h+7),arrow)
    if score<.86:return False
    # 开放前后「牵绊等级」和当前等级相同，斜线右侧的上限与菱形数量会变化。
    # 按箭头定位两行，排除可变部分，不需要 OCR 读数字。
    dx,dy=x-x0,y-y0
    upper=a[346+dy:414+dy,618+dx:755+dx]
    # 小窗缩放后两行间距可能略有偏差，在下方蓝色条内寻找相同的标签和等级。
    lower=a[507+dy:603+dy,614+dx:759+dx]
    for row in (upper,lower):
        gold=cv2.inRange(cv2.cvtColor(row[:,:68],cv2.COLOR_BGR2HSV),(13,90,105),(39,255,255))
        if cv2.countNonZero(gold)<55:return False
        if cv2.countNonZero(cv2.inRange(row[:,68:],(0,0,0),(105,105,105)))<80:return False
    return cv2.minMaxLoc(cv2.matchTemplate(lower,upper,cv2.TM_CCOEFF_NORMED))[1]>.75


def opening_animation(a):
    # 提交后只在卡片两侧出现蓝色光带时跳过。没捕获动画时直接接成功页。
    for x in (0,980):
        edge=a[60:610,x:x+300]
        light=cv2.inRange(edge,(185,155,0),(255,255,128))
        if cv2.countNonZero(light)<light.size*.03:return False
    return not ispage(a,'title') and not ispage(a,'popup')

def _people(a):
    import embers
    return people_page(a) and embers.grid(a)==7


def _prepare_people(dev):
    import embers
    embers.layout(dev,people_page,lantern_list=True)
    return wait(dev,_people,label='七列可开放从者列表')


def return_to_picker(dev,a):
    """只执行本地识别出的取消、重新选择。DS 不提供点击位置或目标。"""
    import filters
    prompt=lambda b:ispage(b,'popup','question','decide','cancel')
    if prompt(a):
        press(dev,prompt,(440,590),3)
        a=wait(dev,detail_page,3,label='取消梦火确认')
    if detail_page(a):
        press(dev,detail_page,(245,41),3)
    elif filters.sv_dialog(a):
        press(dev,filters.sv_dialog,(818,635),3)
    elif not people_page(a):
        return False
    wait(dev,people_page,5,label='重新打开梦火名单')
    return True


def assist(dev,exc,stage='梦火目标恢复',*,feed=None):
    """无页面可恢复、玩家暂停或 BBC 执行时不接管。"""
    import ds_recovery
    if (isinstance(exc,WaitStopped) or dev.cancelled() or dev.bbc_active
            or not ds_recovery.enabled()):return False
    dev.log(f'梦火异常 · {exc} · 请求 DeepSeek 判断当前画面。')
    try:
        dev.guard()
        context=None
        if stage=='梦火目标恢复' and feed:
            context={'name':feed.get('name',''),'level':feed['level']}
            if isinstance(exc,PortraitMismatch):
                context.update(score=exc.score,minimum=_MATCH_MIN)
        return ds_recovery.fallback(dev,dev.snap()[1],stage,lantern_context=context,cause=str(exc))
    except RuntimeError as err:
        dev.log(f'DeepSeek 未能恢复梦火流程 · {err}')
        return False


def choose(dev,sid,current=None):
    if current is not None and detail_page(current):
        return current
    menu=lambda a:ispage(a,'title','empty','back')
    if current is None or menu(current):
        press(dev,menu,(180,403))
    else:
        require(people_page(current),'尚未回到梦火目标名单，未点击。')
    lantern_picker.select(dev,_prepare_people(dev),sid)
    return wait(dev,detail_page,label='开放详情')


def spend(dev,f,profile,plan,*,can_supplement=False,recover_portrait=False):
    sid,level=f['id'],f['level']
    require(not pd.feed_record(profile,sid,level),'该从者本等级已开放或曾发送过请求。')
    current=None
    retried=False
    for attempt in range(3):
        try:
            chosen=choose(dev,sid,current)
            if recover_portrait:
                import ds_recovery
                if ds_recovery.enabled() and not dev.bbc_active and not dev.cancelled():
                    return spend_selected(dev,f,profile,plan,chosen,guided=True)
            return spend_selected(dev,f,profile,plan,chosen)
        except RuntimeError as exc:
            if isinstance(exc,NotEligible) and can_supplement:raise
            prior=pd.feed_record(profile,sid,level)
            if prior:
                # 即使 ADB 在「决定」后丢失响应，也只接结果页，不再调用提交。
                if prior.get('state')=='sending' and assist(dev,exc,'梦火已提交'):
                    return finish_spend(dev,f,profile,plan,skip=False)
                raise
            if isinstance(exc,PortraitMismatch) and not retried and attempt<2 and not dev.cancelled() and not dev.bbc_active:
                retried=True
                dev.guard()
                dev.log(f'梦火 · {exc} 重新读取，仍不匹配时返回名单重选一次。')
                time.sleep(.45)
                current=dev.snap()[1]
                if detail_page(current):
                    if portrait_match(current,sid)>=_MATCH_MIN:continue
                    if return_to_picker(dev,current):
                        current=dev.snap()[1]
                        continue
            if attempt>=2 or not assist(dev,exc,feed=f):raise
            recover_portrait=isinstance(exc,PortraitMismatch)
            current=dev.snap()[1]


def spend_selected(dev,f,profile,plan,chosen,*,guided=False):
    sid,level,at=f['id'],f['level'],f['afterRun']
    require(not pd.feed_record(profile,sid,level),'该从者本等级已开放或曾发送过请求。')
    inspect(chosen,f)
    dev.log(f"已核对{f['name']}的卡面和等级，准备开放至 Lv.{level}。")
    def ready(a):
        if not detail_page(a):return False
        require(open_enabled(a),'游戏中的「开放」按钮不可用，请检查梦火和量子。未提交。')
        return same(chosen,a,[(32,155,329,552),(389,223,1061,306)])
    origin=(1140,667)
    if guided:
        import ds_recovery
        dev.log('梦火卡面异常恢复 · 本地已核对目标、开放等级，DeepSeek 逐步定位按钮。')
        require(ready(chosen),'当前不可开放。')
        origin=ds_recovery.lantern_point(dev,chosen,f,'open_limit')
        require(origin,'未确认梦火开放按钮，未点击。')
        dev.log(f'DeepSeek · 核验并点击开放 {origin}，随后重读确认框。')
    press(dev,ready,origin)
    prompt=lambda a:ispage(a,'popup','question','decide','cancel')
    b=wait(dev,prompt,label='梦火确认框',stage='梦火确认框')
    popup(chosen,b)
    confirm=(841,590)
    if guided:
        confirm=ds_recovery.lantern_point(dev,b,f,'confirm_limit')
        require(confirm,'未确认梦火决定按钮，未提交。')
    dev.guard()
    _,check,_=dev.snap()
    require(prompt(check) and same(b,check,[(32,155,168,545),(304,480,949,619)]),'确认框发生变化。')
    require(not dev.cancelled(),'已暂停。')
    if guided:
        require(ds_recovery.enabled() and not dev.bbc_active and not pd.feed_record(profile,sid,level),
                '恢复已中止或已有请求，未再次提交。')
        dev.log(f'DeepSeek · 核验决定按钮 {confirm}，提交一次后仅观察结果。')
    pd.record(profile,sid,level,'sending',plan,at)
    dev.run('shell','input','tap',*confirm)
    finish_spend(dev,f,profile,plan)

def finish_spend(dev,f,profile,plan,*,skip=True):
    """提交后只跳一次动画。成功即记账，返回菜单失败也不能重复提交。"""
    sid,level,at=f['id'],f['level'],f['afterRun']
    receipt=pd.feed_record(profile,sid,level)
    require(receipt.get('state')=='sending' and receipt.get('plan')==plan
            and receipt.get('afterRun')==at,'梦火回执与本次提交不符。')
    menu=lambda a:ispage(a,'title','empty','back')
    frame=wait(dev,lambda a:success_page(a) or (skip and opening_animation(a)),65,
               label='梦火开放动画或成功页',stage='梦火已提交')
    if not success_page(frame):
        dev.guard()
        dev.run('shell','input','tap',640,360)
        dev.log('已轻点跳过梦火开放动画。')
        # 若点击时已经切到结果页，这一击会直接回到空白的开放菜单。
        frame=wait(dev,lambda a:success_page(a) or menu(a),label='开放成功页',stage='梦火已提交')
    pd.record(profile,sid,level,'done',plan,at)
    dev.log(f"{f['name']} 已开放至 Lv.{level}，已记录使用 1 个梦火。")
    if not menu(frame):
        dev.guard()
        dev.run('shell','input','tap',639,661)
        wait(dev,menu,label='返回梦火开放菜单')

def route(dev):
    press(dev,lambda a:ispage(a,'main'),(1188,651))
    press(dev,lambda a:ispage(a,'menu','menuClose'),(472,600))
    page=lambda a:ispage(a,'strength','back')
    a=wait(dev,page,label='强化菜单')
    for _ in range(5):
        if entry(a):break
        dev.guard()
        _,check,_=dev.snap()
        require(page(check),'强化菜单变化。')
        dev.run('shell','input','swipe',840,591,840,146,520)
        time.sleep(1.3)
        a=wait(dev,page)
    point=entry(a)
    if not point and assist(dev,'强化菜单未发现牵绊等级上限开放。','梦火页面'):
        a=dev.snap()[1]
        if page(a):point=entry(a)
    require(point,'强化菜单未发现牵绊等级上限开放。')
    press(dev,lambda b:page(b) and entry(b)==point,point)

def new_raid(a,quest,hint=None):
    """首局前无上次标记时，仅匹配可见的国服追忆战新卡。"""
    import unicodedata
    def norm(text):
        text=unicodedata.normalize('NFKC',text).strip().casefold()
        return re.sub(r'[\s·・.]','',text).replace('旋涡','漩涡')
    name=norm(quest.get('name',''))
    if (not re.fullmatch(r'.+追忆战[αβγδεζ]',name) or quest.get('ap')!=40
            or not ispage(a,'main') or navigation.last_quest(a,{})):return
    b,g,r=cv2.split(a.astype(np.int16))
    red=(r>152)&(r-g>85)&(r-b>91)
    rows=np.flatnonzero(red[:,480:].sum(axis=1)>280)
    hits=[]
    for group in np.split(rows,np.where(np.diff(rows)>3)[0]+1):
        if len(group)<40 or not 47<=np.ptp(group)<=84:continue
        y=int(group[0])
        if not 80<=y<=552:continue
        right=int(np.median([np.flatnonzero(red[j])[-1] for j in group[:32]]))
        if not 606<right<1260:continue
        x=right-592
        boxes=[[x,y-2,x+69,y+39],[x+130,y+80,x+244,y+120]]
        boxes.extend([x+dx,y+9,x+dx+w,y+43] for dx,w in ((128,260),(135,260),(128,325),(127,370)))
        marker,cost,*titles=read(a,boxes)
        if norm(marker[0])!='新!' or marker[1]<.68 or norm(cost[0])!='ap40' or cost[1]<.85:continue
        assisted=isinstance(hint,tuple) and abs(hint[0]-x-254)<160 and abs(hint[1]-y-48)<62
        matches=sum(norm(t)==name and conf>=.45 for t,conf in titles)
        if (any(norm(t)==name and conf>=.70 for t,conf in titles) or (assisted and matches>=2)) and not any(
                re.fullmatch(r'.+追忆战[αβγδεζ]',norm(t)) and norm(t)!=name and conf>=.65 for t,conf in titles):
            hits.append((x+254,y+48))
    require(len(hits)<=1,'检测到多张同名新关卡，未选择。')
    return hits[0] if hits else None


def first_location(dev,bundle,a):
    if not ispage(a,'main'):return
    q=bundle['quest']
    if getattr(dev,'first_raid',False) is True:return new_raid(a,q,getattr(dev,'raid_hint',None))
    point=navigation.last_quest(a,q)
    if point:return point
    if navigation.scroll_list(dev,a,q):return
    if any(f.get('afterRun')==0 for f in bundle.get('feeds',[])):
        point=new_raid(a,q)
        if point:
            dev.first_raid=True
            dev.log('首局前没有「上次执行」，已匹配新关卡名称、难度和 AP。')
            return point


def to_list(dev,bundle,step,cfg,initial):
    if initial:
        _,a,page=dev.snap()
        def returned():
            wait(dev,lambda b:first_location(dev,bundle,b),PAGE_WAIT,label='原关卡列表（上次执行或方案关卡名）',
                 stage='梦火首战回关' if any(f.get('afterRun')==0 for f in bundle.get('feeds',[])) else '梦火页面')
        if navigation.assist_page(a):
            press(dev,lambda b:navigation.assist_page(b) and ispage(b,'prev'),(86,42),PAGE_WAIT)
            returned()
            return
        if page=='confirm':
            press(dev,lambda b:device.classify(b)=='confirm' and ispage(b,'prev'),(85,41))
            press(dev,lambda b:navigation.assist_page(b) and ispage(b,'prev'),(86,42),PAGE_WAIT)
            returned()
            return
        if first_location(dev,bundle,a):return
    navigation.back_to_team(dev,bundle['quest'],step,cfg,stop_at_list=True)

def capped_level(a,member,level):
    """只读取已选中的从者及当前上限，不检查材料，也不触碰开放按钮。"""
    require(10<=level<15,'不能从开放列表核实这个目标等级。')
    levels(detail_values(a,member),level+1)


def check_caps(dev,quest,step,goals,allow_partial=False):
    """BBC 停在牵绊奖励或经验页、漏掉 MAX 时，通过可开放名单复核。此路径没有消费操作。"""
    members=[s for s in step['slots'] if s.get('id') and int(s['id']) in goals]
    require(goals and len(members)==len(goals) and all(10<=lv<=15 for lv in goals.values())
            and (allow_partial or 15 not in goals.values()) and min(goals.values())<15,
            '未捕获全部目标的满绊标记，无法从可开放名单核实，请核对结算。')
    def on_map(a):
        return ispage(a,'main') and navigation.seek_quest(dev,a,quest)
    def verify_map():
        a=wait(dev,on_map,label='原关卡列表')
        navigation.checked_card(dev,quest,a,on_map(a),main=lambda b:ispage(b,'main'))
    verify_map()
    route(dev)
    menu=lambda a:ispage(a,'title','empty','back')
    people=_people
    page=detail_page
    press(dev,menu,(180,403))
    verified=set()
    selected=False
    for member in members:
        sid=int(member['id'])
        if goals[sid]==15:continue
        if selected:
            press(dev,page,(245,41))
            selected=False
        a=_prepare_people(dev)
        try:lantern_picker.select(dev,a,sid)
        except NotEligible:
            if not allow_partial:raise
            continue
        chosen=wait(dev,page,label='牵绊详情')
        capped_level(chosen,member,goals[sid])
        selected=True
        verified.add(sid)
        dev.log(f"{member['name']} 已在游戏中核实 {goals[sid]}/{goals[sid]}，未使用梦火。")
    require(verified,'未能确认本段任何目标已满绊，未使用梦火。')
    if selected:press(dev,page,(88,41))
    else:
        press(dev,people,(84,40))
        state=wait(dev,lambda a:menu(a) or ispage(a,'strength','back'))
        if menu(state):press(dev,menu,(89,40))
    press(dev,lambda a:ispage(a,'strength','back'),(88,41))
    verify_map()
    return verified


def handle(dev,bundle,events,session):
    """强化前后都用同一套回关核验，避免把转场画面当作关卡变化。"""
    if not isinstance(getattr(dev,'ds_quest',None),dict):dev.ds_quest=bundle['quest']
    profile=session['profile']
    pending=[]
    for f in events:
        require(f.get('level') in range(11,16),'旧版梦火计划未指定等级，请重新规划。')
        prior=pd.feed_record(profile,f['id'],f['level'])
        if prior.get('state')=='done':
            dev.log(f"{f['name']} Lv.{f['level']} 已核实开放，略过。")
            continue
        require(not prior,'上一次梦火结果待核实，禁止再次使用。')
        pending.append(f)
    if not pending:return
    def location(a):
        return first_location(dev,bundle,a) if any(f.get('afterRun')==0 for f in pending) else (
            ispage(a,'main') and navigation.seek_quest(dev,a,bundle['quest']))
    def verify_list(seconds):
        a=wait(dev,location,seconds,label='原关卡列表',
               stage='梦火首战回关' if any(f.get('afterRun')==0 for f in pending) else '梦火页面')
        navigation.checked_card(dev,bundle['quest'],a,location(a),main=lambda b:ispage(b,'main'))
    verify_list(PAGE_WAIT)
    route(dev)
    for f in pending:
        can_supplement=bool(bundle.get('_catch_up') and f['afterRun'])
        try:spend(dev,f,profile,session['plan'],can_supplement=can_supplement)
        except NotEligible:
            if not can_supplement or pd.feed_record(profile,f['id'],f['level']):raise
            # 没有选中目标，也没有发起开放。只从已核对的名单关闭返回。
            press(dev,_people,(84,40))
            a=wait(dev,lambda a:ispage(a,'title','empty','back') or ispage(a,'strength','back'),label='退出可开放名单')
            if not ispage(a,'strength','back'):
                press(dev,lambda a:ispage(a,'title','empty','back'),(89,40))
            press(dev,lambda a:ispage(a,'strength','back'),(88,41))
            verify_list(PAGE_WAIT)
            raise NeedBond(f) from None
    press(dev,lambda a:ispage(a,'title','empty','back'),(89,40))
    press(dev,lambda a:ispage(a,'strength','back'),(88,41))
    verify_list(PAGE_WAIT)
    dev.log('梦火处理完成，已核对原关卡。')

