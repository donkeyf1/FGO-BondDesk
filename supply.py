"""按次授权补给，按方案累计用量。历史记录不包含授权或碎石额度。"""
import re,time
from device import require

def policy(raw,mode):
    if raw is None:return None
    require(mode=='auto' and type(raw)==dict and raw.get('strategy') in ('direct','after')
            and type(raw.get('limit')) is int and 1<=raw['limit']<=9999,'请设置本次碎石方式和 1 至 9999 的整数上限。')
    return dict(strategy=raw['strategy'],limit=raw['limit'])

def read(a,boxes):
    import lantern
    return [re.sub(r'\s','',s) if score>=.91 else '' for s,score in lantern.read(a,boxes)]

def ap(text):
    m=re.fullmatch(r'(?:行动力)?(\d{1,3})/(\d{1,3})',text)
    if m and 0<int(m[1])<=2*int(m[2]):return int(m[1])
    return 0

def proof(a):
    # 带不可撤销提示的国服窗口向上移动了道具及 AP 行。两种布局独立读取。
    for boxes in ([[512,136,768,177],[507,132,772,179],[691,323,859,365]],
                  [[476,193,805,234],[462,190,820,238],[701,385,876,436]]):
        name,alt,after=read(a,boxes)
        labels=[s for s in (name,alt) if s]
        require(not any('果实' in s for s in labels),'补给道具显示为果实，未确认圣晶石。')
        if any('圣晶石' in s for s in labels):
            require(all(re.fullmatch('消耗1个?圣晶石',s) for s in labels),'未确认消耗 1 个圣晶石，不执行。')
            return ap(after)
    raise RuntimeError('未确认消耗 1 个圣晶石，不执行。')

def empty(a):
    rows=[102,249,396,130,277,424]
    boxes=[]
    for y in rows:
        boxes.extend([[446,y+10,613,y+56],[846,y+10,984,y+56]])
    texts=read(a,boxes)
    return {name for name,count in zip(texts[::2],texts[1::2]) if re.fullmatch('0个持有',count)}

