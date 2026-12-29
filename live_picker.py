"""自定义编队选择器。复用正式版的小图、别名、职业与满破礼装资料。"""
from functools import lru_cache
import json
from pathlib import Path
import re
import tkinter as tk
from tkinter import ttk
import unicodedata

import cv2
import numpy as np

import live_plan


_WEB = Path(__file__).resolve().parent / 'web'
_WHITE, _INK, _TEAL, _MUTED = '#ffffff', '#193342', '#115c55', '#536d79'
_PALE, _LINE, _ORANGE = '#e5f1f0', '#d6e4e5', '#9d510c'
_FONT = 'Microsoft YaHei UI'
_LABEL = dict(servant='从者', ce='通常礼装', rewardCe='冠位报酬提升礼装')
_JOBS = dict(zip(
    (0,1,2,3,4,5,6,7,8,9,11,10,23,25,28,33),
    '全部 剑士 弓兵 枪兵 骑兵 魔术师 暗匿者 狂战士 盾兵 裁定者 复仇者 他人格 月之癌 降临者 身披角色者 兽'.split()))
_EFFECTS = {'all':'全部效果','team':'全队加成','target':'指定对象','flat':'固定点数','event':'活动限定'}
_DEFAULT_SORT = '星级优先'
_BOOK_SORT = '图鉴倒序'
_LEVEL_SORT = '等级从低到高'
_CE_SORT = ('图鉴顺序','基础 COST 从高到低','基础 COST 从低到高','名称顺序')


def _job(n):
    return 33 if n in (33,38,40) else n


def _normal(s):
    return re.sub(r'[\s·・.\-#〔〕()]', '', unicodedata.normalize('NFKC', s)).casefold()


def _effects(entries):
    kinds = {'all'}
    for f in entries:
        limited = f.get('target') or f.get('groups') or f.get('wearerTrait')
        kinds.add('team' if f.get('team') and not limited else 'target')
        if f.get('flat',0)>0:
            kinds.add('flat')
        if f.get('event'):
            kinds.add('event')
    return kinds


@lru_cache(maxsize=2)
def _cards(sv):
    people, cards, _ = live_plan._tables()
    aliases = {}
    if sv:
        try:
            src = (_WEB/'shelf-data.js').read_text('utf-8-sig').split('=',1)[1].lstrip()
            aliases = json.JSONDecoder().raw_decode(src)[0]['nick']
        except (OSError,ValueError,KeyError,IndexError):
            pass
    rows = {}
    for item in (people if sv else cards).ids.values():
        n, name = item['id'], item['name']
        if sv:
            c = item['classId']
            rarity = item.get('rarity') or {3:1,4:2,7:3,12:4,16:5}.get(item['variants']['0']['cost'],4)
            rows[n] = dict(id=n,name=name,no=item['no'],job=_job(c),icon=c,stars=0 if n==1100100 else rarity,
                           search=_normal(f"{name} {aliases.get(str(n),'')} {_JOBS.get(_job(c),'')}"))
        else:
            cost = item['cost']
            rows[n] = dict(id=n,name=name,no=n,cost=cost,stars=live_plan.card_stars(item),
                           effects=_effects(item['variants'][1].get('own',[])),search=_normal(name))
    return rows


def _filtered(sv, query='', job=0, rank=-1, effect='all', order='', owned=None, only=False):
    q = _normal(query)
    owned = owned or {}
    out = []
    for n,p in _cards(sv).items():
        if only and (n not in owned or not sv and not owned[n]):
            continue
        if rank!=-1 and p['stars']!=rank:
            continue
        if sv and job and p['job']!=_job(job) or not sv and effect not in p['effects']:
            continue
        if q and (q not in (str(n),str(p['no'])) if q.isdigit() else q not in p['search']):
            continue
        out.append(p)
    if sv:
        out.sort(key=lambda p: (owned.get(p['id']) or 1000 if order==_LEVEL_SORT else 0,
                                -p['stars'] if order!=_BOOK_SORT else 0,-p['no']))
    elif order in _CE_SORT[1:3]:
        out.sort(key=lambda p:p['cost'],reverse=order==_CE_SORT[1])
    elif order==_CE_SORT[3]:
        out.sort(key=lambda p:p['name'])
    return [p['id'] for p in out]


