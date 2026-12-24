"""Use the current plan to identify a return card, never a specific quest ID."""
import re
import unicodedata
import cv2
import numpy as np
from device import require

def normalized(text):
    s=unicodedata.normalize('NFKC',str(text)).casefold()
    return ''.join(c for c in s if not c.isspace() and c not in '・·，、。!！「」『』【】')

def origin(point):
    x,y=point[0]-254,point[1]-43
    require(0<=x<=770 and 58<=y<=594,'关卡卡片显示不完整，请手动回到本关的队伍确认页。')
    return x,y

def signature(a,point):
    x,y=origin(point)
    # Exclude animated counts, current AP, friend details, and all other areas of the screen.
    def edge(l,t,r,b,red=False):
        roi=a[y+t:y+b,x+l:x+r]
        # AP digits switch between white and red when current stamina is low.
        grey=roi[:,:,2] if red else cv2.cvtColor(roi,cv2.COLOR_BGR2GRAY)
        return cv2.Laplacian(cv2.GaussianBlur(grey,(3,3),0),cv2.CV_32F,ksize=3)
    return edge(145,3,469,46),edge(151,71,265,114,True),edge(9,31,121,95)

def stable(ref,now):
    scores=[]
    for old,new in zip(ref,now):
        t=old[3:-3,4:-4]
        if t.std()<3:return False
        _,score,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(new,t,cv2.TM_CCOEFF_NORMED))
        if len(scores)<2:
            diff=cv2.absdiff(t,new[y:y+t.shape[0],x:x+t.shape[1]])
            # A single difficulty suffix or an AP digit can matter.
            if cv2.boxFilter((diff>80).astype(np.float32),-1,(14,14)).max()>.23:return False
        scores.append(float(score))
    return scores[0]>=.91 and scores[1]>=.83 and scores[2]>=.78

def inspect(a,point):
    # OCR reads only a crop of the game's title and AP cost. A partial name never counts.
    import lantern
    x,y=origin(point)
    card=a[y:y+117,x:x+505].copy()
    boxes=[[145,3,464,44],[142,0,465,46],[155,73,260,114],[150,71,260,115]]
    try:
        rows=lantern.read(card,boxes)
        name,confidence=max(rows[:2],key=lambda p:p[1])
        parsed=[(re.fullmatch(r'ap(\d{1,3})',normalized(n)),p) for n,p in rows[2:]]
        costs={int(hit.group(1)) for hit,p in parsed if hit and p>=.88}
        cost=costs.pop() if len(costs)==1 else None
        return name,confidence,cost
    except (RuntimeError,ValueError,IndexError,TypeError,OSError):
        return '',0,None

def sample(frame,point):
    """The white part of the 61x23 last-played marker fades with the menu.
    Normalized template correlation alone can find it even on a nearly black screen.
    """
    if point is None:return None
    x,y=origin(point)
    marker=frame[y:y+23,x:x+61]
    light=float(np.percentile(cv2.cvtColor(marker,cv2.COLOR_BGR2GRAY),85))
    if light<190:return None
    sig=signature(frame,point)
    if any(part.std()<3 for part in sig):return None
    return point,light,sig

def same_marker(a,b):
    return bool(a and b and a[0]==b[0] and abs(a[1]-b[1])<=12)

def settled(a,b):
    return same_marker(a,b) and stable(a[2],b[2])

class QuestRoute:
    """Only one approved quest per run. No thumbnails or identifying images written to disk."""
    def __init__(self,bundle,log):
        self.quest=bundle['quest']
        self.ambiguous=bundle.get('_ambiguous',True)
        self.ask=bundle.get('_confirm')
        self.alias=bundle.get('_alias','')
        self.ref=None
        self.log=log
    def _identify(self,a,point,changed):
        planned=self.alias or self.quest.get('name','')
        cost=self.quest.get('ap')
        read,confidence,ap=inspect(a,point)
        if ap is not None and cost is not None and ap!=cost:
            raise RuntimeError(f'关卡卡片显示 {ap} AP，方案为 {cost} AP。请核对关卡或活动减半设置。')
        matched=bool(self.quest.get('id') and planned and not self.ambiguous and confidence>=.88
                     and normalized(planned)==normalized(read) and cost and ap==cost)
        if changed or not matched:
            require(callable(self.ask),'未能唯一核对本关，请手动返回队伍确认页后继续。')
            x,y=origin(point)
            card=a[y-4:y+118,x-1 if x>0 else 0:min(x+588,1280)]
            reason='同名关卡需要核对' if self.ambiguous and self.quest.get('id') else (
                   '请核对自定义关卡' if not self.quest.get('id') else '未能自动核实完整关卡名称和 AP')
            if changed:
                reason='已多次复核「上次执行」，卡片仍与之前不同。请核对关卡全名、难度和 AP。'
            self.ask(self.quest,reason,card.copy())
            self.log('已由玩家确认本次关卡卡片。')
        else:
            self.log('已核对关卡名称和 AP。')

    def check(self,frame,point,refresh):
        """Return a freshly verified frame and tap position. Never store a transitioning card."""
        previous=sample(frame,point)
        matching=bool(previous and self.ref is not None and stable(self.ref,previous[2]))
        streak=visible=0
        review=False
        for attempt in range(8):
            frame,point=refresh()
            current=sample(frame,point)
            visible=visible+1 if same_marker(previous,current) else 0
            pair=settled(previous,current)
            streak=streak+1 if pair else 0
            same=bool(current and self.ref is not None and stable(self.ref,current[2]))
            if pair and same and matching:
                if attempt:self.log('关卡画面已稳定，已复核原关卡。')
                return frame,point
            if self.ref is None and streak>=2:
                break
            if self.ref is not None and streak>=3 and not same and not matching:
                review=True
                break
            if attempt==0:self.log('已定位「上次执行」，正在等待画面稳定并复核关卡。')
            previous,matching=current,same
        else:
            require(visible>=2,'关卡画面未稳定或「上次执行」标记消失，尚未选择关卡。请核对当前页面。')
            review=True

        self._identify(frame,point,review)
        # OCR and the player dialog can take time. Reacquire the marker after
        # either path. Approval applies only to the card that was displayed.
        for _ in range(5):
            frame,point=refresh()
            fresh=sample(frame,point)
            if settled(current,fresh):
                self.ref=current[2]
                return frame,point
        raise RuntimeError('核对后关卡画面或位置再次变化，未选择关卡。请返回原关卡再继续。')

