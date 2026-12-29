"""只读关联手帐事件指向的截图。不扫描其他图片，不向设备请求额外画面。"""
from datetime import datetime
import os
import stat
import struct
import zlib

import cv2
import numpy as np

import diagnostics as diag

_EVENTS = ('卡顿', '报错', '异常恢复', '任务暂停')
_PAGES = {'confirm':'队伍确认', 'edit':'队伍编制', 'arrange':'调位', 'sv':'从者选择',
          'ce':'通常礼装', 'reward':'报酬礼装', 'dialog':'冠位礼装', 'transfer':'转移礼装',
          'recovery':'恢复现场'}
# diagnostics._detail_image 只会导出这六种区域。其余均为完整游戏帧。
_CROPS = {(430,677), (880,510), (984,658), (1165,608), (1260,450), (878,490)}
_FRAMES = {(1280,720)}


def _png(raw, crop):
    """验证 OpenCV 生成的 RGB PNG。排除错误扩展名、私有附加数据和异常尺寸。"""
    if not raw.startswith(b'\x89PNG\r\n\x1a\n'):
        return None
    pos = 8
    pixels = False
    size = None
    while pos + 12 <= len(raw):
        n, kind = struct.unpack_from('>I4s', raw, pos)
        end = pos+8+n
        if end+4 > len(raw) or zlib.crc32(raw[pos+4:end]) != struct.unpack_from('>I', raw, end)[0]:
            return None
        if pos == 8:
            if kind != b'IHDR' or n != 13 or raw[pos+16:end] != b'\x08\x02\0\0\0':
                return None
            size = struct.unpack_from('>II',raw,pos+8)
            if size not in (_CROPS if crop else _FRAMES):
                return None
        elif kind == b'IDAT':
            pixels = True
        elif kind == b'IEND' and n == 0 and pixels and end+4 == len(raw):
            image = cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
            if image is not None and image.shape[:2] == size[::-1]:
                return image
            return None
        else:
            return None
        pos = end+4
    return None


def _read(name, event, crop):
    """只接受主程序原目录中的普通文件，且图片类型、时间、局部图任务号一致。"""
    if not isinstance(name,str) or not name.isascii():
        return None
    if crop:
        if (event['event'] != '任务暂停' or not diag._CROP.fullmatch(name)
                or name[-12:-4] != event.get('task')):
            return None
    elif not (diag._PHOTO.fullmatch(name) or event['event']=='异常恢复' and diag._RECOVERY.fullmatch(name)):
        return None
    when = datetime.strptime(name.split('-',1)[1][:15],'%Y%m%d-%H%M%S')
    # 截图批次写完才写入事件，可能跨分钟或午夜。
    stamp = datetime.fromisoformat(event['time'])
    if abs((stamp-when).total_seconds()) > 120:
        return None
    base = diag.dc.USER
    root = base/'diagnostics'
    if (base.is_symlink() or base.is_junction() or root.is_symlink() or root.is_junction()
            or root.resolve(strict=True).parent != base.resolve(strict=True)):
        return None
    if (root/('no-detail' if crop else 'no-frame')).exists():
        return None
    path = root/name
    meta = path.lstat()
    if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1
            or getattr(meta,'st_file_attributes',0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not 0 < meta.st_size <= diag._PHOTO_MAX or path.resolve(strict=True).parent != root.resolve()):
        return None
    with path.open('rb') as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(meta,opened) or opened.st_nlink != 1 or opened.st_size != meta.st_size:
            return None
        raw = stream.read(diag._PHOTO_MAX+1)
    if len(raw) != meta.st_size:
        return None
    img = _png(raw,crop)
    if img is not None:
        return raw,img
    return None


def _mark(img,marks):
    if not isinstance(marks,list):
        return None
    marked = False
    for mark in marks[:4]:
        if type(mark) is not dict:
            continue
        pts,seq = mark.get('xy'),mark.get('seq')
        if (type(seq) is not int or not 0 < seq < 1000000000
                or type(pts) is not list or len(pts) not in (2,4)
                or any(type(x) is not int or not 0 <= x < (720 if i%2 else 1280) for i,x in enumerate(pts))):
            continue
        marked = True
        start = tuple(pts[:2])
        label = min(pts[0]+24,1100), max(pts[1]-18,31)
        for width,colour in ((8,(255,255,255)),(4,(74,52,232) if mark.get('sent') is True else (0,160,240))):
            cv2.circle(img,start,22,colour,width,cv2.LINE_AA)
            if len(pts)==4 and pts[:2]!=pts[2:]:
                cv2.arrowedLine(img,start,tuple(pts[2:]),colour,width,cv2.LINE_AA,tipLength=.10)
            cv2.putText(img,'#'+str(seq),label,cv2.FONT_HERSHEY_SIMPLEX,.8,colour,width-2,cv2.LINE_AA)
    if marked:
        ok,encoded=cv2.imencode('.png',img,[cv2.IMWRITE_PNG_COMPRESSION,2])
        if ok:return encoded.tobytes()
    return None


def collect(event):
    """返回事件对应的 (安全标签, PNG 内容) 列表和缺失的源图数。"""
    if type(event) is not dict or event.get('event') not in _EVENTS:
        return [],0
    frames = event.get('frames')
    if not isinstance(frames,list):frames=[]
    # 主程序保存最多 5 帧、4 个操作前帧和 1 个恢复现场。局部图单独关联。
    entries = [(p,False) for p in frames[:10]]
    if event.get('detailImage'):
        entries.append(({'file':event['detailImage']},True))
    images=[]
    missing=max(0,len(frames)-10)
    for pic,crop in entries:
        try:
            loaded=_read(pic.get('file'),event,crop) if isinstance(pic,dict) else None
        except (OSError,RuntimeError,TypeError,KeyError,ValueError,OverflowError,cv2.error):
            loaded=None
        if not loaded:
            missing+=1
            continue
        raw,img=loaded
        if crop:
            images.append(('主程序 · 局部图',raw))
            continue
        page=pic.get('page')
        scene=_PAGES.get(page,'游戏画面') if isinstance(page,str) else '游戏画面'
        age=pic.get('ageMs')
        when=f' · 事件前 {age} 毫秒' if type(age) is int and 0<=age<=30000 else ''
        label='主程序 · '+scene+when
        images.append((label+' · 原图',raw))
        try:marked=_mark(img,pic.get('marks'))
        except cv2.error:marked=None
        if marked:images.append((label+' · 操作标注',marked))
    return images,missing
