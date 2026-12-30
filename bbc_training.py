"""Delegate selection and confirmation to BBC 3.96. Keep the optional shared budget."""
import base64
from pathlib import Path
from zipfile import ZipFile


def _material_refs():
    # The game supplies the recommendation. Only its blank slot is needed.
    keys = ('trainAdd',)
    with ZipFile(Path(__file__).with_name('embers.npz')) as archive:
        return {k: base64.b64encode(archive.read(k+'.npy')).decode('ascii') for k in keys}


EXTENSION = '\n_bd_train_refs=' + repr(_material_refs()) + '\n' + r'''
def _bd_train_templates():
    import base64,io,numpy as np
    return {k:np.load(io.BytesIO(base64.b64decode(data)),allow_pickle=False)
            for k,data in _bd_train_refs.items()}

def _bd_train_image(screen,swap=False):
    import cv2
    if screen.ndim!=3 or screen.shape[2] not in (3,4) or screen.shape[0]*16!=screen.shape[1]*9:
        raise RuntimeError('train_resolution')
    if screen.shape[2]==4:screen=cv2.cvtColor(screen,cv2.COLOR_BGRA2BGR)
    if swap:screen=cv2.cvtColor(screen,cv2.COLOR_RGB2BGR)
    return screen.copy() if screen.shape[:2]==(720,1280) else cv2.resize(screen,(1280,720),interpolation=cv2.INTER_AREA)

def _bd_train_score(a,x,y,t,r=3):
    import cv2
    h,w=t.shape[:2]
    crop=a[y-r:y+h+r,x-r:x+w+r]
    if crop.shape[0]<h or crop.shape[1]<w:return -1.
    return cv2.minMaxLoc(cv2.matchTemplate(crop,t,cv2.TM_CCOEFF_NORMED))[1]

def _bd_train_count(a,refs):
    """Only count the trailing '+' slots for the optional shared budget.
    No template for a card face, rarity, material type or confirmation page.
    A weak empty-slot match reserves a full slot rather than granting more budget.
    """
    import cv2
    gray=cv2.cvtColor(a,cv2.COLOR_BGR2GRAY)
    plus=cv2.cvtColor(refs['trainAdd'],cv2.COLOR_BGR2GRAY)
    for i in range(19,-1,-1):
        x,y=round(433+87.5*(i%10)),235+97*(i//10)
        if _bd_train_score(gray,x-19,y-19,plus,4)<=.86:return i+1
    return 0


def _bd_train_faces(targets):
    import os,json
    from expball import CT,Template
    from PIL import Image
    folder=os.path.realpath(CT.ServantFacePath)
    with open(os.path.join(os.path.dirname(os.path.dirname(folder)),'servant_info_CH.json'),encoding='utf-8-sig') as f:
        catalog=json.load(f)
    # BBC's native selector uses name_index.png. Only look up names by SN in
    # the local CH catalog. A command cannot supply filenames or alternate IDs.
    result=[]
    for t in targets:
        matches=[(name,row) for name,row in catalog.items() if str(row.get('SN'))==str(t['id'])]
        if len(matches)!=1:raise RuntimeError('train_unknown_id')
        name,row=matches[0]
        if not name or any(x in name for x in ('/',chr(92),':')):raise RuntimeError('train_face')
        count=int(row.get('servant_face_types',0))
        if not 1<=count<=32:raise RuntimeError('train_face')
        templates=[]
        for index in range(1,count+1):
            path=os.path.realpath(os.path.join(folder,'%s_%d.png'%(name,index)))
            if os.path.dirname(path)!=folder or not os.path.isfile(path):continue
            with Image.open(path) as src:
                if max(src.size)>1024:raise RuntimeError('train_face')
                # Same dimensions, crop and detection area as TargetLabel in 3.96.
                im=src.convert('RGBA').resize((170,170),Image.ANTIALIAS).crop((35,30,160,110))
                templates.append(Template(im,targetRect=[90,260,1520,1080]))
        if not templates:raise RuntimeError('train_face')
        result.append(templates)
    return result

def _bd_train_checked_slots(a):
    # Material selector only: red clear-selection control above the white
    # decision button and turquoise frames around the already selected cards.
    import cv2,numpy as np
    hsv=cv2.cvtColor(a,cv2.COLOR_BGR2HSV)
    clear=hsv[190:242,1080:1230]
    ok=hsv[648:681,1070:1240]
    if (np.mean(((clear[:,:,0]>=166)|(clear[:,:,0]<6))&(clear[:,:,1]>105)&(clear[:,:,2]>120))<.46
            or np.mean((ok[:,:,1]<50)&(ok[:,:,2]>175))<.6):
        return None
    mask=cv2.inRange(hsv[175:,:995],(70,70,175),(96,255,255))
    slots=[]
    for x,y,w,h,area in cv2.connectedComponentsWithStats(mask)[2][1:]:
        if not (78<=w<=183 and 1.01<h/float(w)<1.19 and x>60 and y>0 and y+h<545):continue
        cell=mask[y:y+h,x:x+w]
        if min(np.mean(edge>0) for edge in (cell[:,:5],cell[:,-5:],cell[-5:]))>.52:
            slots.append((int(x+w//2),int(175+y+h//2)))
    return sorted(slots,key=lambda p:(p[1]//8,p[0]))

def _bd_train_trim(eb,train,occupied,remaining,refs):
    # Shrink the game's recommendation only. Never add materials. Re-read the
    # resulting recommendation and require an exact reduction before proceeding.
    import time
    def click(x,y):
        x,y=round(x*1.5),round(y*1.5)
        eb.touch([x-5,y-5,x+5,y+5])
    def wait_frame(read):
        deadline=time.monotonic()+9
        while time.monotonic()<deadline:
            if not train.device.running or train.page.stopping:raise RuntimeError('train_stopped')
            time.sleep(.15)
            train.device.updateScreen()
            frame=_bd_train_image(train.screen)
            value=read(frame)
            if value:return frame,value
        raise RuntimeError('train_trim_failed')
    if not 0<remaining<occupied<=20:raise RuntimeError('train_trim_failed')
    while occupied>remaining:
        i=occupied-1
        click(round(433+87.5*(i%10)),235+97*(i//10))
        _,cells=wait_frame(_bd_train_checked_slots)
        count=min(len(cells),occupied-remaining)
        for x,y in cells[:count]:
            click(x,y)
            time.sleep(.15)
        def reduced(f):
            rest=_bd_train_checked_slots(f)
            return rest is not None and len(rest)==len(cells)-count and all(
                any(abs(x-u)<=4 and abs(y-v)<=4 for u,v in cells[count:]) for x,y in rest)
        wait_frame(reduced)
        click(1155,665)
        def updated(f):
            if not train.seen(train.help):return None
            now=_bd_train_count(f,refs)
            if now==occupied-count:return now
        _,occupied=wait_frame(updated)
    return occupied

def _bd_native_training(eb,targets,stars,progress,preview,train_limit=0,record=None):
    try:
        return _bd_run_training(eb,targets,stars,progress,preview,train_limit,record)
    except RuntimeError as exc:
        code=str(exc)
        if code.startswith('train_') and len(code)<32 and code.replace('_','').isalpha():
            progress(code)
        raise

def _bd_run_training(eb,targets,stars,progress,preview,train_limit=0,record=None):
    """Use BBC 3.96's CH selector, level reader, auto-load and result loop."""
    from expball import Template,ExpBall,exist
    if (globals().get('_bd_build')!='3.96' or eb.page.server!='CH' or type(preview) is not bool
            or type(train_limit) is not int or not 0<=train_limit<=99999
            or type(targets) is not list or not 1<=len(targets)<=20
            or type(stars) not in (tuple,list) or not 1<=len(stars)<=2
            or any(type(s) is not int or s not in (4,5) for s in stars) or len(set(stars))!=len(stars)
            or any(type(t) is not dict or type(t.get('id')) is not int or t['id']<=0
                   or type(t.get('level')) is not int or not 2<=t['level']<=120 for t in targets)
            or len({t['id'] for t in targets})!=len(targets)):
        raise RuntimeError('train_setup')
    refs=_bd_train_templates()
    faces=_bd_train_faces(targets)
    completed=[]
    used=0
    class AtCap(Exception):pass
    class Budget(Exception):pass
    class NoFood(Exception):pass
    class Preview(Exception):pass

    class Face(Template):
        # BBC 3.96 expects a single Template, not an array of matching variants.
        def __init__(self,variants):
            self.variants=variants
        def findBest(self,*args,**kwargs):
            hits=[t.findBest(*args,**kwargs) for t in self.variants]
            return max((h for h in hits if h),key=lambda h:h[0],default=None)

    class Training(type(eb)):
        @property
        def touch(self):
            return self.checked
        def seen(self,t):
            return bool(exist(t,self.screen,self.device))
        def remember_level(self):
            # needLVup also carries True/False sentinels. Never report these as
            # Lv.1/0 or substitute the requested target for a missing reading.
            if not self.picked or not self.sent_count:return
            level=self.needLVup[0] if self.needLVup else None
            if type(level) is int and self.before<level<=120 and level>self.reported:
                self.reported=level
                progress('train_level_%d_%d'%(idx,level))
        def checked(self,point,*args,**kwargs):
            nonlocal used
            if not self.device.running or self.page.stopping:raise RuntimeError('train_stopped')
            # Limit breaking isn't part of the player's training request. All
            # selection, confirmation, animation and retry taps are BBC's own.
            if point is self.Tsbzl or point is self.Tskipljzl or point is self.Tgotoqhcz:
                raise AtCap()
            if kwargs.get('noTransform') and not self.picked:
                self.picked=True
                progress('train_selected')
            if point is self.Trecommend or point is self.Tlzqh:
                level=self.needLVup[0] if self.needLVup else None
                if not self.sent_count and type(level) is int and 1<=level<=120:
                    self.before=level
                self.remember_level()
                if train_limit and used>=train_limit:raise Budget()
            if point is self.Tlzqh:
                if self.pending is not None:
                    # BBC can request the same dialog again before it opens.
                    # Pass that on verbatim, without reserving another batch.
                    progress('train_reopen')
                else:
                    # Blanks are counted only for the quantity ledger. No
                    # material art, star strip or receipt is inspected here.
                    try:count=_bd_train_count(_bd_train_image(self.screen),refs)
                    except Exception:count=20
                    if not count:raise NoFood()
                    if train_limit and used+count>train_limit:
                        progress('train_trim')
                        count=_bd_train_trim(eb,self,count,train_limit-used,refs)
                    self.pending=count
                    progress('train_review')
            elif point is self.Tqhjd:
                if preview:raise Preview()
                if self.pending is not None:
                    count=self.pending
                    if train_limit and used+count>train_limit:raise Budget()
                    # Count a native confirmation exactly once, even when BBC
                    # repeats a tap or skips an animation on a delayed screen.
                    result=eb.touch(point,*args,**kwargs)
                    self.pending=None
                    used+=count
                    self.sent_count+=count
                    progress('train_used_%d'%used)
                    progress('train_confirm')
                    return result
            return eb.touch(point,*args,**kwargs)

    train=Training.__new__(Training)
    train.__dict__.update(eb.__dict__)
    train.roundCount=0
    for idx,t in enumerate(targets):
        if train_limit and used>=train_limit:
            progress('train_budget')
            return dict(completed=completed,exhausted=False,used=used,reason='budget')
        train.LVtemps=[Face(faces[idx])]
        train.LVNums=[t['level']]
        train.needLVup=[True]
        train.picked=False
        train.pending=None
        train.sent_count=train.before=train.reported=0
        progress('train_find')
        try:
            # test=True in native BBC stops at servant selection. For our proof
            # run the normal path, interrupting just before Tqhjd instead.
            ExpBall.levelupServant(train,False)
            level=train.needLVup[0] if train.needLVup else None
            if type(level) is int and level>=t['level']:
                completed.append(idx)
                progress('train_reached')
            elif train.seen([train.sbzl,train.ljzl]):
                raise AtCap()
            elif train.seen(train.feedClose):
                raise NoFood()
            elif train.sent_count:
                progress('train_next')
            else:
                # When BBC returns without upgrading, move to the next target.
                # A missing level has no effect on the rest of the queue.
                progress('train_unread_%d'%idx)
        except AtCap:
            completed.append(idx)
            progress('train_capped')
        except Budget:
            progress('train_budget')
            return dict(completed=completed,exhausted=False,used=used,reason='budget')
        except NoFood:
            progress('train_empty')
            return dict(completed=completed,exhausted=True,used=used,reason='empty')
        except Preview:
            progress('train_preview')
            return dict(completed=completed,exhausted=False,used=used,reason='preview',preview=True)
        finally:
            if train.sent_count:
                train.remember_level()
                if not train.reported:
                    # A native job can finish without a level change report.
                    # Use only its existing left-hand current-level strip. No
                    # frames are requested, and no action depends on this data.
                    if record and not preview:
                        try:
                            import base64,cv2
                            strip=_bd_train_image(train.screen)[449:501,437:594]
                            gray=cv2.cvtColor(strip,cv2.COLOR_BGR2GRAY)
                            if gray.max()-gray.min()>100:
                                record(idx,base64.b64encode(gray.tobytes()).decode('ascii'))
                        except Exception:pass
                    progress('train_unread_%d'%idx)
    return dict(completed=completed,exhausted=False,used=used,reason='completed')
'''

