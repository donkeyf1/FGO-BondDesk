"""只唤醒任务开始时已绑定的本机 MuMu，不重启进程，不向游戏发输入。

调用方负责确认当前任务仍在运行、未要求暂停、设备未切换且已持续失联。
Windows 线程状态不能区分操作者主动挂起和意外挂起，不能单凭画面停顿调用。
"""
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
import os
from pathlib import PureWindowsPath
import re
import struct
import time

from instance_switch import owner


@dataclass(frozen=True)
class Binding:
    port: int
    pid: int
    created: int
    image: str


def _uniform_suspend_count(pid,tids):
    """驱动等待中的线程可能已经挂起，但 WaitReason 仍为 Executive。"""
    k=c.WinDLL('kernel32',use_last_error=True)
    k.OpenThread.argtypes=[w.DWORD,w.BOOL,w.DWORD]
    k.OpenThread.restype=w.HANDLE
    k.GetProcessIdOfThread.argtypes=[w.HANDLE]
    k.GetProcessIdOfThread.restype=w.DWORD
    k.CloseHandle.argtypes=[w.HANDLE]
    query=c.WinDLL('ntdll').NtQueryInformationThread
    query.argtypes=[w.HANDLE,w.ULONG,c.c_void_p,w.ULONG,c.POINTER(w.ULONG)]
    query.restype=w.LONG
    for tid in tids:
        h=k.OpenThread(0x0800,False,tid)  # THREAD_QUERY_LIMITED_INFORMATION
        if not h:return None
        try:
            count=w.ULONG()
            if (k.GetProcessIdOfThread(h)!=pid or
                    query(h,35,c.byref(count),c.sizeof(count),None)!=0):return None
            if count.value!=1:return False
        finally:k.CloseHandle(h)
    return True


def _parse_state(buf, size, binding, *, verify_counts=None):
    # Windows x64 SYSTEM_PROCESS_INFORMATION / SYSTEM_THREAD_INFORMATION。
    # 校验记录边界、创建时间和每个线程的所属进程，结构不符一律放弃。
    offset=0
    while offset+256<=size<=len(buf):
        step,count=struct.unpack_from('<II',buf,offset)
        end=offset+step if step else size
        if end>size or end<offset+256 or step%8:return None
        pid=struct.unpack_from('<Q',buf,offset+80)[0]
        if pid==binding.pid:
            created=struct.unpack_from('<Q',buf,offset+32)[0]
            if created!=binding.created or not count or offset+256+80*count>end:return None
            tids=set()
            suspended=0
            for i in range(count):
                pos=offset+256+i*80
                process,tid=struct.unpack_from('<QQ',buf,pos+40)
                state,reason=struct.unpack_from('<II',buf,pos+68)
                if process!=pid or not tid or tid in tids or state>9:return None
                tids.add(tid)
                # Waiting, Suspended / WrSuspended。普通阻塞、空闲和混合状态均不恢复。
                if state==5 and reason in (5,12):suspended+=1
            if not suspended:return False
            if verify_counts is None:return suspended==count
            # 必须逐个核对同一批线程，不依据部分线程或多数票恢复。
            return verify_counts(binding.pid,tids)
        if not step:break
        offset=end
    return None


def _state(binding):
    query=c.WinDLL('ntdll').NtQuerySystemInformation
    query.argtypes=[w.ULONG,c.c_void_p,w.ULONG,c.POINTER(w.ULONG)]
    query.restype=w.LONG
    size=1024*1024
    for _ in range(4):
        if size>64*1024*1024:return None
        data=c.create_string_buffer(size)
        used=w.ULONG()
        status=query(5,data,size,c.byref(used))  # SystemProcessInformation
        if status==0:return _parse_state(data,used.value,binding,verify_counts=_uniform_suspend_count)
        if status & 0xffffffff!=0xc0000004:return None
        size=max(size*2,used.value+65536)
    return None


