"""仅在内存中取帧。诊断只保留固定分类、字节数和实际尺寸。"""
from dataclasses import dataclass
import struct
import subprocess
import time

import cv2
import numpy as np

PNG=b'\x89PNG\r\n\x1a\n'
SIZE=(1280,720)
COMMANDS={
    'PNG': ('exec-out','screencap','-p'),
    'RAW': ('exec-out','screencap'),
    'Shell PNG': ('shell','screencap','-p')
}

class TemplateError(RuntimeError):
    pass

def template(path,source='识别资源',data=None):
    try:
        if data is None:
            data=path.read_bytes()
    except OSError:
        raise TemplateError(f'{source}图片缺失或无法读取（{path.name}），请检查目录或重新获取完整资源。') from None
    img=decode(data)
    if img is None:
        reason='为空' if not data else '损坏或格式不受支持'
        raise TemplateError(f'{source}图片{reason}（{path.name}），请重新解压对应完整包或重新获取资源。')
    return img

def decode(data):
    if not data:return None
    try:return cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_COLOR)
    except (cv2.error,ValueError,TypeError):return None

@dataclass(frozen=True)
class Attempt:
    mode:str
    count:int
    outcome:str
    size:tuple=()

    def summary(self):
        details='' if self.count<0 else f' {self.count} 字节'
        if self.size:details+=f' {self.size[0]}×{self.size[1]}'
        return self.mode+details+' '+self.outcome

class CaptureError(RuntimeError):
    def __init__(self,attempts):
        self.attempts=tuple(attempts)
        last=attempts[-1]
        if last.outcome=='尺寸不符':
            msg=f'实际截图为 {last.size[0]}×{last.size[1]}，请将模拟器设为 1280×720 横屏并重启游戏。'
        else:
            msg='截图失败。请检查模拟器调试开关，选择对应模拟器的 adb.exe，重连后再点「检查连接」。'
        super().__init__(msg+'（'+'，'.join(a.summary() for a in attempts)+'）')

def adb_read(adb,transport,*args,timeout=4):
    return subprocess.check_output([str(adb),'-s',transport,*map(str,args)],timeout=timeout,
           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stderr=subprocess.PIPE)

def parse(mode,data):
    if not data:return None,None,'返回为空',()
    if mode=='RAW':
        if len(data)<12:return None,None,'原始帧不完整',()
        w,h,fmt=struct.unpack_from('<III',data)
        offset=len(data)-w*h*4
        if offset not in (12,16) or fmt not in (1,2,5) or not w or not h:
            return None,None,'原始帧格式不支持',()
        if (w,h)!=SIZE:return None,None,'尺寸不符',(w,h)
        pixels=np.frombuffer(data,np.uint8,offset=offset).reshape(h,w,4)
        frame=cv2.cvtColor(pixels,cv2.COLOR_BGRA2BGR if fmt==5 else cv2.COLOR_RGBA2BGR)
        return None,frame,'通过',SIZE
    # 老版 shell 可能对二进制输出的每个 LF 额外加一个 CR。只在签名证实时还原。
    if mode=='Shell PNG' and data.startswith(PNG.replace(b'\n',b'\r\n')):
        data=data.replace(b'\r\n',b'\n')
    if not data.startswith(PNG) or len(data)<33 or data[12:16]!=b'IHDR':
        return None,None,'非 PNG 或数据不完整',()
    if not data.endswith(b'\0\0\0\0IEND\xaeB\x60\x82'):
        return None,None,'PNG 不完整',()
    dims=struct.unpack_from('>II',data,16)
    if dims!=SIZE:return None,None,'尺寸不符',dims
    frame=decode(data)
    if frame is None or frame.shape!=(720,1280,3):return None,None,'PNG 解码失败',()
    return data,frame,'通过',SIZE

class Capture:
    def __init__(self,read,cancelled=lambda:False):
        self.read=read
        self.cancelled=cancelled
        self.preferred='PNG'
        self.fast=True
        self.attempts=()

    def check(self):
        if self.cancelled():raise RuntimeError('已停止截图。')

    def get(self,peek=False):
        # 最多四次。只重试取帧，绝不重放点击或开战命令。
        first='RAW' if peek and self.fast else self.preferred
        modes=[first]+[k for k in COMMANDS if k!=first]
        if first=='PNG':modes.insert(1,'PNG')
        self.attempts=()
        tries=[]
        for i,mode in enumerate(modes):
            self.check()
            if i and modes[i-1]==mode:
                time.sleep(.16)
                self.check()
            data=None
            size=()
            frame=None
            try:
                data=self.read(*COMMANDS[mode])
                self.check()
                raw,frame,outcome,size=parse(mode,data)
            except subprocess.TimeoutExpired:outcome='超时'
            except (OSError,subprocess.SubprocessError):outcome='ADB 调用失败'
            except cv2.error:outcome='截图解码失败'
            self.check()
            tries.append(Attempt(mode,len(data) if data is not None else -1,outcome,size))
            self.attempts=tuple(tries)
            if outcome=='尺寸不符':break
            if frame is None:
                if mode=='RAW':self.fast=False
                continue
            if not peek or i:self.preferred=mode
            if raw is None and not peek:
                try:ok,encoded=cv2.imencode('.png',frame)
                except cv2.error:ok=False
                if not ok:raise RuntimeError('原始截图转换 PNG 失败，已暂停。')
                raw=encoded.tobytes()
            self.check()
            return raw,frame
        raise CaptureError(tries)