def _occupied(slots,pos,field,*,details=False,owned=None):
    usage = {}
    families = {} if field=='servant' else live_plan.shared_families()
    for i,s in enumerate(slots):
        if s=='助战':
            continue
        for k in (('servant',) if field=='servant' else ('ce','rewardCe')):
            if s.get(k) and (i!=pos or k!=field):
                for sid in families.get(s[k],(s[k],)):
                    place = f'第 {i+1} 位{_LABEL[k]}'
                    if sid!=s[k]:
                        place += '（同系列）'
                    usage.setdefault(sid,[]).append(place if details else i+1)
    other = {}
    for sid,places in usage.items():
        limit = 1 if field=='servant' else live_plan.card_limit(sid,owned)
        if limit is not None and len(places)>=limit:
            other[sid]='、'.join(places) if details else places[0]
    if field!='servant' and owned:
        for sid,card in live_plan._tables()[1].ids.items():
            if live_plan.card_stars(card)==5 and live_plan.card_limit(sid,owned)==0:
                other[sid]='无满破库存' if details else 0
    return other


@lru_cache(maxsize=768)
def _scaled(path,size):
    try:
        raw = cv2.imdecode(np.frombuffer(path.read_bytes(),dtype=np.uint8),cv2.IMREAD_UNCHANGED)
        if raw is None:
            return None
        small = cv2.resize(raw,(size,size),interpolation=cv2.INTER_AREA)
        return cv2.imencode('.png',small,[cv2.IMWRITE_PNG_COMPRESSION,1])[1].tobytes()
    except (OSError,cv2.error):
        return None


def _image(parent,path,size):
    data = _scaled(path,size)
    return tk.PhotoImage(master=parent,data=data,format='png') if data else None


def portrait(parent, field, item_id, size):
    """返回给调用方持有的头像。缺少资源或未选择时返回 None。"""
    if item_id and field in _LABEL:
        tag = 'svt' if field=='servant' else 'ce'
        return _image(parent,_WEB/'portraits'/f'{tag}-{int(item_id)}.png',size)


def _icon(parent,job,size):
    return _image(parent,_WEB/('class-icons/class-38.png' if job==38 else f'items/filter-{job}.png'),size)


def _label(parent,text='',size=14,bold=False,fg=_INK,**kw):
    return tk.Label(parent,text=text,bg=parent['bg'],fg=fg,font=(_FONT,-size,'bold' if bold else 'normal'),
                    anchor='w',bd=0,**kw)


def _button(parent,text,command,primary=False,**kw):
    return tk.Button(parent,text=text,font=(_FONT,-14,'bold'),command=command,relief='flat',
                     bg=_TEAL if primary else _PALE,fg=_WHITE if primary else _TEAL,
                     bd=0,padx=9,pady=4,cursor='hand2',activebackground='#c6e3df',
                     disabledforeground='#829999',**kw)


