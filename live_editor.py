"""实机模块测试器的本机编队草稿与编辑窗口。此窗口不连接 BBC，不调用 ADB。"""
from copy import deepcopy
import json
import os
from pathlib import Path
import queue
import re
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import deskcfg
import live_plan
import live_teams as teams
import live_picker
import live_owned


INK, MUTED, TEAL = '#193342', '#536d79', '#115c55'
PAPER, WHITE, LIGHT, ERROR = '#f1f5f7', '#ffffff', '#e2f2ef', '#ac362a'
FONT='Microsoft YaHei UI'
FIELDS=('servant','ce','rewardCe')
LIMIT=2*1024*1024


def _path():
    return deskcfg.USER/'tester'/'team-draft.json'


def _write(path, data):
    raw=json.dumps(data,ensure_ascii=False,indent=2).encode('utf-8')
    if len(raw)>LIMIT:
        raw=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    if len(raw)>LIMIT:raise ValueError('队伍数据过大，请减少分段。')
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix='bd-team-',suffix='.tmp',delete=False) as tmp:
        pending=Path(tmp.name)
        try:
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            pending.unlink(missing_ok=True)
            raise
    try:pending.replace(path)
    finally:pending.unlink(missing_ok=True)


def save_draft(doc,index,*,owned=None):
    if (not teams.valid_draft(doc) or type(index) is not int or
            not 0<=index<len(doc['segments'])):
        raise ValueError('草稿格式有误，请检查名称、局数和卡片。')
    for i,part in enumerate(doc['segments'],1):
        live_plan.check_equipment(part['slots'],f'第 {i} 段',draft=True,owned=owned)
    _write(_path(),dict(draft=doc,index=index))


def read_draft():
    path=_path()
    if not path.exists():return None
    try:
        with path.open('rb') as stream:raw=stream.read(LIMIT+1)
        if len(raw)<=LIMIT:
            data=json.loads(raw)
            if type(data) is dict and set(data)=={'draft','index'}:
                doc,idx=data['draft'],data['index']
                if teams.valid_draft(doc) and type(idx) is int and 0<=idx<len(doc['segments']):
                    return doc,idx
    except (OSError,ValueError,RecursionError):
        pass
    raise ValueError('本机草稿暂时无法读取，已打开空白编队。保存后会替换旧草稿。')


def as_draft(steps,feeds,selected,name):
    if feeds:raise ValueError('该方案含梦火或满绊节点，不能无损转为自定义队伍。请保留原方案，或另编一队。')
    if not steps:raise ValueError('尚未载入队伍。')
    return teams.from_steps(steps,name),min(max(0,selected),len(steps)-1)


def _label(parent,text='',color=INK,px=14,bold=False,**kw):
    return tk.Label(parent,text=text,bg=parent['bg'],fg=color,anchor='w',justify='left',
                    font=(FONT,-px,'bold' if bold else 'normal'),bd=0,**kw)


def _btn(parent,text,fn,*,active=False,small=False,**kw):
    return tk.Button(parent,text=text,command=fn,font=(FONT,-13 if small else -14,'bold'),
                     padx=9 if small else 13,pady=5 if small else 7,bd=0,relief='flat',
                     cursor='hand2',fg=WHITE if active else TEAL,bg=TEAL if active else LIGHT,
                     disabledforeground='#819096',activebackground='#c0e7df',
                     activeforeground=INK,**kw)


