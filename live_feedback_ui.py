"""在本机选择窗口和分享范围。用户另存 ZIP，不自动上传。"""
import datetime as dt
import os
import queue
import threading
import tkinter as tk
from tkinter import ttk,filedialog
import live_feedback as fb

_INK,_TEAL,_MUTED='#193342','#115c55','#536d79'
_FONT='Microsoft YaHei UI'


def _label(parent,text,color=_INK,size=14,bold=False):
    return tk.Label(parent,text=text,bg=parent['bg'],fg=color,font=(_FONT,-size,'bold' if bold else 'normal'),
                    anchor='w',justify='left',wraplength=502,bd=0)


def _button(parent,text,cmd,primary=False):
    b=tk.Button(parent,text=text,command=cmd,fg='white' if primary else _TEAL,
                bg=_TEAL if primary else '#e5f1f0',font=(_FONT,-14,'bold'),
                bd=0,padx=14,pady=7,relief='flat',cursor='hand2',activebackground='#c4dfdb')
    return b


class Feedback(tk.Toplevel):
    def __init__(self,parent,archive,note):
        super().__init__(parent)
        self.withdraw()
        self.title('导出测试反馈')
        self.transient(parent)
        self.configure(bg='white')
        self.resizable(False,False)
        self.note=note
        self.archive=archive
        self.saving=False
        self.protocol('WM_DELETE_WINDOW',self.close)
        self.bind('<Escape>',lambda _:self.close())
        box=tk.Frame(self,bg='white',padx=22,pady=17)
        box.pack(fill='both')
        _label(box,'导出测试反馈',_TEAL,20,True).pack(fill='x')
        _label(box,'选择复现问题的那次窗口。每份反馈覆盖该窗口的全部测试项目。',_MUTED,13).pack(fill='x',pady=(4,14))
        try:items=fb.sessions()
        except (ValueError,OSError):items=[]
        self.ids=[archive.session]+[key for key in items if key!=archive.session]
        values=[]
        for i,key in enumerate(self.ids):
            stamp=key[:4]+'-'+key[4:6]+'-'+key[6:8]+'  '+key[9:11]+':'+key[11:13]+':'+key[13:15]
            if i==0:extra=f'  ·  {archive.issues} 条异常线索或标记'
            else:
                try:extra='  ·  '+fb.last_module(key)
                except (OSError,ValueError):extra=''
            values.append(('当前窗口   ' if i==0 else '历史窗口   ')+stamp+extra)
        self.select=ttk.Combobox(box,state='readonly',font=(_FONT,-14),width=53,values=values)
        self.select.pack(fill='x',ipady=4)
        self.select.current(0)
        self.attach=tk.BooleanVar(self,True)
        self.check=tk.Checkbutton(box,text='随包附上已留存的游戏画面和操作标注',font=(_FONT,-15,'bold'),
                   bg='white',fg=_INK,variable=self.attach,bd=0,activebackground='white',anchor='w')
        self.check.pack(fill='x',pady=(18,6))
        _label(box,'包含故障索引、操作时间线、BBC 状态和识别记录。卡顿期间也能导出，稍后出现的新记录需重新导出。',_MUTED,13).pack(fill='x')
        _label(box,'仅保存到本机。游戏截图可能包含昵称、好友和库存，请在分享前查看报告。取消勾选可以只导出文字。','#95450b',13).pack(fill='x',pady=(8,6))
        self.status=_label(box,'完整解压后打开「打开测试报告.html」查看问题。',_TEAL,14)
        self.status.configure(height=3)
        self.status.pack(fill='x')
        buttons=tk.Frame(box,bg='white')
        buttons.pack(fill='x')
        self.ok=_button(buttons,'保存反馈包',self.start,True)
        self.ok.pack(side='right')
        self.back=_button(buttons,'关闭',self.close)
        self.back.pack(side='right',padx=8)
        if archive.ready:
            _button(buttons,'本机记录目录',self.browse).pack(side='left')
        self.update_idletasks()
        x=parent.winfo_rootx()+(parent.winfo_width()-self.winfo_reqwidth())//2
        y=parent.winfo_rooty()+(parent.winfo_height()-self.winfo_reqheight())//2
        self.geometry(f'+{max(0,x)}+{max(0,y)}')
        self.deiconify()
        self.grab_set()

    def close(self):
        if not self.saving:self.destroy()

    def browse(self):
        try:os.startfile(fb._root())
        except (ValueError,OSError):self.status.configure(text='本机反馈目录暂时不可用。')

    def start(self):
        if self.saving:return
        key=self.ids[self.select.current()]
        path=filedialog.asksaveasfilename(parent=self,defaultextension='.zip',filetypes=[('ZIP','*.zip')],
                 initialfile='手帐测试反馈-'+key[:15]+'-'+dt.datetime.now().strftime('%H%M%S')+'.zip')
        if not path:return
        self.saving=True
        for b in (self.select,self.ok,self.back,self.check):b.configure(state='disabled')
        self.status.configure(text='正在写入时间线和已选画面，请稍候…',fg=_TEAL)
        include=self.attach.get()
        done=queue.Queue()
        def write():
            try:done.put(self.archive.export(path,key,include))
            except Exception:done.put(None)
        threading.Thread(target=write,daemon=False).start()
        def poll():
            if done.empty():
                self.after(100,poll)
                return
            result=done.get()
            self.saving=False
            self.select.configure(state='readonly')
            for b in (self.ok,self.back,self.check):b.configure(state='normal')
            if result is None:
                self.status.configure(text='导出没有完成，请检查原记录是否仍在、保存位置权限和可用空间。',fg='#ac362a')
                return
            count,pics,missing=result
            text=f'已导出 {count} 条问题线索和 {pics} 张不同画面。'
            if missing:text+=f'有 {missing} 处缺图，详情见报告。'
            if not include:text+='本次仅导出文字。'
            self.status.configure(text=text,fg=_TEAL)
            self.note(text+'请解压后查看「打开测试报告.html」。','good')
        self.after(100,poll)