class _Picker(tk.Toplevel):
    card = 82
    pitch = 103

    def __init__(self,parent,slots,pos,field,owned=None):
        super().__init__(parent)
        self.withdraw()
        self.field = field
        self.sv = field=='servant'
        self.title(f'第 {pos+1} 位 · 选择{_LABEL[field]}')
        self.transient(parent.winfo_toplevel())
        self.configure(bg=_WHITE)
        self.minsize(710,470)
        self.cards = _cards(self.sv)
        source = 'servant' if self.sv else 'ce'
        self.can_filter = owned is not None and source in owned
        self.own = (owned or {}).get(source) or {}
        self.source = slots[pos].get(field)
        self.result = (False,self.source)
        self.taken = _occupied(slots,pos,field,owned=owned)
        self.taken_at = _occupied(slots,pos,field,details=True,owned=owned)
        self.chosen = self.source
        self.rank = -1
        self.category = 0 if self.sv else 'all'
        self.only = tk.BooleanVar(self,value=self.can_filter)
        self.query = tk.StringVar(self)
        self.images = {}
        self.visible = []
        self.pending = None
        self.columns = 1
        self._layout(pos)
        self.query.trace_add('write',self.refresh)
        self.bind('<Escape>',lambda e:self.destroy())
        self.bind('<Return>',self.enter)
        self.bind('<MouseWheel>',self.wheel)
        self.bind('<Prior>',lambda e:self.canvas.yview_scroll(-1,'pages'))
        self.bind('<Next>',lambda e:self.canvas.yview_scroll(1,'pages'))
        for key in ('Up','Down','Left','Right'):
            self.bind('<'+key+'>',self.move)
        self.update_idletasks()
        sw,sh = self.winfo_screenwidth(),self.winfo_screenheight()
        width,height = min(1090, sw-48),min(780, sh-98)
        x = max(0,min(sw-width-10,parent.winfo_rootx()+(parent.winfo_width()-width)//2))
        y = max(0,min(sh-height-65,parent.winfo_rooty()+(parent.winfo_height()-height)//2))
        self.geometry(f'{width}x{height}+{x}+{y}')
        self.refresh()
        self.deiconify()
        self.update_idletasks()
        if self.chosen in self.visible:
            self.reveal(self.visible.index(self.chosen))
        self.search.focus_set()

    def _layout(self,pos):
        head = tk.Frame(self,bg=_WHITE,padx=17,pady=8)
        head.pack(fill='x')
        title = tk.Frame(head,bg=_WHITE)
        title.pack(fill='x')
        _label(title,'选择'+_LABEL[self.field],21,True).pack(side='left')
        _label(title,f'第 {pos+1} 位',14,True,_TEAL).pack(side='left',padx=13)
        self.total = _label(title,fg=_MUTED)
        self.total.pack(side='right')
        bar = tk.Frame(head,bg=_WHITE)
        bar.pack(fill='x',pady=(7,4))
        _label(bar,'搜索',14,True).pack(side='left',padx=(0,6))
        self.search = ttk.Entry(bar,textvariable=self.query,font=(_FONT,-15))
        self.search.pack(side='left',fill='x',expand=True,ipady=4)
        _button(bar,'清空搜索',lambda:self.query.set('')).pack(side='left',padx=6)
        if self.can_filter:
            tk.Checkbutton(bar,text='仅看持有' if self.sv else '仅看持有满破',variable=self.only,command=self.refresh,
                           bg=_WHITE,activebackground=_WHITE,fg=_INK,font=(_FONT,-14)).pack(side='left')
        self.categories = {}
        strip = tk.Frame(head,bg=_WHITE)
        strip.pack(fill='x',pady=(2,4))
        for code,label in (_JOBS if self.sv else _EFFECTS).items():
            btn = _button(strip,label,lambda c=code:self.select_filter(c))
            if self.sv and code:
                self.images[code] = _icon(self,code,28)
                if self.images[code]:
                    btn.configure(image=self.images[code],padx=0,pady=1)
                btn.bind('<Enter>',lambda e,txt=label:self.hint.configure(text='职阶 · '+txt))
                btn.bind('<Leave>',lambda e:self.status())
            btn.pack(side='left',fill='both',expand=True,padx=2)
            self.categories[code] = btn
        ranks = tk.Frame(head,bg=_WHITE)
        ranks.pack(fill='x')
        self.ranks = {}
        for n in ((-1,0,1,2,3,4,5) if self.sv else (-1,3,4,5)):
            btn = _button(ranks,'全部' if n==-1 else f'{n}★',lambda rank=n:self.select_rank(rank),width=4)
            btn.pack(side='left',padx=2)
            self.ranks[n] = btn
        options = [_DEFAULT_SORT,_BOOK_SORT] if self.sv else list(_CE_SORT)
        if self.sv and any(self.own.values()):
            options.append(_LEVEL_SORT)
        self.order = ttk.Combobox(ranks,state='readonly',values=options,width=17,font=(_FONT,-13))
        self.order.pack(side='right',ipady=3)
        self.order.current(0)
        self.order.bind('<<ComboboxSelected>>',self.refresh)
        self.hint = _label(head,fg=_MUTED,size=13)
        self.hint.pack(fill='x',pady=(4,0))

        foot = tk.Frame(self,bg='#eff6f6',padx=16,pady=6,height=75)
        foot.pack(side='bottom',fill='x')
        foot.pack_propagate(False)
        self.ok = _button(foot,'确认选择',self.accept,True)
        self.ok.pack(side='right',ipady=3)
        _button(foot,'取消',self.destroy).pack(side='right',padx=7,ipady=3)
        _button(foot,'清空选择' if self.sv else '不装备',lambda:self.choose(None)).pack(side='right',padx=4,ipady=3)
        self.thumb = _label(foot)
        self.thumb.pack(side='left')
        self.selected = _label(foot,bold=True,wraplength=322,justify='left')
        self.selected.pack(side='left',padx=7)
        region = tk.Frame(self,bg=_WHITE,padx=10)
        region.pack(fill='both',expand=True)
        self.canvas = tk.Canvas(region,background=_WHITE,highlightthickness=0,bd=0,takefocus=True)
        scrollbar = ttk.Scrollbar(region,orient='vertical',command=self.canvas.yview)
        scrollbar.pack(side='right',fill='y')
        self.canvas.pack(side='left',fill='both',expand=True)
        def feedback(first,last):
            scrollbar.set(first,last)
            self.queue()
        self.canvas.configure(yscrollcommand=feedback,yscrollincrement=23)
        self.canvas.bind('<Configure>',self.resize)
        self.canvas.bind('<Motion>',self.hover)
        self.canvas.bind('<Leave>',lambda e:self.status())
        self.canvas.bind('<Button-1>',self.click)
        self.canvas.bind('<Double-Button-1>',self.confirm_card)

    def status(self):
        info = '名称、别名或图鉴编号' if self.sv else '礼装名或手帐 ID'
        scope = _JOBS[self.category] if self.sv else _EFFECTS[self.category]
        self.hint.configure(text=f'{scope}   ·   可搜索{info}   ·   双击直接选用，已占用的卡片会显示站位。',fg=_MUTED)

    def details(self,n):
        p = self.cards[n]
        if self.sv:
            level = self.own.get(n)
            return f"{_JOBS.get(p['job'],'特殊')} · No.{p['no']}"+(f' · Lv.{level}' if level else '')
        return '满破 · '+('报酬栏 0 COST' if self.field=='rewardCe' else f"COST {p['cost']}")+f' · ID {n}'

    def choose(self,n):
        if n in self.taken:
            text=f'{self.taken_at[n]}已使用，请先清空该栏。' if self.taken[n] else '未持有这张满破礼装。'
            self.hint.configure(text=text,fg=_ORANGE)
            return
        self.chosen = n
        self.images['thumb'] = portrait(self,self.field,n,42)
        self.thumb.configure(image=self.images['thumb'] or '')
        self.selected.configure(text=(self.cards[n]['name']+'\n'+self.details(n) if n in self.cards else
                                      '暂未选择从者' if self.sv else '不装备礼装'))
        self.ok.configure(state='disabled' if n in self.taken else 'normal')
        self.queue()

    def accept(self):
        if self.chosen in self.taken:
            return
        self.result = (self.source!=self.chosen,self.chosen)
        self.destroy()

    def enter(self,e):
        if e.widget==self.search and self.query.get():
            if len(self.visible)==1:
                if self.visible[0] in self.taken:
                    self.choose(self.visible[0])
                    return 'break'
                self.choose(self.visible[0])
            elif self.chosen not in self.visible:
                return 'break'
        self.accept()
        return 'break'

    def select_filter(self,code):
        self.category = code
        self.refresh()

    def select_rank(self,rank):
        self.rank = rank
        self.refresh()

    def refresh(self,*_):
        for buttons,value in ((self.categories,self.category),(self.ranks,self.rank)):
            for k,b in buttons.items():
                b.configure(bg=_TEAL if k==value else '#f1f6f6',fg=_WHITE if k==value else _INK)
        self.visible = _filtered(self.sv,self.query.get(),self.category if self.sv else 0,
                                 self.rank,'all' if self.sv else self.category,self.order.get(),self.own,self.only.get())
        pool = len(self.cards.keys() & self.own.keys()) if self.only.get() else len(self.cards)
        self.total.configure(text=f'{len(self.visible)} / {pool} '+('骑' if self.sv else '张'))
        self.status()
        self.resize()
        self.canvas.yview_moveto(0)
        self.choose(self.chosen)

    def resize(self,*_):
        w = self.canvas.winfo_width()
        self.columns = max(1,w//(self.card+12))
        self.span = w/self.columns
        self.height = max(1,(len(self.visible)+self.columns-1)//self.columns*self.pitch)
        self.canvas.configure(scrollregion=(0,0,w,self.height))
        self.queue()

    def wheel(self,e):
        if e.widget==self.order:
            return
        self.canvas.yview_scroll(-max(-12,min(12,round(e.delta/120)*3)),'units')
        return 'break'

    def reveal(self,k):
        top = (k//self.columns)*self.pitch
        start = self.canvas.canvasy(0)
        h = self.canvas.winfo_height()
        if top<start:
            self.canvas.yview_moveto(max(0,top-15)/self.height)
        elif top+self.pitch>start+h:
            self.canvas.yview_moveto((top+self.pitch-h+15)/self.height)

    def move(self,e):
        if e.widget==self.order or e.widget==self.search and e.keysym in ('Left','Right'):
            return
        step = dict(Left=-1,Right=1,Up=-self.columns,Down=self.columns)[e.keysym]
        i = self.visible.index(self.chosen)+step if self.chosen in self.visible else 0
        while 0<=i<len(self.visible) and self.visible[i] in self.taken:
            i+=1 if step>0 else -1
        if 0<=i<len(self.visible):
            self.canvas.focus_set()
            self.choose(self.visible[i])
            self.reveal(i)
        return 'break'

    def under(self,e):
        row = int(self.canvas.canvasy(e.y)//self.pitch)
        col = int(e.x//self.span)
        i = row*self.columns+col
        if 0<=col<self.columns and 0<=i<len(self.visible):
            return self.visible[i]

    def hover(self,e):
        n = self.under(e)
        if n is None:
            self.status()
        else:
            more = ' · '+self.taken_at[n]+('已使用' if self.taken[n] else '') if n in self.taken else ''
            self.hint.configure(text=self.cards[n]['name']+' · '+self.details(n)+more,
                                fg=_ORANGE if more else _TEAL)
        self.canvas.configure(cursor='hand2' if n is not None and n not in self.taken else '')

    def click(self,e):
        n = self.under(e)
        if n is not None:
            self.canvas.focus_set()
            self.choose(n)

    def confirm_card(self,e):
        n = self.under(e)
        if n is not None and n not in self.taken:
            if n==self.chosen:
                self.accept()
            else:
                self.choose(n)

    def queue(self):
        if not self.pending:
            self.pending = self.after_idle(self.render)

    def render(self):
        self.pending = None
        cv = self.canvas
        cv.delete('all')
        if not self.visible:
            cv.create_text(cv.winfo_width()//2,55,text='没有符合条件的卡片，请调整筛选。',fill=_MUTED,font=(_FONT,-15))
            return
        start = max(0,int(cv.canvasy(0)//self.pitch))
        stop = int(cv.canvasy(cv.winfo_height())//self.pitch)+1
        for i in range(start*self.columns,min(stop*self.columns,len(self.visible))):
            n = self.visible[i]
            p = self.cards[n]
            x = int((i%self.columns+.5)*self.span-self.card*.5)
            y = (i//self.columns)*self.pitch+5
            selected = n==self.chosen
            if n not in self.images:
                self.images[n] = portrait(self,self.field,n,self.card)
            if self.images[n]:
                cv.create_image(x,y,anchor='nw',image=self.images[n])
            else:
                cv.create_text(x+self.card/2,y+25,text=p['name'],width=self.card,fill=_INK,font=(_FONT,-12))
            if self.sv:
                key = ('icon',p['icon'])
                if key not in self.images:
                    self.images[key] = _icon(self,p['icon'],23)
                if self.images[key]:
                    cv.create_image(x,y,anchor='nw',image=self.images[key])
            if n in self.taken:
                cv.create_rectangle(x,y,x+self.card,y+self.card,fill='#f3f6fa',outline='',stipple='gray50')
                cv.create_rectangle(x+18,y+29,x+self.card-18,y+52,fill=_INK,outline='')
                badge=f'{self.taken[n]} 号位' if self.taken[n] else '未持有'
                cv.create_text(x+self.card/2,y+40,text=badge,fill=_WHITE,font=(_FONT,-12,'bold'))
            bottom = y+self.card
            cv.create_rectangle(x,bottom-14,x+self.card,bottom+8,fill=_TEAL if selected else _INK,outline='')
            value = ('No.'+str(p['no']) if self.sv else 'COST '+str(0 if self.field=='rewardCe' else p['cost']))
            cv.create_text(x+2,bottom-3,text=value,anchor='w',fill=_WHITE,font=(_FONT,-11,'bold'))
            cv.create_text(x+self.card-3,bottom-3,text=str(p['stars'])+'★',anchor='e',fill='#ffdd74',font=(_FONT,-12,'bold'))
            outline = {5:'#d2a138',4:'#be9441',3:'#9eaab9'}.get(p['stars'],'#997958')
            cv.create_rectangle(x-1,y-1,x+self.card+1,bottom+8,width=3 if selected else 1,
                                outline=_TEAL if selected else outline)
            if selected:
                cv.create_oval(x+self.card-22,y-2,x+self.card+2,y+22,outline=_WHITE,fill=_TEAL,width=2)
                cv.create_text(x+self.card-10,y+9,text='✓',fill=_WHITE,font=(_FONT,-16,'bold'))

    def destroy(self):
        if self.pending:
            self.after_cancel(self.pending)
            self.pending=None
        super().destroy()
        self.images.clear()


def pick(parent,slots,pos,field,*,owned=None):
    """pos 取 0 至 5。返回是否改动及新 ID。取消保留原值，清空返回 None。"""
    if field not in _LABEL or not 0<=pos<len(slots) or slots[pos]=='助战':
        raise ValueError('请选择自有从者或礼装栏。')
    previous = parent.grab_current()
    dlg = _Picker(parent,slots,pos,field,owned)
    try:
        dlg.grab_set()
        parent.wait_window(dlg)
        return dlg.result
    finally:
        if previous and previous.winfo_exists():
            previous.grab_set()
