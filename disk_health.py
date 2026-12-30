"""只读检查手帐用到的本地卷。空间提示不参与启动或恢复决策。"""
from pathlib import Path
import os
import shutil

import deskcfg as dc


_LOW = 2 * 1024**3


def _local(anchor):
    if os.name != 'nt':
        return anchor == '/'
    # 不访问 UNC、映射网络盘、失效盘或可移动介质的空读卡器。
    if len(anchor) != 3 or anchor[1:] != ':\\' or not anchor[0].isalpha():
        return False
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(anchor) in (2, 3, 6)


def warnings() -> list[str]:
    """每个本地卷最多一条提醒。路径和盘符以外的设备标识不写入消息。"""
    volumes = {}
    for label, source in (('手帐', lambda: dc.ROOT), ('存档和日志', lambda: dc.USER),
                          ('BBC', lambda: dc.path('bbc')), ('ADB', lambda: dc.path('adb'))):
        try:
            anchor = Path(source()).anchor.upper()
            if anchor:
                volumes.setdefault(anchor, []).append(label)
        except (ValueError, OSError, TypeError, RuntimeError):
            continue
    notes = []
    for anchor, labels in volumes.items():
        try:
            if not _local(anchor):
                continue
            free = shutil.disk_usage(anchor).free
        except (ValueError, OSError, AttributeError):
            continue
        if free < _LOW:
            drive = anchor[:2] if os.name == 'nt' else anchor
            notes.append(f'磁盘空间不足 · {drive}（{"、".join(labels)}）仅剩 {free//1024**2:,} MiB，'
                         '建议清理至 2 GiB 以上，以免存档或截图写入失败。')
    return notes
