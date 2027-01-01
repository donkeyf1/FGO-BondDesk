"""羁绊手帐实机模块测试器。独立进程，共用手帐本机组件及任务锁。"""
from pathlib import Path
import sys
import ctypes
import queue
import threading
import time
import datetime as dt
import traceback
if __name__=='__main__' and sys.argv[1:2]==['--offline-worker']:
    from live_suite import worker
    raise SystemExit(worker(sys.argv[2]))
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from tkinter.scrolledtext import ScrolledText

import cv2
import numpy as np

import deskcfg
import engine
import live_plan
import live_ai
import live_editor
import live_feedback
import live_feedback_ui
from live_connection import LiveConnection
from live_tasks import GROUPS, ACTIONS, SERVANT, PLAN, Session, Request, catalog, summary, encode
from live_tasks import PAIRS, MENU

TITLE = '羁绊手帐 · 实机模块测试'
PAPER, WHITE, TEAL = '#edf3f4', '#ffffff', '#115c55'
DARK, MUTED, ORANGE = '#193342', '#536d79', '#95450b'
FONT = 'Microsoft YaHei UI'


def label(parent, text='', color=DARK, px=14, bold=False, **kw):
    return tk.Label(parent, text=text, font=(FONT, -px, 'bold' if bold else 'normal'),
                    bg=parent['bg'], fg=color, anchor='w', justify='left', bd=0, **kw)


def button(parent, text, command, color=None):
    return tk.Button(parent, text=text, command=command, font=(FONT,-14,'bold'),
                     padx=12, pady=6, bd=0, relief='flat', bg=color or '#e5f1f0',
                     fg='white' if color else TEAL, activebackground='#c4dfdb',
                     activeforeground=DARK, cursor='hand2', disabledforeground='#9cabb1')


