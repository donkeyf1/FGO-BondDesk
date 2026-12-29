"""Generate the local 3.96 BBC servant training extension, including its small material checks."""
import base64
from pathlib import Path
from zipfile import ZipFile


def _material_refs():
    # The embedded interpreter does not have access to BondDesk's application data.
    # Use a deterministic set of public recognition crops from the shipped resource.
    keys = ('centers', 'trainGold', 'trainAdd', 'trainFive', 'tinyFour', 'tinyFourExp',
            'trainMax', 'trainPrompt', 'trainAsk', 'trainAccept', 'trainCancel')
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

def _bd_train_materials(a,refs,stars):
    # Check every occupied slot in BBC's game recommendation. An unrecognized
    # slot, a Fou, or a rarity outside the policy must never reach confirmation.
    import cv2
    score=_bd_train_score
    result=[]
    for i in range(20):
        x,y=round(433+87.5*(i%10)),235+97*(i//10)
        if score(a,x-19,y-19,refs['trainAdd'],4)>.86:continue
        # Chroma subsampling in compressed captures smears this narrow footer.
        # Require a color match plus strong luminance if the RGB match is weak.
        gold=score(a,x-41,y+34,refs['trainGold'],4)
        if gold<.79 and gold>=.60:
            gray=cv2.cvtColor(a[y+30:y+48,x-45:x+45],cv2.COLOR_BGR2GRAY)
            ref=cv2.cvtColor(refs['trainGold'],cv2.COLOR_BGR2GRAY)
            if cv2.minMaxLoc(cv2.matchTemplate(gray,ref,cv2.TM_CCOEFF_NORMED))[1]>.73:gold=.79
        if i!=len(result) or gold<.79:
            refs['lastMismatch']='slot%d_gold%d'%(i+1,int(gold*100))
            raise RuntimeError('train_material')
        def portrait(dx,dy):
            center=cv2.resize(cv2.cvtColor(a[y-22+dy:y+24+dy,x-23+dx:x+23+dx],cv2.COLOR_BGR2GRAY),
                              (16,16),interpolation=cv2.INTER_AREA)
            return [cv2.matchTemplate(center,p,cv2.TM_CCOEFF_NORMED)[0,0] for p in refs['centers']]
        sims=portrait(0,0)
        if max(sims)<.83 or abs(max(sims[:2])-max(sims[2:]))<.20:
            sims=max([sims]+[portrait(*d) for d in ((-1,0),(1,0),(0,1),(0,-1))],key=max)
        four,five=max(sims[:2]),max(sims[2:])
        f=score(a,x-7,y+21,refs['trainFive'],4)
        g=max(score(a,x,y+23,refs[k],5) for k in ('tinyFour','tinyFourExp'))
        if max(f,g)<.8:
            # The 87.5 px slot pitch places alternate star strips on half-pixels.
            def half(k):
                p=refs[k]
                return cv2.addWeighted(p[:,:-1],.5,p[:,1:],.5,0)
            f=max(f,score(a,x-7,y+21,half('trainFive'),4))
            g=max(g,max(score(a,x,y+23,half(k),5) for k in ('tinyFour','tinyFourExp')))
        if five>=.80 and five-four>=.20 and f>.73 and f>g+.1:rank=5
        elif four>=.80 and four-five>=.20 and g>.72 and g>f+.1:rank=4
        else:
            refs['lastMismatch']='slot%d_art%d_rank%d'%(i+1,int(max(five,four)*100),int(max(f,g)*100))
            raise RuntimeError('train_material')
        if rank not in stars:raise RuntimeError('train_stars')
        result.append(rank)
    return result

def _bd_train_read(screen,refs,stars):
    # The game capture backend can supply RGB or BGR. Match the fixed gold
    # strip under the first card, then apply the same order to the receipt.
    a=_bd_train_image(screen)
    b=a[:,:,::-1].copy()
    def score(f):
        return max(_bd_train_score(f,392,269,refs['trainGold'],4),
                   _bd_train_score(f,414,216,refs['trainAdd'],4))
    swap=score(b)>score(a)
    if swap:a=b
    return a,_bd_train_materials(a,refs,stars),swap

def _bd_train_receipt(a,b,n,refs):
    # Confirmation has different spacing from the recommendation screen.
    # Verify all cards and require the remainder of the visible list to be empty.
    import cv2
    if not 1<=n<=20:return False
    for k,x,y in (('trainPrompt',574,117),('trainAsk',510,518),('trainAccept',805,572),('trainCancel',411,570)):
        if _bd_train_score(b,x,y,refs[k])<=.90:return False
    contents=cv2.cvtColor(b[164:371,184:1095],cv2.COLOR_BGR2GRAY)
    mask=contents.copy()
    mask.fill(255)
    for i in range(n):
        x,y=round(433+87.5*(i%10)),235+97*(i//10)
        cx=round(640+89.5*((i%10)-(min(10,n)-1)/2))
        cy=263 if n<=10 else 222+94*(i//10)
        if _bd_train_score(b,cx-34,cy-34,a[y-34:y+34,x-34:x+34],7)<.83:return False
        mask[max(0,cy-214):cy-114,max(0,cx-232):cx-136]=0
    return cv2.countNonZero(cv2.bitwise_and(cv2.Canny(contents,90,160),mask))<400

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

def _bd_train_trim(eb,train,a,ranks,remaining,stars,refs):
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
            frame=_bd_train_image(train.screen,train.swap)
            value=read(frame)
            if value:return frame,value
        raise RuntimeError('train_trim_failed')
    if not 0<remaining<len(ranks)<=20:raise RuntimeError('train_trim_failed')
    while len(ranks)>remaining:
        i=len(ranks)-1
        click(round(433+87.5*(i%10)),235+97*(i//10))
        _,cells=wait_frame(_bd_train_checked_slots)
        count=min(len(cells),len(ranks)-remaining)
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
            try:now=_bd_train_materials(f,refs,stars)
            except RuntimeError:return None
            if len(now)==len(ranks)-count and all(now.count(s)<=ranks.count(s) for s in stars):return now
        a,ranks=wait_frame(updated)
    return a,ranks

def _bd_native_training(eb,targets,stars,progress,preview,train_limit=0):
    try:
        return _bd_run_training(eb,targets,stars,progress,preview,train_limit)
    except RuntimeError as exc:
        code=str(exc)
        if code.startswith('train_') and len(code)<32 and code.replace('_','').isalpha():
            progress(code)
        raise

def _bd_run_training(eb,targets,stars,progress,preview,train_limit=0):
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
        def checked(self,point,*args,**kwargs):
            nonlocal used
            if not self.device.running or self.page.stopping:raise RuntimeError('train_stopped')
            # breakLimit's very first tap is Tsbzl for BOTH ascension and grails.
            # Never enter that route, even if level recognition changed mid-loop.
            if point is self.Tsbzl:raise AtCap()
            if point is self.Tskipljzl or point is self.Tgotoqhcz:raise RuntimeError('train_limit')
            if point is self.Trecommend or point is self.Tlzqh:
                self.device.updateScreen()
                if self.seen([self.sbzl,self.ljzl]):raise AtCap()
                if not self.picked or not self.seen(self.help):raise RuntimeError('train_target')
                # The old local trainMax crop also matches a live 强化 button.
                # Keep BBC's own cap decision and never override a skip.
                if train_limit and used>=train_limit:raise Budget()
            if point is self.Tlzqh:
                level=self.needLVup[0]
                if type(level) is not int or not 0<level<self.LVNums[0]:
                    raise RuntimeError('train_level')
                if self.pending is not None:raise RuntimeError('train_waiting')
                # A receipt can never become permission to resend the previous action.
                if self.submitted and self.seen(self.qhjd2):raise RuntimeError('train_waiting')
                self.submitted=False
                for attempt in range(4):
                    try:
                        a,ranks,self.swap=_bd_train_read(self.screen,refs,stars)
                        break
                    except RuntimeError as exc:
                        if str(exc)!='train_material':raise
                        if attempt==3:
                            progress('train_material_'+refs.get('lastMismatch','unknown'))
                            raise
                        self.device.sleep(.2)
                        self.device.updateScreen()
                        if not self.seen(self.help):raise RuntimeError('train_target')
                if not ranks:raise NoFood()
                if train_limit and used+len(ranks)>train_limit:
                    progress('train_trim')
                    a,ranks=_bd_train_trim(eb,self,a,ranks,train_limit-used,stars,refs)
                self.pending=(a,len(ranks))
                progress('train_review')
            elif point is self.Tqhjd:
                if self.pending is None or self.submitted:raise RuntimeError('train_waiting')
                before,count=self.pending
                if train_limit and used+count>train_limit:raise RuntimeError('train_budget')
                for attempt in range(5):
                    self.device.updateScreen()
                    if self.seen(self.qhjd2) and _bd_train_receipt(before,_bd_train_image(self.screen,self.swap),count,refs):
                        break
                    self.device.sleep(.15)
                else:raise RuntimeError('train_receipt')
                if preview:raise Preview()
                self.pending=None
                self.submitted=True
                progress('train_confirm')
                result=eb.touch(point,*args,**kwargs)
                used+=count
                return result
            elif point is self.Tskipczqh:
                if not self.submitted or self.seen(self.qhjd2):raise RuntimeError('train_waiting')
            elif point is self.TfeedClose:
                if not self.seen(self.feedClose):raise RuntimeError('train_dialog')
            elif kwargs.get('noTransform'):
                if self.picked or not self.seen(self.xzdx):raise RuntimeError('train_target')
                hit=exist(self.LVtemps[0],self.screen,self.device,.85)
                scale=self.device.oOffset['scale']/self.device.sOffset['scale']
                if not hit or any(abs(v*scale-p)>1 for v,p in zip(hit[1],point)):
                    raise RuntimeError('train_target')
                self.picked=True
                progress('train_selected')
            elif not any(point is getattr(self,k,None) for k in (
                    'Tmenu','Tlvup','Tczqh','Tclose','Tx','Tfree1','Tlclose','Tgrid',
                    'TaddBase','Trecommend','Tbianhuan')):
                # Only BBC's own auto-load setup dialog uses literal rectangles.
                if not (type(point) in (tuple,list) and tuple(point) in (
                        (1165,621,1233,691),(1110,910,1410,980),(510,910,810,980))
                        and self.picked and self.seen(self.ztglsx)):
                    raise RuntimeError('train_touch')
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
        train.submitted=False
        progress('train_find')
        try:
            # test=True in native BBC stops at servant selection. For our proof
            # run the normal path, interrupting just before Tqhjd instead.
            ExpBall.levelupServant(train,False)
            level=train.needLVup[0]
            if not train.picked:raise RuntimeError('train_missing')
            if type(level) is int and level>=t['level']:
                completed.append(idx)
                progress('train_reached')
            elif train.seen([train.sbzl,train.ljzl]):
                raise AtCap()
            elif train.seen(train.feedClose) or (train.seen(train.help) and
                    not _bd_train_read(train.screen,refs,stars)[1]):
                raise NoFood()
            else:
                raise RuntimeError('train_unfinished')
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
    return dict(completed=completed,exhausted=False,used=used,reason='completed')
'''

