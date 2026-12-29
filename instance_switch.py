"""Windows 手帐实例切换。新版本通过本机接口自行退出，旧版只允许关闭已核实的发布包。"""
import ctypes
from ctypes import wintypes as wt
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import socket

HOST='127.0.0.1'
ROUTE='/api/rotation'
CHANGED='运行中的手帐已变化，请重新打开本版。未关闭其他程序。'
BUSY='已有手帐正在周回、换队、选择目录或处理资源，请先完成或暂停任务。'
UNVERIFIED='无法核实旧手帐的身份或状态。请手动退出旧手帐，本次不会关闭其他程序。'

# SHA-256 of the unmodified Windows executables distributed before the handover API.
LEGACY={
    'cefc011fa80031fb317c6a5ba823e74e9440ce78d0039d0af36bf9e1d5f52bfe':'1.0.0-beta.1',
    'd78d3ad036caa425e026d24df104e236d6259ec284efe71d073de119fe3b7043':'1.0.0-beta.2',
    '30084b2882f8d0aae3145a6542bd53d3b914e8ce3050ddf7245e387be409a638':'1.0.0-beta.3',
    'eeb21166a9c95740fdf21eb6a6c420bbb675d588adb24bb5aa81940bd6b0302b':'1.0.0-beta.4',
    'b81a874ac0100780533a65bed4f7e0a155ab63d247846442d859b4a95d62b85f':'1.0.0-beta.5',
    'af5d493f049b9a5329f96e024ff39909532bbd298b7d3a1ab7fa76475370db93':'1.0.0-beta.6',
    'd05b08bdd9c9c849d9a433c488cae7240a8e803a7f2cc9f1758e6ac45ebac92a':'1.0.0-beta.7',
    'a51f482ce16e058a6b70c23909f23605b7ca239c7e8ec7321fedecd36d46e7fb':'1.0.0-beta.8',
    'd2287edd9a33aba92be19dda616165be1cc88a8c2975b0a5774defac7ecbd91b':'1.0.0-beta.9',
    '766f9832b047f78308845ff53a730929345368179b2c5f500e7686e6ba19e497':'1.0.0-beta.10',
    '56ac2099b8e85d9aa774c6b1296787ad0411fe03a6099f42892c6d1268d0672c':'1.0.0-beta.11',
    'fada31b309b26ecae6b4b33a3edb0f77ba6d68f11ad0234cd47ff7b25a1d4b02':'1.0.0-beta.12',
    '4dffe976d73cdc31ea0bf7e21c6e5424c33c51ea645808bc91e2f15a8f3d1314':'1.0.0-beta.13',
    'deeb57e585197ebbe90075a9f401eb55adf1be78dfc1ee3ed5e68e699a014983':'1.0.0-beta.14',
    '286ce3ee56e81932bc5e03efa2c5780c26b77d57e0f9c45d1a10b097e65ac3db':'1.0.0-beta.15',
    '22c71427bc34ed6be7d7e68c5d9598a0dec079f3c2ce973b2dc2fbb803619fa2':'1.0.0-beta.16',
    'e8e158e744070f72fd72ea7844fbcfbc0ef3b005df4f9439adf692687f6b4e21':'1.0.0-beta.17',
    '2552615d043ced655c3d24361843868a4d341b994aae5e90e32a4d249642297a':'1.0.0-beta.18',
    'e465efd69299c92aa647be5342ea2c87f9187db029c10ba6412173ff1d39670b':'1.0.0-beta.19',
    '2e0611cd16a50ba9937280e38695df637c0cf3ff11e96d28c1e45d3918061358':'1.0.0-beta.20',
    'e4ef99dacf39da0da01f666ece2904842abda13725a85ea43d07cb698fe5052e':'1.0.0-beta.21',
    'fc848f2d03470f51062eb3c9ca5573bee5ee3c486be9bce3721222c6ad9895f2':'1.0.0-beta.22',
    '2f9b7dc49e0c16f915e33321043ca5ac0491e4e1091d40f2a172632fe4d0b5d7':'1.0.0-beta.23',
    'a515bf8283f2e56f08e07004cb4be05fe93b7f6d150c5a114fac01d906eb9426':'1.0.0-beta.24',
    '730e910b81b4b8887214292c125afb24aac180176b2b86db8d0e83d1c3f780a5':'1.0.0-beta.25',
}