@contextmanager
def _verified(port, expected=None, *, resume=False):
    if os.name!='nt' or c.sizeof(c.c_void_p)!=8:raise OSError()
    pid=owner(port)
    if expected is not None and pid!=expected.pid:raise OSError()
    k=c.WinDLL('kernel32',use_last_error=True)
    k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD]
    k.OpenProcess.restype=w.HANDLE
    k.CloseHandle.argtypes=[w.HANDLE]
    k.ProcessIdToSessionId.argtypes=[w.DWORD,c.POINTER(w.DWORD)]
    k.GetProcessTimes.argtypes=[w.HANDLE]+[c.POINTER(w.FILETIME)]*4
    k.CheckRemoteDebuggerPresent.argtypes=[w.HANDLE,c.POINTER(w.BOOL)]
    k.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,c.POINTER(w.DWORD)]
    # PROCESS_QUERY_INFORMATION，恢复前才申请 PROCESS_SUSPEND_RESUME。
    handle=k.OpenProcess(0x0400 | (0x0800 if resume else 0),False,pid)
    if not handle:raise OSError()
    try:
        session,ours=w.DWORD(),w.DWORD()
        debug=w.BOOL()
        if (not k.ProcessIdToSessionId(pid,c.byref(session)) or
                not k.ProcessIdToSessionId(os.getpid(),c.byref(ours)) or session.value!=ours.value or
                not k.CheckRemoteDebuggerPresent(handle,c.byref(debug)) or debug.value):raise OSError()
        size=w.DWORD(32768)
        buf=c.create_unicode_buffer(size.value)
        if not k.QueryFullProcessImageNameW(handle,0,buf,c.byref(size)):raise OSError()
        path=PureWindowsPath(buf.value.casefold())
        if path.name!='mumuvmmheadless.exe' or path.parent.name!='hypervisor':raise OSError()
        created,exit_time,kernel,user=(w.FILETIME() for _ in range(4))
        if not k.GetProcessTimes(handle,*(c.byref(t) for t in (created,exit_time,kernel,user))):raise OSError()
        ticks=(created.dwHighDateTime<<32)|created.dwLowDateTime
        found=Binding(port,pid,ticks,str(path))
        if not ticks or (expected is not None and found!=expected):raise OSError()
        yield found,handle
    finally:
        k.CloseHandle(handle)


_UNAVAILABLE=(OSError,RuntimeError,AttributeError,ValueError,struct.error,c.ArgumentError)


def bind(serial):
    """健康时预绑定。拒绝远程、代理、多义、已挂起及无法确认的进程。"""
    if not isinstance(serial,str):return None
    match=re.fullmatch(r'(?:127\.0\.0\.1|localhost):([1-9][0-9]{0,4})',serial)
    if not match or int(match[1])>65535:return None
    try:
        with _verified(int(match[1])) as (binding,_):
            if _state(binding) is False:return binding
    except _UNAVAILABLE:
        pass
    return None


def is_suspended(binding):
    """True 表示所有线程被挂起，None 表示无法证实目标身份或状态。"""
    if not isinstance(binding,Binding):return None
    try:
        with _verified(binding.port,binding):
            return _state(binding)
    except _UNAVAILABLE:
        return None


def _resume(handle):
    resume=c.WinDLL('ntdll').NtResumeProcess
    resume.argtypes=[w.HANDLE]
    resume.restype=w.LONG
    return resume(handle)==0


def try_resume(binding, *, eligible, log):
    """仅请求一次解除挂起。成功不代表设备已就绪，调用方还需重新取帧。"""
    if not isinstance(binding,Binding) or not eligible() or is_suspended(binding) is not True:
        return False
    time.sleep(.6)
    if not eligible():return False
    try:
        with _verified(binding.port,binding,resume=True) as (_,handle):
            if _state(binding) is not True or owner(binding.port)!=binding.pid or not eligible():
                return False
            sent=_resume(handle)
    except _UNAVAILABLE:
        sent=False
    if sent:
        log('当前 MuMu 实例的所有线程持续挂起，已请求解除挂起，等待重新读取游戏画面。')
    else:
        log('无法确认或解除当前 MuMu 实例的挂起，未重启模拟器。')
    return sent