class Panel:
    def __init__(self, root, auto=True):
        self.root = root
        root.title(TITLE + '  ·  故障反馈   ' + deskcfg.VERSION)
        root.configure(bg=PAPER)
        root.minsize(990, 640)
        root.geometry(f'{min(1270, root.winfo_screenwidth()-32)}x{min(850, root.winfo_screenheight()-78)}')
        icon = deskcfg.ROOT/'BondDesk.ico'
        if icon.is_file():
            root.iconbitmap(str(icon))
        self.busy = False
        self.closing = False
        self.events = queue.Queue()
        self.archive=live_feedback.Archive(lambda s:self.events.put(('notice',s)))
        self.stop = threading.Event()
        self.images, self.logs, self.steps = [], [], []
        self.team_name=''
        self.owned=None
        self.imported=False
        self.image_times, self.timeline, self.feeds = [], [], []
        self.image_refs=[]
        self.show_index=-1
        self.follow=tk.BooleanVar(value=True)
        self.keyword=tk.StringVar()
        self.expanded=False
        self.started=time.monotonic()
        self.job_name='准备'
        self.job_id=0
        self.image_seq=0
        self.selected, self.src, self.dst = tk.StringVar(value='page'), tk.IntVar(value=2), tk.IntVar(value=5)
        self.serial = tk.StringVar()
        self.quest = tk.StringVar()
        self.daily_quest = tk.StringVar()
        self.save_pics = tk.BooleanVar(value=True)
        self.data = catalog()
        self.ops = {}
        self.search = tk.StringVar()
        self.options = []
        self._layout()
        self.keyword.trace_add('write',self.redraw_logs)
        self.search.trace_add('write', self._update_options)
        self.mode_changed()
        self.note(f'共 {len(MENU)} 组，{len(PAIRS)} 项支持实际操作。点击绿色按钮检查，橙色按钮实操。主程序刷本时可以点「跟踪周回」。')
        self.note('故障反馈 · 默认在本机留存测试画面。卡住时可点「标记卡顿」，导出反馈可选当前或历史窗口。请在分享前检查游戏信息。')
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(70,self.poll)
        if auto:
            root.report_callback_exception=self.ui_error
            root.after(300,lambda:None if root.grab_current() else self.check())

    def ui_error(self,kind,error,tb):
        frames=traceback.extract_tb(tb)[-7:]
        where=' → '.join(f'{Path(f.filename).name}:{f.lineno} {f.name}' for f in frames)
        msg=f'界面错误 · {kind.__name__} · {where}'
        self.archive.interface(msg,True)
        self.note(msg+'。可点「导出反馈」查看记录。','error')

    def _layout(self):
        r=self.root
        top=tk.Frame(r,bg=WHITE,padx=20,pady=12)
        top.pack(fill='x')
        label(top,TITLE,TEAL,20,True).pack(side='left')
        label(top,'  '+deskcfg.VERSION,MUTED,13).pack(side='left')
        self.check_btn=button(top,'检查连接',self.check,TEAL)
        self.check_btn.pack(side='right')
        self.launch_btn=button(top,'启动 BBC 助战版',self.launch)
        self.launch_btn.pack(side='right',padx=8)
        ttk.Entry(top,textvariable=self.serial,width=19,font=(FONT,-14)).pack(side='right',ipady=3)
        label(top,'ADB  留空自动识别  ',MUTED,13).pack(side='right')
        bar=tk.Frame(r,bg='#dcece9',padx=20,pady=8)
        bar.pack(fill='x')
        self.status=label(bar,'待连接',TEAL,14,True)
        self.status.pack(side='left',fill='x',expand=True)
        self.watch_btn=button(bar,'跟踪周回',self.watch,TEAL)
        self.watch_btn.pack(side='right')
        self.ai_btn=button(bar,'DeepSeek 设置',self.ai_options)
        self.ai_btn.pack(side='right',padx=8)
        self.team_btn=button(bar,'自定义编队',self.edit_team,TEAL)
        self.team_btn.pack(side='right')
        label(bar,'不出击  ·  不消耗道具   ',TEAL,13).pack(side='right')
        main=tk.Frame(r,bg=PAPER)
        main.pack(fill='both',expand=True,padx=14,pady=12)
        main.rowconfigure(0,weight=1)
        main.columnconfigure(2,weight=1)
        strip=tk.Frame(main,bg='#103f40',padx=5,pady=8)
        strip.grid(row=0,column=0,sticky='nsew')
        label(strip,'  功能模块', '#a8d4cd',13,True).pack(fill='x',pady=(0,5))
        self.tabs=[]
        for i,(name,items) in enumerate(MENU):
            b=button(strip,f'{i+1:02d}   {name}',lambda j=i:self.group(j))
            b.configure(anchor='w',padx=8,pady=2,font=(FONT,-14))
            b.pack(fill='both',expand=True,pady=1)
            self.tabs.append(b)
        left=tk.Frame(main,bg=WHITE,width=329)
        left.grid(row=0,column=1,sticky='nsew',padx=(0,10))
        left.grid_propagate(False)
        left.columnconfigure(0,weight=1)
        left.rowconfigure(1,weight=1)
        self.heading=label(left,'测试项目',TEAL,16,True)
        self.heading.grid(row=0,column=0,sticky='ew',padx=15,pady=(12,2))
        self.body=tk.Frame(left,bg=WHITE,padx=15)
        self.body.grid(row=1,column=0,sticky='nsew')
        self.action_combo=ttk.Combobox(self.body,state='readonly',font=(FONT,-15))
        self.action_combo.pack(fill='x',ipady=4,pady=(7,6))
        self.action_combo.bind('<<ComboboxSelected>>',self.pick)
        self.desc=label(self.body,wraplength=292,px=14)
        self.desc.pack(fill='x',pady=(4,8))
        self.controls=tk.Frame(self.body,bg=WHITE)
        self.controls.pack(fill='both',expand=True)
        self.quest_box=tk.Frame(self.controls,bg=WHITE)
        label(self.quest_box,'目标关卡名（回关时填写）',TEAL,14,True).pack(fill='x')
        ttk.Entry(self.quest_box,textvariable=self.quest,font=(FONT,-14)).pack(fill='x',ipady=3,pady=6)
        label(self.quest_box,'仅填写关卡名。请在 DeepSeek 设置中粘贴 API Key。',MUTED,13,wraplength=285).pack(fill='x',pady=(0,7))
        button(self.quest_box,'打开 DeepSeek 设置',self.ai_options).pack(fill='x')
        self.daily_box=tk.Frame(self.controls,bg=WHITE)
        label(self.daily_box,'方案关卡名（可选）',TEAL,14,True).pack(fill='x')
        ttk.Entry(self.daily_box,textvariable=self.daily_quest,font=(FONT,-14)).pack(fill='x',ipady=3,pady=6)
        label(self.daily_box,'留空按上次执行。指定时请填完整名称和难度，并将目标关卡滚动到屏幕内。',MUTED,13,wraplength=285).pack(fill='x')
        self.target_box=tk.Frame(self.controls,bg=WHITE)
        self.find_title=label(self.target_box,'目标从者',TEAL,14,True)
        self.find_title.pack(fill='x')
        ttk.Entry(self.target_box,textvariable=self.search,font=(FONT,-14)).pack(fill='x',ipady=3,pady=5)
        self.matches=tk.Listbox(self.target_box,exportselection=False,activestyle='none',bd=0,
                                highlightthickness=1,highlightbackground='#cedddd',relief='flat',
                                font=(FONT,-14),selectbackground=TEAL,selectforeground=WHITE,height=6)
        scroll=ttk.Scrollbar(self.target_box,command=self.matches.yview)
        self.matches.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        self.matches.pack(side='left',fill='both',expand=True)
        self.position=tk.Frame(self.controls,bg=WHITE)
        for var,caption in ((self.src,'位置'),(self.dst,'交换到')):
            part = tk.Frame(self.position,bg=WHITE)
            part.pack(side='left',padx=(0,14))
            label(part,caption+'  ',MUTED).pack(side='left')
            value=ttk.Combobox(part,state='readonly',values=(1,2,3,4,5,6),width=3,textvariable=var,font=(FONT,-14))
            value.pack(side='left',ipady=2)
            if var is self.dst:
                self.dst_box=part
        self.plan_box=tk.Frame(self.controls,bg=WHITE)
        row=tk.Frame(self.plan_box,bg=WHITE)
        row.pack(fill='x',pady=(0,6))
        self.edit_btn=button(row,'自定义编队',self.edit_team,TEAL)
        self.edit_btn.pack(side='left',fill='x',expand=True,padx=(0,6))
        self.import_btn=button(row,'导入 JSON / CSV',self.load_plan)
        self.import_btn.pack(side='left',fill='x',expand=True)
        self.part=ttk.Combobox(self.plan_box,state='readonly',font=(FONT,-14))
        self.part.pack(fill='x',ipady=3)
        self.part.bind('<<ComboboxSelected>>',lambda _:self.describe_step())
        self.plan_text=ScrolledText(self.plan_box,font=(FONT,-13),wrap='word',height=6,bg='#f4f8f8',
                                    bd=0,padx=5,pady=5,state='disabled',fg=DARK)
        self.plan_text.pack(fill='both',expand=True,pady=(5,0))
        self.describe_step()
        self.help_box=tk.Frame(self.controls,bg=WHITE)
        self.hint=label(self.help_box,'',MUTED,14,wraplength=287)
        self.hint.pack(fill='x',pady=(14,4))
        footer=tk.Frame(left,bg=WHITE,padx=14,pady=12)
        footer.grid(row=2,column=0,sticky='ew')
        self.warning=label(footer,'',TEAL,13,True,wraplength=291)
        self.warning.pack(fill='x',pady=(4,7))
        self.buttons=tk.Frame(footer,bg=WHITE)
        self.buttons.pack(fill='x')
        self.run_btn=button(self.buttons,'只读检查',self.execute,TEAL)
        self.run_btn.pack(side='left',fill='x',expand=True,ipady=3)
        self.act_btn=button(self.buttons,'实际操作',lambda:self.execute(True),ORANGE)
        right=tk.Frame(main,bg=WHITE,padx=14,pady=10)
        right.grid(row=0,column=2,sticky='nsew')
        self.right=right
        right.columnconfigure(0,weight=1)
        right.rowconfigure(1,weight=3)
        right.rowconfigure(4,weight=3)
        header=tk.Frame(right,bg=WHITE)
        header.grid(row=0,column=0,sticky='ew',pady=(0,6))
        label(header,'游戏画面',DARK,16,True).pack(side='left')
        self.shot_note=label(header,'  等待截图',MUTED,12)
        self.shot_note.pack(side='left')
        self.stop_btn=button(header,'停止测试',self.stop_job)
        self.stop_btn.pack(side='right')
        self.stop_btn.configure(state='disabled')
        for title,cmd in [('›',lambda:self.browse(1)),('‹',lambda:self.browse(-1))]:
            button(header,title,cmd).pack(side='right',padx=3)
        self.mark_btn=button(header,'标记卡顿',self.mark)
        self.mark_btn.pack(side='right',padx=3)
        self.preview=tk.Canvas(right,bg='#122931',height=160,width=360,highlightthickness=0)
        self.preview.grid(row=1,column=0,sticky='nsew')
        self.preview.bind('<Configure>',lambda e:self.paint())
        row=tk.Frame(right,bg=WHITE)
        row.grid(row=2,column=0,sticky='ew',pady=(9,5))
        label(row,'运行日志',DARK,16,True).pack(side='left')
        self.expand_btn=button(row,'展开日志',self.expand)
        self.expand_btn.pack(side='left',padx=6)
        self.zip_btn=button(row,'导出反馈',self.save,TEAL)
        self.zip_btn.pack(side='right')
        self.pic_box=tk.Checkbutton(row,bg=WHITE,text='留存截图',variable=self.save_pics,font=(FONT,-13),fg=MUTED,
                                    activebackground=WHITE)
        self.pic_box.pack(side='right',padx=5)
        filters=tk.Frame(right,bg=WHITE)
        filters.grid(row=3,column=0,sticky='ew',pady=(0,7))
        label(filters,'筛选日志   ',MUTED,13).pack(side='left')
        tk.Checkbutton(filters,bg=WHITE,text='跟随最新',variable=self.follow,command=self.following,
                       font=(FONT,-13),fg=MUTED,activebackground=WHITE).pack(side='right')
        button(filters,'清空筛选',lambda:self.keyword.set('')).pack(side='right',padx=4)
        ttk.Entry(filters,textvariable=self.keyword,width=12,font=(FONT,-14)).pack(side='left',fill='x',expand=True,ipady=3)
        self.text=ScrolledText(right,state='disabled',wrap='word',bg='#f4f8f8',fg=DARK,font=(FONT,-14),
                              height=5,width=20,padx=10,pady=6,relief='flat',bd=0)
        self.text.grid(row=4,column=0,sticky='nsew')
        self.text.tag_config('error',foreground='#b43621')
        self.text.tag_config('good',foreground=TEAL)
        self.text.tag_config('action',foreground=ORANGE)
        self.text.tag_config('device',foreground='#1b5792')
        self.text.tag_config('frame',foreground=MUTED)
        self.group(0)

    def group(self, i):
        if self.busy:return
        self.current_group=i
        for j,b in enumerate(self.tabs):
            b.configure(bg='#d5f5eb' if i==j else '#103f40',fg=TEAL if i==j else '#ecf8f5')
        self.heading.configure(text=MENU[i][0]+'   ·   '+str(len(MENU[i][1]))+' 项')
        self.action_combo.configure(values=[ACTIONS[k][0] for k in MENU[i][1]])
        self.action_combo.current(0)
        self.pick()

    def pick(self,*_):
        self.selected.set(MENU[self.current_group][1][self.action_combo.current()])
        self.mode_changed()

    def mode_changed(self):
        mode=self.selected.get()
        _,text,_=ACTIONS[mode]
        operation=PAIRS.get(mode)
        self.desc.configure(text=text)
        self.act_btn.pack_forget()
        self.run_btn.configure(text='只读检查',bg=TEAL)
        if operation:
            title,detail,_=ACTIONS[operation]
            self.warning.configure(text='实操 · '+title+'\n'+detail,fg=ORANGE)
            self.act_btn.pack(side='left',fill='x',expand=True,ipady=3,padx=(7,0))
        else:
            self.warning.configure(text='仅检查 · 不向游戏发送点击或滑动',fg=TEAL)
        hint='1   打开国服 FGO，使用 1280×720。\n\n2   BBC 第一标签页连接同一模拟器，保持空闲。\n\n3   在游戏停到要测试的画面，运行本项。右侧显示截图和日志。'
        if mode.startswith('offline_'):
            hint='用模拟画面与脚本检查分支逻辑，无需 BBC 或模拟器。\n\n可展开日志，按用例名称或失败提示筛选。失败时会显示出错位置。'
            self.run_btn.configure(text='开始离线测试')
            self.warning.configure(text='隔离运行 · 不接触游戏和主程序存档')
        elif mode in ('watch','recent','sync_data'):
            hint='使用主程序的本机记录，不需要停止周回。\n\n手帐操作与 BBC 内部操作分开。BBC 只提供运行状态和联动指令，无法看到其内部每一次点击。'
            if mode=='sync_data':hint='从当前同步目录读取可用性，不展示账号、登录数据或道具余额。'
            if mode=='watch':self.run_btn.configure(text='开始跟踪')
        self.hint.configure(text=hint)
        for obj in self.controls.winfo_children():obj.pack_forget()
        if operation in ('swap','replace'):
            if operation=='swap':self.dst_box.pack(side='left')
            else:self.dst_box.pack_forget()
            self.position.pack(fill='x',pady=(2,8))
        if mode in SERVANT or mode=='ce_view':
            self.find_title.configure(text='搜索礼装名称或 ID' if mode=='ce_view' else '搜索从者名称、图鉴编号或 ID')
            self.search.set('')
            self._update_options()
            self.target_box.pack(fill='both',expand=True)
        elif mode=='ai_preview':
            self.quest_box.pack(fill='x',pady=(6,0))
        elif mode=='quest_route':
            self.daily_box.pack(fill='x',pady=(6,0))
        elif mode in PLAN:
            self.plan_box.pack(fill='both',expand=True)
        else:
            self.help_box.pack(fill='x')

    def _update_options(self,*_):
        mode=self.selected.get()
        if mode not in SERVANT and mode!='ce_view':return
        self.matches.delete(0,'end')
        self.options=[]
        query=self.search.get().strip().casefold()
        for item in self.data['ces' if mode=='ce_view' else 'servants']:
            num=str(item.get('no',''))
            value=str(item['id'])
            name=item['name']
            if query and query not in name.casefold() and query!=value and query!=num:continue
            self.options.append(name if mode=='ce_view' else value)
            self.matches.insert('end',('  '+num+'  ' if num else '  ')+name)
        if len(self.options)==1:self.matches.selection_set(0)

    def load_plan(self):
        if self.busy:return
        path=filedialog.askopenfilename(parent=self.root,title='导入分段方案',
                                        filetypes=[('手帐方案','*.json *.csv')])
        if not path:return
        try:
            steps,feeds=live_plan.load(path,with_feeds=True,owned=self.owned)
        except Exception as exc:
            self.archive.interface('导入失败 · '+str(exc),True)
            self.note('导入失败，保留原编队 · '+str(exc),'error')
            return
        self.set_plan(steps,feeds,0,Path(path).stem[:60],True)
        self.note(f'已载入 {len(self.steps)} 段、{len(self.feeds)} 个梦火节点。跨段预演从选中段开始，换队只执行选中段。')

    def edit_team(self):
        if self.busy:return
        result=live_editor.open_dialog(self.root,steps=self.steps,feeds=self.feeds,
            owned=self.owned,on_owned=lambda data:setattr(self,'owned',data),
            selected=self.part.current(),name=self.team_name or '当前队伍',imported=self.imported)
        if not result:return
        steps,index,name=result
        self.set_plan(steps,[],index,name,False)
        if self.selected.get() not in PLAN:
            n=next(i for i,(_,keys) in enumerate(MENU) if 'compare' in keys)
            self.group(n)
            self.action_combo.current(MENU[n][1].index('compare'))
            self.pick()
        self.note(f'自定义编队 · 已应用 {len(steps)} 段，当前第 {index+1} 段。尚未执行检查或操作。','good')

    def set_plan(self,steps,feeds,index,name,imported):
        self.steps,self.feeds=steps,feeds
        self.team_name,self.imported=name,imported
        self.part.configure(values=[f"第 {s['start']}–{s['end']} 局"+(' · 茶壶' if s.get('tea') else '') for s in self.steps])
        self.part.current(index)
        self.describe_step()
        self.archive.interface(('导入队伍' if imported else '自定义编队')+
                               f' · 共 {len(steps)} 段，选择第 {index+1} 段，含 {len(feeds)} 个梦火节点。')

    def describe_step(self):
        self.plan_text.configure(state='normal')
        self.plan_text.delete('1.0','end')
        if self.steps:
            self.plan_text.insert('end',self.team_name+'  ·  '+summary(self.steps[self.part.current()]))
        else:
            self.plan_text.insert('end','点击「自定义编队」开始搭配，或导入已有队伍。应用后在上方选择要调试的分段。')
        self.plan_text.configure(state='disabled')

    def expand(self):
        self.expanded=not self.expanded
        if self.expanded:self.preview.grid_remove()
        else:self.preview.grid()
        self.right.rowconfigure(1,weight=0 if self.expanded else 3)
        self.expand_btn.configure(text='显示画面' if self.expanded else '展开日志')

    def watch(self):
        if self.busy:return
        self.group(0)
        self.action_combo.current(MENU[0][1].index('watch'))
        self.pick()
        self.execute()

    def browse(self,delta):
        if not self.images:return
        n=len(self.images)
        self.show_index=max(0,min(n-1,(self.show_index%n)+delta))
        if self.show_index==n-1:self.show_index=-1
        if self.expanded:self.expand()
        self.paint()

    def paint(self):
        w,h=self.preview.winfo_width(),self.preview.winfo_height()
        self.preview.delete('all')
        if not self.images:
            self.shot_note.configure(text='  暂无截图')
            self.preview.create_text(w/2,h/2,text='等待游戏截图',font=(FONT,-16),fill='#abc4ca')
            return
        index=self.show_index%len(self.images)
        stamp=self.image_times[index] if self.image_times else ''
        self.shot_note.configure(text=f'   {index+1}/{len(self.images)}   {stamp}')
        if self.expanded:return
        image=cv2.imdecode(np.frombuffer(self.images[index],np.uint8),cv2.IMREAD_COLOR)
        scale=min(w/image.shape[1],h/image.shape[0])
        if scale<.02:return
        image=cv2.resize(image,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
        self.photo=tk.PhotoImage(data=cv2.imencode('.png',image)[1].tobytes())
        self.preview.create_image(w/2,h/2,image=self.photo)

    def following(self):
        if self.follow.get():self.text.see('end')

    def redraw_logs(self,*_):
        query=self.keyword.get().casefold()
        self.text.configure(state='normal')
        self.text.delete('1.0','end')
        for line,e in zip(self.logs,self.timeline):
            if query in line.casefold():self.text.insert('end',line+'\n',e['style'])
        self.following()
        self.text.configure(state='disabled')

    def note(self,msg,tag='',when=None,image=None):
        when=when or (dt.datetime.now(),time.monotonic())
        stamp=when[0].isoformat(timespec='milliseconds')
        elapsed=max(0,when[1]-self.started)
        msg=str(msg)
        if not tag:
            if any(s in msg for s in ('失败','错误','异常','报错','卡顿','FAIL','ERROR')):tag='error'
            elif '操作 ·' in msg or msg.startswith(('标注','确认')):tag='action'
            elif 'BBC' in msg or msg.startswith('连接'):tag='device'
            elif msg.startswith(('取帧','画面','截图')):tag='frame'
        line=f'{stamp[11:]}  +{elapsed:05.2f}s  {msg}'
        self.timeline.append(dict(time=stamp,elapsedMs=round(1000*elapsed),task=self.job_id,
                                  module=self.job_name,message=msg,style=tag))
        if image is not None:self.timeline[-1]['image']=image
        self.logs.append(line)
        if len(self.logs)>12000:
            del self.logs[:1000]
            del self.timeline[:1000]
            self.redraw_logs()
            return
        if self.keyword.get().casefold() not in line.casefold():return
        self.text.configure(state='normal')
        self.text.insert('end',line+'\n',tag)
        self.following()
        self.text.configure(state='disabled')

    def save(self):
        live_feedback_ui.Feedback(self.root,self.archive,self.note)

    def mark(self):
        if not self.archive.job:
            self.note('请先运行测试或开始跟踪。')
            return
        ref=self.image_refs[self.show_index] if self.image_refs and not self.expanded else None
        self.archive.incident('手动标记','测试者在此标记卡顿，请核对所选画面和前后步骤。',ref)
        self.note('已标记卡顿，后续测试不受影响。可随时导出反馈。','action')

    def show_image(self,png):
        ref=self.archive.preview(png)
        self.events.put(('image',(png,ref)))

    def ask(self,title,text):
        ready=threading.Event()
        answer=[]
        self.archive.pause(True)
        self.events.put(('ask',(title,text,ready,answer)))
        try:
            while not ready.wait(.1):
                if self.stop.is_set():return False
            accepted=bool(answer and answer[0])
            self.archive.log('玩家确认 · '+('同意' if accepted else '取消')+' · '+title)
            return accepted
        finally:self.archive.pause(False)

    def work(self,name,fn):
        if self.busy:return
        self.busy=True
        self.stop.clear()
        self.images.clear()
        self.image_times.clear()
        self.image_refs.clear()
        self.image_seq=0
        self.show_index=-1
        self.started=time.monotonic()
        self.job_id+=1
        self.job_name=name
        self.keyword.set('')
        self.follow.set(True)
        mode=self.selected.get() if name.startswith(('实操 · ','检查 · ')) else 'connection'
        self.archive.begin(self.job_id,name,mode,self.save_pics.get())
        self.paint()
        self.status.configure(text='正在执行 · '+name,fg=TEAL)
        self.note('— '+name+' —','good')
        for b in (self.run_btn,self.act_btn,self.launch_btn,self.check_btn,self.pic_box,self.watch_btn,self.team_btn,self.edit_btn,self.import_btn):
            b.configure(state='disabled')
        self.stop_btn.configure(state='normal')
        self.action_combo.configure(state='disabled')
        def run():
            def log(s):
                self.archive.log(s)
                self.events.put(('log',(str(s),(dt.datetime.now(),time.monotonic()))))
            error=False
            try:
                result=fn(log)
                text='已停止测试' if self.stop.is_set() else result or '本次测试已结束'
            except Exception as exc:
                frames=traceback.extract_tb(exc.__traceback__)[-7:]
                where=' → '.join(f'{Path(f.filename).name}:{f.lineno} {f.name}' for f in frames)
                if self.stop.is_set():
                    if str(exc) not in ('已取消实机测试。','已停止测试。','已请求暂停。','已取消。','已取消，未执行。'):
                        log('停止时异常 · '+type(exc).__name__+' · '+str(exc)+' · '+where)
                    text='已停止测试，请核对游戏当前状态。'
                else:
                    log('异常位置 · '+type(exc).__name__+' · '+where)
                    error=True
                    text=str(exc) or type(exc).__name__
            self.archive.finish(text,failed=error,stopped=self.stop.is_set())
            self.events.put(('error' if error else 'done',text))
        threading.Thread(target=run,daemon=False).start()

    def poll(self):
        self.archive.tick()
        for _ in range(100):
            if self.events.empty():break
            kind,data=self.events.get()
            if kind=='ask':
                title,text,ready,answer=data
                try:
                    if not self.stop.is_set():
                        answer.append(messagebox.askokcancel(title,text,parent=self.root,icon='warning',default='cancel'))
                finally:ready.set()
            elif kind=='log':self.note(data[0],when=data[1])
            elif kind=='notice':self.note(data,'error')
            elif kind=='image':
                self.image_seq+=1
                png,ref=data
                self.images.append(png)
                self.image_refs.append(ref)
                now=dt.datetime.now()
                self.image_times.append(now.strftime('%H:%M:%S'))
                if len(self.images)>24:
                    self.images.pop(0)
                    self.image_refs.pop(0)
                    self.image_times.pop(0)
                    if self.show_index>=0:self.show_index=max(0,self.show_index-1)
                self.note(f'截图 #{self.image_seq} · 预览最近 24 张，反馈单独记录' if self.save_pics.get() else
                          f'截图 #{self.image_seq} · 仅预览，未留存','frame',image=self.image_seq)
                self.paint()
            else:
                err=kind=='error'
                self.status.configure(text='请查看测试记录' if err else data,fg=ORANGE if err else TEAL)
                self.note(data,'error' if err else 'good')
                self.busy=False
                self.action_combo.configure(state='readonly')
                for b in (self.run_btn,self.act_btn,self.launch_btn,self.check_btn,self.pic_box,self.watch_btn,self.team_btn,self.edit_btn,self.import_btn):b.configure(state='normal')
                self.stop_btn.configure(state='disabled')
                if self.closing:
                    self.root.destroy()
                    return
        self.root.after(70,self.poll)

    def check(self):
        serial=self.serial.get().strip()
        def probe(log):
            with engine.exclusive():
                info=LiveConnection(log,self.stop.is_set,evidence=self.archive).probe(serial,preview=lambda a:self.show_image(encode(a)))
            for i in range(0,len(info['fields']),3):
                log('   ·   '.join(f'{k} {v}' for k,v in info['fields'][i:i+3]))
            if not info['ready']:raise RuntimeError(info['advice'])
            return '已连接  ·  BBC 第一标签页  /  '+info['serial']+'  /  1280×720'
        self.work('检查连接',probe)

    def launch(self):
        def begin(log):
            with engine.exclusive():
                info=LiveConnection(log,self.stop.is_set).start_bbc()
                log(info['note'])
                if not info.get('ready'):raise RuntimeError('请在 BBC 第一标签页连接模拟器。')
            return 'BBC 已就绪，请检查连接'
        self.work('启动 BBC 助战版',begin)

    def ai_options(self):
        if self.busy and self.selected.get()!='watch':
            self.note('请等本项结束后再打开 DeepSeek 设置。','action')
            return
        return live_ai.open_dialog(self.root)

    def execute(self,actual=False):
        if self.busy:return
        selected=self.selected.get()
        mode=PAIRS.get(selected) if actual else selected
        if not mode or ACTIONS[mode][2] is not actual:
            self.note('此项不支持该操作。','error')
            return
        target=''
        if mode in SERVANT or mode in ('ce','ce_view'):
            idx=self.matches.curselection()
            if not idx:
                self.archive.interface('未选目标 · '+ACTIONS[mode][0],True)
                self.note('请先点选目标。','error')
                return
            target=self.options[idx[0]]
        step=self.steps[self.part.current()] if self.steps and mode in PLAN and self.part.current()>=0 else None
        quest=self.quest.get().strip() if mode in ('ai_preview','ai_step') else ''
        if mode in ('quest_route','quest_step'):quest=self.daily_quest.get().strip()
        req=Request(mode,self.serial.get().strip(),target,self.src.get(),self.dst.get(),step,tuple(self.steps),tuple(self.feeds),quest)
        def test(log):
            return Session(log,self.stop.is_set,self.show_image,self.ask,evidence=self.archive).run(req)
        if (mode.startswith('offline_') or mode in ('watch','recent','sync_data'))!=self.expanded:self.expand()
        self.work(('实操 · ' if actual else '检查 · ')+ACTIONS[mode][0],test)

    def stop_job(self,*_):
        if self.busy:
            self.stop.set()
            self.archive.log('已请求停止。等待当前操作返回。')
            self.note('已请求停止，等待当前操作返回。已完成的操作不会自动撤销。')

    def close(self):
        if not self.busy:self.root.destroy()
        else:
            self.closing=True
            self.stop_job()


def main():
    if getattr(sys,'frozen',False):
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    if '--verify-live' in sys.argv:
        def report(msg):
            if sys.stdout:print(msg)
        def reject(*_):raise AssertionError('只读验证不允许操作')
        for key in ('page','script'):
            Session(report,lambda:False,lambda _:None,reject).run(Request(key))
        return
    root=tk.Tk()
    if '--self-check' in sys.argv:
        root.attributes('-alpha',0.0)
        panel=Panel(root,auto=False)
        root.update()
        keys_all=[x for _,keys in GROUPS for x in keys]
        assert len(set(keys_all))==len(keys_all) and set(keys_all)==set(ACTIONS)
        assert all(not ACTIONS[k][2] for _,keys in MENU for k in keys)
        for n,(_,keys) in enumerate(MENU):
            panel.group(n)
            for i in range(len(keys)):
                panel.action_combo.current(i)
                panel.pick()
                root.update_idletasks()
                assert bool(panel.act_btn.winfo_manager())==(keys[i] in PAIRS)
                assert panel.selected.get()==keys[i]
        live_editor.check_widgets(root)
        panel.images.append(cv2.imencode('.png',np.zeros((720,1280,3),np.uint8))[1].tobytes())
        panel.paint()
        assert panel.photo.width()>100
        root.destroy()
        return
    panel=Panel(root)
    root.bind('<Escape>',panel.stop_job)
    root.mainloop()


if __name__=='__main__':
    try:main()
    except Exception as exc:
        if '--verify-live' in sys.argv or '--self-check' in sys.argv:
            if sys.stderr:raise
            sys.exit(1)
        messagebox.showerror(TITLE,str(exc) or type(exc).__name__)
