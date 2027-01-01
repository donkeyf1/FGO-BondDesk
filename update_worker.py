"""Small, offline Windows updater. Only switch the seven shipped paths in our own directory."""
import ctypes
import os
from pathlib import Path
import re
import subprocess
import sys
import time

EXE = 'BondDesk.exe'
HELPER = 'BondDeskUpdate.exe'
ENTRIES = ('runtime', 'notices', 'LICENSE', 'NOTICE.txt', '使用说明.txt', '首装自检.cmd', EXE)
PREFIX = '.bonddesk-update-'
CONTEXT = 'BONDDESK_UPDATE_CONTEXT'
PARENT = 'BONDDESK_UPDATE_PARENT'


def child_env():
    # The worker, preflight process and replacement app must not inherit a PyInstaller extraction.
    env = {k:v for k,v in os.environ.items()
           if not k.startswith('_PYI_') and k not in ('_MEIPASS2', CONTEXT, PARENT)}
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    return env


def linked(p):
    return p.is_symlink() or p.is_junction()


def move(src, dst):
    """Antivirus and the old process may briefly hold a loaded file after shutdown."""
    until = time.monotonic() + 6
    while True:
        try:
            if linked(src) or linked(dst) or dst.exists():
                raise FileExistsError('Unsafe update destination')
            src.rename(dst)
            return
        except PermissionError:
            if time.monotonic() >= until:
                raise
            time.sleep(.15)


def switch_files(root, stage, start):
    """Keep the installation directory, sibling BBC folders, profiles and user files intact."""
    incoming, backup = stage/'new', stage/'old'
    if stage.parent != root or not re.fullmatch(re.escape(PREFIX) + r'[a-f0-9]{32}', stage.name):
        raise ValueError('Unexpected workspace')
    if any(linked(p) for p in (root, stage, incoming, backup)) or backup.exists():
        raise ValueError('Unexpected link or backup')
    originals, installed = [], []
    try:
        if set(p.name for p in incoming.iterdir()) != set(ENTRIES):
            raise ValueError('Incomplete payload')
        for name in ENTRIES:
            if linked(root/name) or linked(incoming/name):
                raise ValueError('Linked component')
            if (incoming/name).is_dir() != (name in ('runtime','notices')):
                raise ValueError('Component type')
        backup.mkdir()
        # Remove the launcher first and restore it last. Never mix two generations at startup.
        for name in reversed(ENTRIES):
            if (root/name).exists():
                move(root/name, backup/name)
                originals.append(name)
        for name in ENTRIES:
            move(incoming/name, root/name)
            installed.append(name)
        if start('updated'):
            return 'updated'
    except (OSError, ValueError):
        pass
    for name in reversed(installed):
        move(root/name, incoming/name)
    for name in reversed(originals):
        move(backup/name, root/name)
    if not start('restored'):
        raise RuntimeError('Old installation restored but cannot start')
    return 'restored'


def _parent(pid, root):
    """Open only the caller at this installation. We never terminate the old process."""
    from ctypes import wintypes as wt
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wt.HANDLE,wt.DWORD,wt.LPWSTR,ctypes.POINTER(wt.DWORD)]
    kernel.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    handle = kernel.OpenProcess(0x100000 | 0x1000, False, pid)
    if not handle:
        raise OSError('Cannot observe parent')
    path = ctypes.create_unicode_buffer(32768)
    size = wt.DWORD(len(path))
    if (not kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size))
            or Path(path.value).resolve() != (root/EXE).resolve()):
        kernel.CloseHandle(handle)
        raise ValueError('Unexpected parent')
    return kernel, handle


def _boot(root, stage, context, status):
    env = child_env()
    env[CONTEXT] = context + ':' + status
    marker = stage / (status + '.ready')
    if marker.exists() or linked(marker):
        raise ValueError('Unexpected marker')
    proc = subprocess.Popen([str(root/EXE)], cwd=root, env=env, close_fds=True,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    # The new app only announces readiness after loading its profile and binding its original port.
    end = time.monotonic() + 55
    while time.monotonic() < end:
        if marker.is_file():
            return True
        if proc.poll() is not None:
            return False
        time.sleep(.12)
    if marker.is_file():
        return True
    # Only this newly spawned, not-yet-ready candidate can time out here.
    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=10)
    return False


def main():
    parts = os.environ.pop(CONTEXT, '').split(':')
    pid = os.environ.pop(PARENT, '')
    if (not getattr(sys, 'frozen', False) or os.name != 'nt' or not pid.isdecimal()
            or len(parts) != 2 or not re.fullmatch('[a-f0-9]{32}',parts[0])
            or not re.fullmatch('[a-f0-9]{64}',parts[1])):
        return 2
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    me = Path(sys.executable).resolve()
    stage = me.parent
    root = stage.parent
    if (me.name != HELPER or stage.name != PREFIX + parts[0] or linked(stage)
            or linked(root) or linked(root/EXE) or not (root/EXE).is_file()):
        return 3
    kernel, handle = _parent(int(pid), root)
    try:
        (stage/'waiting').touch(exist_ok=False)
        deadline = time.monotonic() + 60
        while kernel.WaitForSingleObject(handle, 150) != 0:
            if (stage/'abort').exists() or time.monotonic() > deadline:
                return 4
        if (stage/'abort').exists() or not (stage/'commit').is_file():
            return 4
    finally:
        kernel.CloseHandle(handle)
    try:
        switch_files(root, stage, lambda status: _boot(root, stage, ':'.join(parts), status))
        (stage/'finished').touch(exist_ok=False)
        return 0
    except Exception:
        ctypes.windll.user32.MessageBoxW(0, '手帐更新未完成。请保留备份并重新打开原程序。'
            '\n账号、设置和进度仍在原用户目录。\n更新目录 ' + str(stage), '羁绊手帐 · 更新未完成', 0x10)
        return 5


if __name__ == '__main__':
    sys.exit(main())
