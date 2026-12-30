"""Bounded inventory operations in the local BBC companion, Python 3.6."""
# Feature bits for the digits and slash in the CH 720p "selected / total"
# counter. Cropped, thresholded and pooled to 12x16, no account screenshots.
EXTENSION=r'''
_bd_quota_bits='H4P8cOYGYG4H4H4H4H4H4H4HYGcOOcH4AfA/B/D/ffwPAPAPAPAPAPAPAPAPAPAPD4P+cHYHADAHAHAOAcB4DgHAOAcA////H4f84OwGAGAOAcD4D8AOAHAHAHwPf+P8AcAcA8B8D8DcGcMcccYc4c//AeAcAcAMf/8A4A4A4A8Af8AeAHADADADgH4Pf+H4D4P+cHYCYA4A54/+8H4H4D4DYDcHPeH8//AHAGAOAcAYA4AwBwBgDgDgDAHAHAHAH4P+cGYH4HcGOeH4P8cO4H4H4H4HeOP8H4f8cO4H4HwH4H4Pf/H3AHAHAHwOf8P4APAfAeAcB8B4B4DwHwHgPgPAeA+A8A8AB/D/H/f/5/A/A/B/B/B/B/B/B/B/B/B/H+MHYDYDADADAHAOA8BwHgOAcA8A/8//APAPAPAPA/A8A8A8DwDwDwPwPA/A/A/AH4f+cH4H4H8HeeP8P8cP4H4D4D4HePP8APAfB/D//PwPAPAPAPAPAPAPAPAPAPAPHwf8YOwGAGAOAcD4D8AOAHAHAHwPf+P8//APAOAMAcA4AwBwBwBgDgDADAHAHAHA'
_bd_quota_digits='0123456789/12/8137'

def _bd_inventory_count(image,store):
    import base64,cv2,numpy as np
    a=_bd_train_image(image)
    left,right=(486,591) if store else (799,919)
    area=a[110:148,left:right,:3].min(axis=2)
    masks=np.unpackbits(np.frombuffer(base64.b64decode(_bd_quota_bits),dtype=np.uint8)).reshape(-1,16,12)
    # The ratio changes width as the remaining storage capacity changes. Read
    # the numerator only, anchored to a complete slash, not an absolute x.
    votes=[]
    for threshold in (172,146,195):
        stats=cv2.connectedComponentsWithStats(np.uint8(area>threshold))[2]
        boxes=[(x,y,w,h) for x,y,w,h,n in sorted(stats[1:].tolist()) if h>=14]
        if not 3<=len(boxes)<=7:continue
        # Reject a clipped first digit rather than treating 21 as 1.
        mid=left+(boxes[0][0]+boxes[-1][0]+boxes[-1][2])*.5
        if abs(mid-(538 if store else 860))>5:continue
        if any(not (0<x and x+w<right-left and 5<=y<=13 and 16<=h<=26 and 3<=w<=20) for x,y,w,h in boxes):continue
        if any(not 0<=bx-ax-aw<=9 for (ax,_,aw,_),(bx,_,_,_) in zip(boxes,boxes[1:])):continue
        label=''
        for x,y,w,h in boxes[:4]:
            roi=cv2.resize(area[y:y+h,x:x+w],(12,16),interpolation=cv2.INTER_AREA)
            dist=np.mean(masks!=(roi>148),axis=(1,2))
            best=int(np.argmin(dist))
            ch=_bd_quota_digits[best]
            if dist[best]>.23:break
            if min(v for i,v in enumerate(dist) if _bd_quota_digits[i]!=ch)-dist[best]<.023:break
            if ch=='/':
                if label and w<=11 and 1<=len(boxes)-len(label)-1<=4 and (label=='0' or not label.startswith('0')):
                    votes.append(int(label))
                break
            label+=ch
    if not votes or len(set(votes))!=1:return None
    return votes[0]

class _BDQuotaPage(object):
    """An operation-local view. Never change BBC's real page or device."""
    def __init__(self,original,device):
        self._page=original
        self.device=device
    def __getattr__(self,attr):
        return getattr(self._page,attr)

class _BDInventoryLimit(object):
    """Only narrow the native drag. BBC still selects, filters, submits and exits."""
    def __init__(self,dev,store,limit,result,guard):
        self._device=dev
        self._store=store
        self._limit=limit
        self._result=result
        self._guard=guard
        self._pending=0
        self._held=False
        self._bound=0
        result['used']=0

    def __getattr__(self,attr):
        return getattr(self._device,attr)

    def __setattr__(self,key,value):
        if key.startswith('_'):object.__setattr__(self,key,value)
        else:setattr(self._device,key,value)

    def remaining(self):
        return self._limit-self._result['used']

    def swipeAlong(self,points,*args,**kw):
        dev=self._device
        if kw.get('hold') and kw.get('offset')=='locker':
            self._guard()
            if self._pending or self.remaining()<=0:raise _BDEmberStop('quota_end')
            self._held=True
            return dev.swipeAlong(points,*args,**kw)
        if not self._held:return dev.swipeAlong(points,*args,**kw)
        self._held=False
        self._guard()
        if not dev.holdPos or len(points)<2 or len(args)<3 or args[2]!='locker':
            raise _BDEmberStop('quota_gesture')
        # Keep the end within the first three full rows. In particular the
        # original sale drag would otherwise auto-scroll beyond the viewport.
        count=min(21,self.remaining())
        if self._store:
            # Native storage may have found fewer cards. Never extend its drag.
            end=points[-1]
            if isinstance(end,dict):end=end.get('pos')
            if isinstance(end,(tuple,list)) and len(end)==4:
                x,y=(end[0]+end[2])*.5,(end[1]+end[3])*.5
                index=round((y-367)/213.)*7+round((x-204)/200.)
                if 0<=index<21:count=min(count,index+1)
        if count<1:raise _BDEmberStop('quota_end')
        self._bound=count
        row,col=divmod(count-1,7)
        end=(204+200*col,367+213*row)
        if count==1:end=(213,367)
        return dev.swipeAlong([(204,367),end],.05,.2,'locker',.28,12)

    def reserve(self,eb):
        if self._pending:return
        if not 0<self._bound<=self.remaining():raise _BDEmberStop('quota_gesture')
        previous=None
        for _ in range(10):
            self._guard()
            self._device.updateScreen()
            number=_bd_inventory_count(eb.screen,self._store)
            if number is not None and 0<number<=self._bound and number==previous:
                self._pending=number
                return
            previous=number
            _bd_time.sleep(.12)
        raise _BDEmberStop('quota_count')

    def check(self):
        if not 0<self._pending<=self._bound<=self.remaining():raise _BDEmberStop('quota_unverified')

    def receipt(self):
        self.check()
        self._result['used']+=self._pending
        self._pending=self._bound=0
'''