class Editor(tk.Toplevel):
    def __init__(self,parent,*,steps=(),feeds=(),selected=0,name='已载入队伍',draft=None,imported=False,owned=None):
        super().__init__(parent)
        self.withdraw()
        self.transient(parent)
        self.title('自定义编队  ·  羁绊手帐实机测试器')
        self.configure(bg=WHITE)
        self.minsize(920,585)
        self.result=None
        self.active=(steps,feeds,selected,name)
        self.dirty=False
        self.owned=owned
        self.pending=None
        self.swap_from=None
        self.rendering=False
        self.images={}
        self.people,self.cards,_=live_plan._tables()
        info=''
        if not draft:
            try:draft=read_draft()
            except ValueError as exc:info=str(exc)
        if not draft and steps:
            try:
                draft=as_draft(*self.active)
                info='已带入当前队伍，可在这里修改。'
            except ValueError as exc:info=str(exc)
        elif draft and imported:
            info='这里显示上次保存的草稿。要编辑刚导入的队伍，请点「带入当前队伍」。'
        elif draft and steps and 0<=selected<len(steps):
            try:
                if teams.compile_team(draft[0])==steps:
                    draft=draft[0],selected
                else:info='已打开本机草稿。点「带入当前队伍」可改回测试区正在用的队伍。'
            except ValueError:info='已恢复未完成的草稿，可继续编队。'
        self.doc,self.idx=deepcopy(draft) if draft else (teams.fresh(),0)
        self.name=tk.StringVar(self)
        self.start=tk.StringVar(self)
        self.end=tk.StringVar(self)
        self.tea=tk.BooleanVar(self)
        self._layout()
        self.protocol('WM_DELETE_WINDOW',self.cancel)
        self.bind('<Escape>',lambda e:self.cancel() if e.widget.winfo_toplevel()==self else None)
        self.bind('<Control-s>',lambda e:self.save())
        for key,value in [('name',self.name),('start',self.start),('end',self.end)]:
            value.trace_add('write',lambda *args,k=key:self._change(k))
        self.redraw()
        if info:self.message(info)
        self.update_idletasks()
        sw,sh=self.winfo_screenwidth(),self.winfo_screenheight()
        w,h=max(920,min(1130,sw-36)),max(585,min(740,sh-88))
        x=max(0,min(sw-w,parent.winfo_rootx()+(parent.winfo_width()-w)//2))
        y=max(0,min(sh-h-56,parent.winfo_rooty()+(parent.winfo_height()-h)//2))
        self.geometry(f'{w}x{h}+{x}+{y}')
        self.deiconify()
        self.grab_set()
        self.name_entry.focus_set()

    def _layout(self):
        top=tk.Frame(self,bg=WHITE,padx=17,pady=10)
        top.pack(fill='x')
        _label(top,'自定义编队',TEAL,21,True).pack(side='left',padx=(0,18))
        _label(top,'名称  ',MUTED).pack(side='left')
        self.name_entry=ttk.Entry(top,width=19,textvariable=self.name,font=(FONT,-14),
            validate='key',validatecommand=(self.register(lambda s:len(s)<=60 and not re.search(r'[\x00-\x1f]',s)),'%P'))
        self.name_entry.pack(side='left',fill='x',expand=True,ipady=4,padx=(0,15))
        _btn(top,'新建',self.new).pack(side='right')
        self.load_btn=_btn(top,'带入当前队伍',self.use_current)
        self.load_btn.pack(side='right',padx=(0,7))
        if not self.active[0]:self.load_btn.configure(state='disabled')
        self.owned_btn=_btn(top,'刷新持有' if self.owned else '读取持有',self.read_owned)
        self.owned_btn.pack(side='right',padx=(0,7))

        foot=tk.Frame(self,bg=WHITE,padx=16,pady=10)
        foot.pack(side='bottom',fill='x')
        self.apply_btn=_btn(foot,'应用到测试器',self.apply,active=True)
        self.apply_btn.pack(side='right')
        _btn(foot,'关闭',self.cancel).pack(side='right',padx=7)
        _btn(foot,'导出 JSON',self.export).pack(side='right')
        _btn(foot,'保存草稿',self.save).pack(side='right',padx=(0,7))
        self.status=_label(foot,'',MUTED,13,wraplength=430)
        self.status.pack(side='left',fill='both',expand=True,padx=(0,12))
        self.status.bind('<Configure>',lambda e:self.status.configure(wraplength=max(240,e.width-4)))

        work=tk.Frame(self,bg=PAPER,padx=12,pady=10)
        work.pack(fill='both',expand=True)
        work.grid_rowconfigure(0,weight=1)
        work.grid_columnconfigure(1,weight=1)
        side=tk.Frame(work,bg=WHITE,padx=9,pady=10,width=188)
        side.grid(row=0,column=0,sticky='nsew',padx=(0,10))
        side.grid_propagate(False)
        side.grid_rowconfigure(1,weight=1)
        side.grid_columnconfigure(0,weight=1)
        self.total=_label(side,'',TEAL,15,True)
        self.total.grid(row=0,column=0,columnspan=2,sticky='ew',pady=(0,9),padx=4)
        self.parts=tk.Listbox(side,width=14,height=4,exportselection=False,activestyle='none',
            font=(FONT,-14),bg=WHITE,fg=INK,selectbackground=TEAL,selectforeground=WHITE,
            bd=0,highlightthickness=0,cursor='hand2',selectmode='browse')
        sc=ttk.Scrollbar(side,orient='vertical',command=self.parts.yview)
        self.parts.configure(yscrollcommand=sc.set)
        self.parts.grid(row=1,column=0,sticky='nsew')
        sc.grid(row=1,column=1,sticky='ns')
        self.parts.bind('<<ListboxSelect>>',self.choose)
        self.add_btn=_btn(side,'＋ 复制为下一段',self.append)
        self.add_btn.grid(row=2,column=0,columnspan=2,sticky='ew',pady=(8,6))
        self.remove_btn=_btn(side,'删除本段',self.remove)
        self.remove_btn.grid(row=3,column=0,columnspan=2,sticky='ew')
        self.remove_btn.configure(fg=ERROR,bg='#fcefeb')
        self.tea_btn=tk.Checkbutton(side,text='本段计划使用茶壶',variable=self.tea,command=self.change_tea,
                                    bg=WHITE,fg=TEAL,font=(FONT,-14),activebackground=WHITE,anchor='w')
        self.tea_btn.grid(row=4,column=0,columnspan=2,sticky='ew',pady=(8,0))

        body=tk.Frame(work,bg=WHITE,padx=10,pady=8)
        body.grid(row=0,column=1,sticky='nsew')
        control=tk.Frame(body,bg=WHITE)
        control.pack(fill='x',pady=(0,6))
        self.part_title=_label(control,'',TEAL,16,True)
        self.part_title.pack(side='left',padx=(3,12))
        number=(self.register(lambda s:not s or s.isascii() and s.isdigit() and len(s)<=6),'%P')
        for title,var in [('第',self.start),('至',self.end)]:
            _label(control,title,MUTED).pack(side='left',padx=5)
            field=ttk.Entry(control,width=7,font=(FONT,-14),justify='center',textvariable=var,
                            validate='key',validatecommand=number)
            field.pack(side='left',ipady=4)
            if title=='至':self.end_entry=field
        _label(control,'局',MUTED).pack(side='left',padx=5)
        self.supports=[]
        for n in range(6,0,-1):
            b=_btn(control,str(n),lambda pos=n:self.support(pos),small=True,width=1)
            b.pack(side='right',padx=2)
            self.supports.insert(0,b)
        _label(control,'助战位  ',TEAL,14,True).pack(side='right')
        self.gridbox=tk.Frame(body,bg=WHITE)
        self.gridbox.pack(fill='both',expand=True)
        for col,txt in enumerate(['位置','上场从者','通常礼装','冠位 · 报酬提升']):
            if col:self.gridbox.columnconfigure(col,weight=1,uniform='cards')
            _label(self.gridbox,txt,MUTED,13,True).grid(row=0,column=col,sticky='w',padx=7,pady=4)
        for i in range(1,7):self.gridbox.rowconfigure(i,weight=1,uniform='members')
        self.helper=_label(body,'',MUTED,13)
        self.helper.pack(fill='x',pady=(5,0),padx=4)

    def message(self,text='',error=False):
        self.status.configure(text=text or '应用后可检查或实操。实操时空礼装栏会卸装。',fg=ERROR if error else MUTED)

    def _change(self,key):
        if self.rendering:return
        if key=='name':
            self.doc['name']=self.name.get()
        else:
            value=getattr(self,key).get()
            self.doc['segments'][self.idx][key]=int(value) if value.isdecimal() else 0
            self.draw_list()
        self.dirty=True
        issue=teams.range_issue(self.doc,self.idx)
        self.message(issue,bool(issue))

    def change_tea(self):
        seg=self.doc['segments'][self.idx]
        if self.tea.get():seg['tea']=True
        else:seg.pop('tea',None)
        self.dirty=True
        self.draw_list()
        self.message('只记录本段计划。导入、换队和只读检查均不会操作茶壶。')

    def draw_list(self):
        parts=self.doc['segments']
        self.total.configure(text=f'编队区间  ·  {len(parts)} 段')
        self.parts.delete(0,'end')
        for i,s in enumerate(parts):
            issue=teams.range_issue(self.doc,i)
            mark=('!' if issue else '')+('壶' if s.get('tea') else '')
            self.parts.insert('end',f" {mark} {i+1} 段  ·  {s['start'] or '—'}–{s['end'] or '—'} 局")
            if issue:self.parts.itemconfigure(i,fg=ERROR,selectbackground=ERROR)
        self.parts.selection_set(self.idx)
        self.parts.activate(self.idx)
        self.parts.see(self.idx)
        self.add_btn.configure(state='normal' if len(parts)<500 else 'disabled')
        self.remove_btn.configure(state='normal' if len(parts)>1 else 'disabled')

    def redraw(self):
        self.rendering=True
        self.swap_from=None
        try:
            seg=self.doc['segments'][self.idx]
            self.name.set(self.doc['name'])
            self.start.set(str(seg['start'] or ''))
            self.end.set(str(seg['end'] or ''))
            self.tea.set(seg.get('tea',False))
            self.part_title.configure(text=f'编队 {self.idx+1}')
            self.draw_list()
            for n,b in enumerate(self.supports):
                active=seg['slots'][n]=='助战'
                b.configure(fg=WHITE if active else TEAL,bg=TEAL if active else LIGHT)
            self.cards_grid()
            issue=teams.range_issue(self.doc,self.idx)
            self.message(issue,bool(issue))
        finally:self.rendering=False

    def cards_grid(self):
        grid=self.gridbox
        for b in grid.winfo_children():
            if b.grid_info()['row']:b.destroy()
        self.images={}
        self.cells={}
        self.positions={}
        self.helper.configure(text='点击头像选择卡片，点击两个位号可对调。助战从者与礼装由 BBC 选择。')
        for pos,slot in enumerate(self.doc['segments'][self.idx]['slots']):
            row=pos+1
            if slot=='助战':
                _label(grid,str(row),TEAL,16,True).grid(row=row,column=0,padx=8)
                hint=_label(grid,'助战  ·  从者和礼装由 BBC 选择',TEAL,14,True,padx=14)
                hint.configure(bg=LIGHT)
                hint.grid(row=row,column=1,columnspan=3,sticky='nsew',padx=3,pady=3)
                continue
            b=_btn(grid,str(row),lambda j=pos:self.swap(j),small=True,width=1)
            b.grid(row=row,column=0,padx=4)
            self.positions[pos]=b
            for column,field in enumerate(FIELDS,1):
                item_id=slot[field]
                person=field=='servant'
                table=self.people if person else self.cards
                item=table.ids.get(item_id)
                img=None
                if item:
                    img=live_picker.portrait(self,field,item_id,42)
                    self.images[(pos,field)]=img
                    text=item['name']
                else:text='＋ 选择从者' if person else '不装备'
                b=tk.Button(grid,text=text,command=lambda j=pos,f=field:self.edit_slot(j,f),
                        anchor='w' if item else 'center',justify='left',bd=0,relief='flat',
                        cursor='hand2',font=(FONT,-13,'bold' if person else 'normal'),
                        bg='#edf5f6' if item else '#f3f6f8',fg=INK if item else TEAL if person else MUTED,
                        activebackground='#cde9e6',activeforeground=INK,padx=6,pady=2,
                        compound='left',image=img if img is not None else '',wraplength=145)
                b.grid(row=row,column=column,sticky='nsew',padx=3,pady=3)
                b.bind('<Configure>',lambda e,with_image=bool(img):self.resize_cell(e,with_image))
                self.cells[pos,field]=b

    @staticmethod
    def resize_cell(event,with_image):
        available=max(88,event.width-(68 if with_image else 18))
        if int(event.widget['wraplength'])!=available:
            event.widget.configure(wraplength=available)

    def choose(self,*_):
        if self.rendering:return
        selection=self.parts.curselection()
        if selection and selection[0]!=self.idx:
            self.idx=selection[0]
            self.redraw()

    def edit_slot(self,pos,field):
        slots=self.doc['segments'][self.idx]['slots']
        changed,sid=live_picker.pick(self,slots,pos,field,owned=self.owned)
        if changed:
            if field!='servant' and sid and live_plan.card_limit(sid,self.owned)==0:
                return self.message('未持有这张满破礼装，保留原选择。',True)
            occupied=live_picker._occupied(slots,pos,field,details=True,owned=self.owned).get(sid)
            if occupied:
                return self.message(f'{occupied}已使用，保留原选择。',True)
            slots[pos][field]=sid
            self.dirty=True
            self.redraw()

    def swap(self,pos):
        if self.swap_from is None:
            self.swap_from=pos
            self.positions[pos].configure(bg=TEAL,fg=WHITE)
            self.helper.configure(text=f'已选第 {pos+1} 位，再点一个自有位号交换，重复点选可取消。')
            return
        other=self.swap_from
        if pos!=other:
            slots=self.doc['segments'][self.idx]['slots']
            slots[pos],slots[other]=slots[other],slots[pos]
            self.dirty=True
        self.redraw()

    def support(self,n):
        if self.doc['segments'][self.idx]['slots'][n-1]=='助战':return
        teams.set_support(self.doc,n)
        self.dirty=True
        self.redraw()
        self.message(f'所有分段已将助战改为第 {n} 位，从者和礼装同步对调。')

    def append(self):
        try:self.idx=teams.append_segment(self.doc,self.idx)
        except ValueError as exc:return self.message(str(exc),True)
        self.dirty=True
        self.redraw()
        self.end_entry.focus_set()
        self.end_entry.selection_range(0,'end')

    def remove(self):
        if not messagebox.askyesno('删除编队',f'删除第 {self.idx+1} 段并按原局数重排后续区间？',parent=self):return
        try:self.idx=teams.remove_segment(self.doc,self.idx)
        except ValueError as exc:return self.message(str(exc),True)
        self.dirty=True
        self.redraw()

    def use_current(self):
        try:doc,index=as_draft(*self.active)
        except ValueError as exc:return self.message(str(exc),True)
        if self.dirty and not messagebox.askyesno('带入当前队伍','用测试区的所有分段替换编辑中的内容？',parent=self):return
        self.doc,self.idx=doc,index
        self.dirty=True
        self.redraw()

    def new(self):
        if not messagebox.askyesno('新建队伍','重新编队？保留当前助战位，编辑中的内容将被清空。',parent=self):return
        position=self.doc['segments'][self.idx]['slots'].index('助战')+1
        self.doc,self.idx=teams.fresh(position),0
        self.dirty=True
        self.redraw()

    def read_owned(self):
        if self.pending:return
        results=queue.Queue()
        self.pending=results
        self.owned_btn.configure(text='读取中…',state='disabled')
        def read():
            try:results.put(live_owned.read())
            except ValueError as err:results.put(str(err))
            except Exception:results.put('未能读取最近的登录记录，可继续用全图鉴选择。')
        threading.Thread(target=read,daemon=True).start()
        self.after(75,self.read_result)

    def read_result(self):
        if self.pending.empty():
            self.after(75,self.read_result)
            return
        result=self.pending.get()
        self.pending=None
        self.owned_btn.configure(text='读取持有',state='normal')
        if isinstance(result,str):return self.message(result,True)
        self.owned=result
        self.owned_btn.configure(text='刷新持有')
        self.message(f"最近登录记录有 {len(result['servant'])} 骑、{len(result['ce'])} 种满破礼装。选择时可取消「仅看持有」。")

    def save(self):
        try:save_draft(self.doc,self.idx,owned=self.owned)
        except ValueError as exc:
            self.message(str(exc),True)
            return False
        except OSError:
            self.message('保存草稿失败，请检查编队以及本机目录写入权限。',True)
            return False
        self.dirty=False
        self.message('已保存草稿。点击「应用到测试器」后更改会用于调试。')
        return True

    def _compile(self):
        try:return teams.compile_team(self.doc,owned=self.owned)
        except ValueError as exc:
            msg=str(exc)
            part=re.search(r'第 (\d+) 段',msg)
            if part and 1<=int(part[1])<=len(self.doc['segments']):
                self.idx=int(part[1])-1
                self.redraw()
            self.message(msg,True)
            return None

    def export(self):
        if not self._compile():return
        default=re.sub(r'[\\/:*?"<>|]','_',self.name.get().strip()).rstrip('. ') or '我的队伍'
        dest=filedialog.asksaveasfilename(parent=self,title='导出正式版自定义队伍',initialfile=default+'.json',
                                            defaultextension='.json',filetypes=[('自定义队伍','*.json')])
        if not dest:return
        try:_write(Path(dest),self.doc)
        except (ValueError,OSError):return self.message('未能导出，请核对文件名与保存目录。',True)
        self.message('已导出自定义队伍 JSON，可在正式版或测试器中导入。')

    def apply(self):
        steps=self._compile()
        if not steps:return
        if self.active[1] and not messagebox.askyesno('切换到自定义编队',
                '当前导入的方案含有梦火或满绊节点。切换后本次调试只使用自定义队伍，不沿用这些节点。原文件不会改动。继续？',
                parent=self,default='no'):return
        if not self.save() and not messagebox.askyesno('草稿没有保存','无法保存本机草稿。仅在本次测试中使用编队？',parent=self):return
        self.result=(steps,self.idx,self.doc['name'].strip())
        self.destroy()

    def cancel(self):
        if self.dirty:
            keep=messagebox.askyesnocancel('保留编队草稿','把更改保存为本机草稿？测试区当前使用的队伍将保持不变。',parent=self)
            if keep is None or keep and not self.save():return
        self.destroy()


def open_dialog(parent,*,on_owned=None,**params):
    editor=Editor(parent,**params)
    parent.wait_window(editor)
    if on_owned and editor.owned is not None:
        on_owned(editor.owned)
    return editor.result


def check_widgets(root):
    """安装包自检。只使用内存中的编队，确保图鉴和两层弹窗可用。"""
    editor=Editor(root,draft=(teams.fresh(),0))
    editor.attributes('-alpha',0)
    try:
        editor.geometry('920x585')
        editor.support(6)
        editor.append()
        editor.update()
        assert editor.idx==1 and len(editor.cells)==15
        assert editor.tea_btn.winfo_ismapped() and not editor.tea.get()
        editor.tea_btn.invoke()
        assert [p.get('tea',False) for p in editor.doc['segments']]==[False,True]
        assert '壶' in editor.parts.get(1) and '壶' not in editor.parts.get(0)
        editor.tea_btn.invoke()
        assert 'tea' not in editor.doc['segments'][1]
        assert editor.apply_btn.winfo_ismapped() and editor.cells[0,'ce'].winfo_height()>=42
        slots=editor.doc['segments'][1]['slots']
        for field in FIELDS:
            dialog=live_picker._Picker(editor,slots,0,field)
            dialog.attributes('-alpha',0)
            dialog.update()
            assert dialog.visible
            choice=next(i for i in dialog.visible if i not in dialog.taken)
            dialog.choose(choice)
            dialog.accept()
            assert dialog.result==(True,choice)
            slots[0][field]=choice
        editor.redraw()
        assert editor.images[0,'servant'] and editor.images[0,'ce']
    finally:editor.destroy()