def ask(old,new,busy=False):
    """No implicit confirmation: Escape, window close and default focus all cancel."""
    import tkinter as tk
    root=tk.Tk()
    root.withdraw()
    result='cancel'
    def finish(value):
        nonlocal result
        result=value
        root.destroy()
    root.title('羁绊手帐 · 启动选择')
    root.resizable(False,False)
    root.configure(bg='#f3f7f7')
    root.protocol('WM_DELETE_WINDOW',lambda:finish('cancel'))
    root.bind('<Escape>',lambda e:finish('cancel'))
    body=tk.Frame(root,padx=26,pady=22,bg='white')
    body.pack(fill='x')
    def line(text,color='#365458',size=10,bold=False):
        tk.Label(body,text=text,justify='left',anchor='w',bg='white',fg=color,
                 font=('Microsoft YaHei UI',size,'bold' if bold else 'normal')).pack(fill='x',pady=4)
    line('已有羁绊手帐正在运行','#104640',14,True)
    line(f'正在运行　{old}\n本次打开　{new}')
    if busy:
        line('当前有任务或对话框未结束，暂时不能切换。\n可以打开已有手帐查看，或退出本次启动。')
    else:
        line('关闭窗口后，后台可能仍在运行。切换会保留已保存的设置和进度。\n请先保存尚未保存的修改。若旧页面仍开着，请一并关闭。')
    bar=tk.Frame(root,padx=22,pady=16,bg='#f3f7f7')
    bar.pack(fill='x')
    def button(title,action,primary):
        b=tk.Button(bar,text=title,command=lambda:finish(action),relief='flat',cursor='hand2',
                    font=('Microsoft YaHei UI',10,'bold'),padx=14,pady=7,
                    fg='white' if primary else '#155852',bg='#135a55' if primary else 'white')
        b.bind('<Return>',lambda e:finish(action))
        b.pack(side='left' if primary else 'right',padx=4)
        return b
    button('打开已有手帐' if busy else '关闭已有手帐，打开本手帐','show' if busy else 'switch',True)
    cancel=button('退出本次启动','cancel',False)
    root.update_idletasks()
    x=max(0,(root.winfo_screenwidth()-root.winfo_reqwidth())//2)
    y=max(0,(root.winfo_screenheight()-root.winfo_reqheight())//2)
    root.geometry(f'+{x}+{y}')
    root.deiconify()
    root.lift()
    root.attributes('-topmost',True)
    root.after(250,lambda:root.attributes('-topmost',False))
    cancel.focus_set()
    root.mainloop()
    return result


def owner(port):
    """Find the exact loopback listener, never select a process by name."""
    if os.name!='nt':raise RuntimeError(UNVERIFIED)
    table=ctypes.WinDLL('iphlpapi').GetExtendedTcpTable
    size=wt.DWORD(0)
    # TCP_TABLE_OWNER_PID_LISTENER, IPv4 MIB_TCPROW_OWNER_PID
    for _ in range(4):
        buf=ctypes.create_string_buffer(size.value) if size.value else None
        err=table(buf,ctypes.byref(size),False,socket.AF_INET,3,0)
        if err==122:continue
        if err or not buf:break
        import struct
        count=struct.unpack_from('<I',buf)[0]
        if 4+count*24>len(buf):break
        ids={pid for _,ip,p,pid in struct.iter_unpack('<I4sH10xI',buf.raw[4:4+count*24])
             if ip==socket.inet_aton(HOST) and socket.ntohs(p)==port}
        if len(ids)==1 and os.getpid() not in ids:return ids.pop()
        break
    raise RuntimeError(UNVERIFIED)


def legacy_window(pid):
    user=ctypes.WinDLL('user32')
    seen=[]
    callback=ctypes.WINFUNCTYPE(wt.BOOL,wt.HWND,wt.LPARAM)
    user.IsWindowVisible.argtypes=[wt.HWND]
    user.GetWindowThreadProcessId.argtypes=[wt.HWND,ctypes.POINTER(wt.DWORD)]
    @callback
    def check(hwnd,param):
        p=wt.DWORD()
        user.GetWindowThreadProcessId(hwnd,ctypes.byref(p))
        if p.value==pid and user.IsWindowVisible(hwnd):seen.append(hwnd)
        return True
    if not user.EnumWindows(check,0):raise RuntimeError(UNVERIFIED)
    return bool(seen)


def legacy(port,confirm=None):
    """Keep a handle to that exact process through the final state and identity checks."""
    pid=owner(port)
    k=ctypes.WinDLL('kernel32')
    k.OpenProcess.restype=wt.HANDLE
    k.CloseHandle.argtypes=[wt.HANDLE]
    k.QueryFullProcessImageNameW.argtypes=[wt.HANDLE,wt.DWORD,wt.LPWSTR,ctypes.POINTER(wt.DWORD)]
    k.WaitForSingleObject.argtypes=[wt.HANDLE,wt.DWORD]
    k.TerminateProcess.argtypes=[wt.HANDLE,wt.UINT]
    access=0x1000 | (0x100001 if confirm else 0)
    handle=k.OpenProcess(access,False,pid)
    if not handle:raise RuntimeError(UNVERIFIED)
    try:
        sid,ours=wt.DWORD(),wt.DWORD()
        if (not k.ProcessIdToSessionId(pid,ctypes.byref(sid)) or
                not k.ProcessIdToSessionId(os.getpid(),ctypes.byref(ours)) or sid.value!=ours.value):
            raise RuntimeError(UNVERIFIED)
        size=wt.DWORD(32768)
        path=ctypes.create_unicode_buffer(size.value)
        if not k.QueryFullProcessImageNameW(handle,0,path,ctypes.byref(size)):raise RuntimeError(UNVERIFIED)
        exe=Path(path.value)
        if exe.name.lower()!='bonddesk.exe' or not (0<exe.stat().st_size<64*1024*1024):
            raise RuntimeError(UNVERIFIED)
        version=LEGACY.get(hashlib.sha256(exe.read_bytes()).hexdigest())
        if not version:raise RuntimeError(UNVERIFIED)
        if confirm:
            confirm(version)
            if owner(port)!=pid or legacy_window(pid):raise RuntimeError(CHANGED)
            if not k.TerminateProcess(handle,0) or k.WaitForSingleObject(handle,4500)!=0:
                raise RuntimeError('无法确认旧手帐已退出，请检查原窗口。')
        return version
    finally:k.CloseHandle(handle)


class Peer:
    def __init__(self,port,session):
        self.closing=False
        self.port=port
        self.session=session
        self.token=session.read_text('ascii')
        if not re.fullmatch('[a-f0-9]{64}',self.token):raise RuntimeError(UNVERIFIED)
        # 先读取公开首页。若碰巧是其他服务，不把本机手帐会话交给它。
        conn=http.client.HTTPConnection(HOST,self.port,timeout=3)
        try:
            conn.request('GET','/')
            response=conn.getresponse()
            home=response.read(512*1024)
            if response.status!=200 or '羁绊手帐'.encode() not in home or b'actions.js' not in home:
                raise RuntimeError(UNVERIFIED)
        finally:conn.close()
        self.identity=self.probe()
        self.version,self.modern=self.identity
        if not self.modern and legacy(port)!=self.version:raise RuntimeError(UNVERIFIED)

    def request(self,op,**args):
        conn=http.client.HTTPConnection(HOST,self.port,timeout=4)
        try:
            conn.request('POST',ROUTE,json.dumps(dict(op=op,**args)),{
                'Content-Type':'application/json','Origin':f'http://{HOST}:{self.port}','X-Plan-Key':self.token})
            r=conn.getresponse()
            body=r.read(4*1024*1024)
            if op=='version' and r.status==400:return None
            if r.status==409:raise RuntimeError(BUSY)
            if r.status!=200:raise RuntimeError(CHANGED)
            return json.loads(body)
        finally:conn.close()

    def probe(self):
        if self.session.read_text('ascii')!=self.token:raise RuntimeError(CHANGED)
        nonce=secrets.token_hex(16)
        if self.request('instance',challenge=nonce)!=nonce:raise RuntimeError(UNVERIFIED)
        meta=self.request('version')
        if meta is None:return legacy(self.port),False
        if not isinstance(meta,dict) or not re.fullmatch(r'\d+\.\d+\.\d+[-.a-zA-Z0-9]*',str(meta.get('version',''))):
            raise RuntimeError(UNVERIFIED)
        return meta['version'],meta.get('handover')==1

    def busy(self):
        if self.modern:
            state=self.request('handover-status')
            self.closing=isinstance(state,dict) and state.get('closing') is True
            return not isinstance(state,dict) or state.get('idle') is not True
        if int(self.version.rsplit('.',1)[1])>=21:
            state=self.request('install-state')
            if not isinstance(state,dict) or state.get('busy') is not False:return True
        if legacy_window(owner(self.port)):return True
        state=self.request('state')
        return not isinstance(state,dict) or state.get('busy') is not False or bool(state.get('review'))

    def close(self):
        if self.modern:
            if self.probe()!=self.identity:raise RuntimeError(CHANGED)
            if self.request('handover',version=self.version)!={'closing':True}:raise RuntimeError(CHANGED)
        else:
            def confirm(version):
                if version!=self.version or self.probe()!=self.identity:raise RuntimeError(CHANGED)
                if self.busy():raise RuntimeError(BUSY)
            legacy(self.port,confirm)