class Meter:
    def __init__(self,opt,ack,cost):
        require(not opt or (type(ack)==int and ack==opt['limit']),'本次碎石尚未二次确认。')
        self.strategy=opt['strategy'] if opt else ''
        self.limit=opt['limit'] if opt else 0
        self.cost=cost if type(cost)==int and cost>0 else 0
        self.used=self.available=0
        self.fruit=dict(gold=0,silver=0,blue=0,copper=0)
        self.unknown=0
        self.pending=None
        self.frame=None

        self.estimate=None
        self.previous={}
        self.save=None
        self.covered=False
        self.changed=False

    def start_estimate(self,maximum,start,*,previous=None,save=None):
        self.previous=previous if isinstance(previous,dict) else {}
        self.save=save
        # 前次中断的补给没有确认结果，不移交授权，也不将其算作已用道具。
        self.covered=bool(self.previous.get('covered') or self.previous.get('pending'))
        if not (self.cost and type(maximum)==int and 1<=maximum<=999 and
                type(start)==int and 0<=start<=9999):return
        self.maximum=maximum
        self.start=self.balance=start
        # 续跑保留上次剩余 AP。玩家重新输入的当前 AP 优先，不估算离线期间的回复。
        prior=self.previous
        if (prior.get('maximum')==maximum and start in (0,prior.get('start'))
                and type(prior.get('balance'))==int and prior['balance']>=0):
            self.balance=prior['balance']
        self.began=time.monotonic()
        self.minutes_ap=0
        self.estimate=dict.fromkeys(self.fruit,0)

    def _value(self,kind):
        return dict(gold=self.maximum,silver=(self.maximum+1)//2,blue=40,copper=10)[kind]

    def settled(self,kind):
        if self.estimate is None:
            self.covered=False
            self._changed()
            return
        natural=int((time.monotonic()-self.began)//300)
        self.balance+=natural-self.minutes_ap-self.cost
        self.minutes_ap=natural
        if self.balance<0 and self.strategy!='direct' and kind in self.estimate and not self.covered:
            value=self._value(kind)
            count=(-self.balance+value-1)//value
            self.balance+=count*value
            self.estimate[kind]+=count
        self.balance=max(0,self.balance)
        self.covered=False
        self._changed()

    def totals(self):
        """每次从启动前的基数计算，重复写同一快照不会重复扣除。"""
        old=self.previous
        actual=old.get('observed',{} if old.get('estimated') else old.get('fruit',{}))
        forecast=old.get('projected',old.get('fruit',{}) if old.get('estimated') else {})
        observed={k:actual.get(k,0)+n for k,n in self.fruit.items()}
        projected={k:forecast.get(k,0)+n for k,n in (self.estimate or dict.fromkeys(self.fruit,0)).items()}
        fruit={k:observed[k]+projected[k] for k in observed}
        data=dict(fruit=fruit,observed=observed,projected=projected,estimated=any(projected.values()),
                  stones=old.get('stones',0)+self.used,
                  unknown=old.get('unknown',0)+self.unknown+int(bool(old.get('pending'))),
                  pending=self.pending[0] if self.pending else '',covered=self.covered)
        if self.estimate is not None:
            data.update(maximum=self.maximum,start=self.start,balance=self.balance)
        return data

    def _changed(self):
        self.changed=True
        self.flush()

    def flush(self):
        if self.save and self.changed:
            self.save(self.totals())
            self.changed=False

    def stats(self):
        combined={k:self.fruit[k]+n for k,n in self.estimate.items()} if self.estimate is not None else None
        return dict(limit=self.limit,stones=self.used,fruit=self.fruit.copy(),estimate=combined,unknown=self.unknown,
                    pending=self.pending[0] if self.pending else '')

    def map(self,a):
        if self.limit:
            try:self.available=ap(read(a,[[165,655,313,694]])[0])
            except Exception:self.available=0

    def batch(self,n):
        if not self.limit:return n
        size=min(n,max(1,self.available//self.cost if self.cost else 1))
        self.available=0
        return size

    def check(self):
        require(self.pending is None,'上次补给结果待核实，不重复提交。')
        require(self.used<self.limit,'本次碎石已达上限，未使用更多圣晶石。')

    def reserve(self,after):
        self.check()
        self.pending=('stone',1)
        self.available=after
        self._changed()

    def apple(self,a,kind,amount=False):
        import apguard
        n=0
        try:
            name,qty,after=read(a,[[476,193,805,234],[410,350,865,414],[701,385,876,436]])
            if not kind:kind=next((k for k,v in apguard.FRUIT.items() if v in name),None)
            m=re.search(r'消耗(?:数)?[：:]?(\d{1,2})个',qty if amount else name)
            if m:n=int(m[1])
            if not amount:self.available=ap(after)
        except Exception:pass
        if kind in ('gold','silver'):n=1
        self.pending=(kind or 'unknown',n)
        self._changed()

    def finish(self):
        if not self.pending:return
        k,n=self.pending
        if k=='stone':
            self.used+=1
            if self.estimate is not None:self.balance+=self.maximum
        elif k in self.fruit and n:
            self.fruit[k]+=n
            if self.estimate is not None:self.balance+=n*self._value(k)
        else:self.unknown+=1
        # 当局已有补给记录，即使是备用果实或数量不清，也不要再按首选苹果补一遍估值。
        self.covered=True
        self.pending=None
        self._changed()

    def observe(self,a,k):
        import apguard
        if k=='ap':
            panel=apguard.panel(a)
            if panel in ('amount','confirm'):self.frame=(a,panel=='amount')
        elif self.frame is not None and k in ('battle','fight','support','confirm','loot','bond','victory'):
            frame,amount=self.frame
            self.frame=None
            if self.pending is None:
                self.apple(frame,apguard._icon(frame,137) if amount else None,amount)
                self.finish()

def meter(dev):
    obj=getattr(dev,'supply',None)
    return obj if isinstance(obj,Meter) else None

def stone_preview(dev,a,apple):
    # 仅打开并复核游戏确认框。预算预留和确认点击仅属于正式补给流程。
    import apguard as g,time
    def row(frame):
        return next((y for y in range(132,478,6) if g._icon(frame,y)=='stone'),None)
    a=g._scroll(dev,a,apple,False)
    y=row(a)
    require(y,'未找到可用圣晶石。')
    g._check(dev,apple)
    b=dev.snap()[1]
    require(g.panel(b)=='list' and row(b)==y,'圣晶石位置变化，未选择。')
    dev.run('shell','input','tap',610,y+28)
    for _ in range(14):
        time.sleep(.35)
        b=dev.snap()[1]
        if g.panel(b)=='confirm':break
    else:raise RuntimeError('未出现圣晶石确认框。')
    after=proof(b)
    g._check(dev,apple)
    b=dev.snap()[1]
    require(g.panel(b)=='confirm','补给画面已变化。')
    after=proof(b)
    g._check(dev,apple)
    return after

def stone(dev,a,apple,m,previous):
    import apguard as g,time
    m.check()
    after=stone_preview(dev,a,apple)
    m.reserve(after)
    dev.run('shell','input','tap',840,564)
    dev.log(f'已提交圣晶石补给 {m.used+1}/{m.limit}，等待回关。')
    time.sleep(1.4)
    return g.Submitted('stone',1 if previous is None else previous.count+1)

def exhausted(dev,a,apple):
    import apguard as g
    names=set()
    for bottom in (False,True):
        a=g._scroll(dev,a,apple,bottom)
        if g.choices(a):return False
        names.update(empty(a))
    return set(g.FRUIT.values())<=names
