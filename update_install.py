"""Prepare a verified, local upgrade; do not stop the running copy until checks pass."""
from __future__ import annotations

import hashlib
import json
import ntpath
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import threading
import time
import zipfile

from update_worker import EXE, HELPER, ENTRIES, PREFIX, CONTEXT, PARENT, child_env, linked

MAX_BYTES = 2 * 1024**3
MAX_FILES = 25000
INDEX = 'runtime/install-map.json'
REQUIRED = {EXE, 'runtime/build-id.txt', 'runtime/web/index.html', 'runtime/' + HELPER, INDEX}
ID = re.compile(r'[a-f0-9]{32}')


class InstallError(RuntimeError):
    """Actionable, public explanation. Do not include user paths or credentials."""


class PackageChanged(InstallError):
    """A missing or changed cached package needs a new download, not another install."""


def _contents(z):
    members, keys = [], set()
    size = 0
    for item in z.infolist():
        path = item.orig_filename
        if item.is_dir():
            path = path[:-1]
        parts = path.split('/')
        if (len(parts) > 32 or len(path) > 240 or parts[0] != 'BondDesk'
                or any(not s or s in ('.','..') or s.endswith(('.', ' ')) or ntpath.isreserved(s)
                       or any(c in s for c in '\\:\x00') for s in parts)
                or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFDIR, stat.S_IFREG)
                or item.external_attr & 0x400 or item.flag_bits & 1):
            raise InstallError('更新包包含不支持的文件或路径，已取消。')
        if len(parts) == 1 and item.is_dir():
            continue
        if (len(parts) < 2 or parts[1] not in ENTRIES or
                (parts[1] not in ('runtime', 'notices') and (len(parts) != 2 or item.is_dir()))):
            raise InstallError('更新包目录结构不匹配，请从发布页获取完整包。')
        rel = '/'.join(parts[1:])
        if rel.casefold() in keys:
            raise InstallError('更新包包含重名文件，已取消。')
        keys.add(rel.casefold())
        if not item.is_dir():
            members.append((item, rel))
            size += item.file_size
        if len(keys) > MAX_FILES or size > MAX_BYTES:
            raise InstallError('更新包超出解压限制，已取消。')
    files = {rel for _,rel in members}
    if not REQUIRED.issubset(files) or {n.split('/')[0] for n in files} != set(ENTRIES):
        raise InstallError('更新包缺少程序组件，请从发布页获取 Windows 完整包。')
    return members, size


def _stock(folder):
    """Do not discard a previous copy containing custom or modified files."""
    index = folder / INDEX
    try:
        if not index.is_file() or linked(index) or index.stat().st_size > 8*1024**2:
            return False
        files = json.loads(index.read_text('utf8'))
        if not isinstance(files, dict) or not files:
            return False
        for walk in folder.rglob('*'):
            if linked(walk):
                return False
            if walk == index or walk.is_dir():
                continue
            key = walk.relative_to(folder).as_posix()
            if key not in files or not walk.is_file():
                return False
            with walk.open('rb') as fp:
                if hashlib.file_digest(fp, 'sha256').hexdigest() != files.pop(key):
                    return False
        return not files
    except (OSError, ValueError, RecursionError):
        return False


def unpack(package, digest, size, incoming):
    # Hash and extract from the same open file. Do not rely on the earlier download check.
    if (linked(package.parent) or linked(package) or not package.is_file()
            or package.stat().st_nlink != 1 or not re.fullmatch('[a-f0-9]{64}',digest)):
        raise PackageChanged('更新包已移动或不再可用，请重新下载。')
    with package.open('rb') as fp:
        if (os.fstat(fp.fileno()).st_size != size
                or hashlib.file_digest(fp, 'sha256').hexdigest() != digest):
            raise PackageChanged('下载后文件发生变化，未重启。请打开文件夹移走旧文件后重新下载。')
        with zipfile.ZipFile(fp) as z:
            members, total = _contents(z)
            if shutil.disk_usage(incoming.parent).free < total + 96*1024**2:
                raise InstallError('安装盘可用空间不足，请清理空间后重试。')
            incoming.mkdir()
            for item, rel in members:
                target = incoming/rel
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.resolve().is_relative_to(incoming):
                    raise InstallError('更新暂存目录异常。')
                with z.open(item) as reader, target.open('xb') as writer:
                    shutil.copyfileobj(reader, writer, 512*1024)
                if target.stat().st_size != item.file_size:
                    raise InstallError('解压不完整，请重新下载。')
    if not _stock(incoming):
        raise InstallError('新版文件清单与解压内容不符，未重启。')


def _private(stage, root):
    return (stage.parent == root and stage.name.startswith(PREFIX) and
            ID.fullmatch(stage.name[len(PREFIX):]) and not linked(stage)
            and stage.resolve().parent == root.resolve())


def _discard(stage, root):
    if not _private(stage, root):
        return
    # Never remove a backup with user additions, or a partially restored installation.
    old = stage/'old'
    if old.exists() and (linked(old) or not (stage/'finished').is_file()
                         or (any(old.iterdir()) and not _stock(old))):
        return
    shutil.rmtree(stage)


def _preflight(incoming, version):
    home = incoming.parent/'check-profile'
    home.mkdir()
    env = child_env()
    env.update(LOCALAPPDATA=str(home), DEEPSEEK_API_KEY='')
    result = subprocess.run([str(incoming/EXE), '--self-check', '--empty-profile', '--check-version', version],
                            cwd=incoming, env=env, timeout=100, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode != 0:
        raise InstallError('新版启动自检未通过，已保留当前版本。请重试或打开下载目录。')


class Handoff:
    def __init__(self, root):
        self.root = root
        self.id = secrets.token_hex(16)
        self.key = secrets.token_hex(32)
        self.stage = root / (PREFIX + self.id)
        self.process = None

    def ready(self):
        """The copy outside runtime can survive the parent and release every old DLL."""
        env = child_env()
        env[CONTEXT] = self.id + ':' + self.key
        env[PARENT] = str(os.getpid())
        shutil.copyfile(self.root/'runtime'/HELPER, self.stage/HELPER)
        self.process = subprocess.Popen([str(self.stage/HELPER)],cwd=self.stage,env=env,
                                        close_fds=True,creationflags=subprocess.CREATE_NO_WINDOW)
        end = time.monotonic()+25
        while time.monotonic()<end and self.process.poll() is None:
            if (self.stage/'waiting').is_file():
                return
            time.sleep(.1)
        raise InstallError('未能启动更新助手。原程序已保留，可从下载目录手动升级。')

    def commit(self):
        if not self.process or self.process.poll() is not None:
            raise InstallError('更新助手已退出，未切换版本。')
        (self.stage/'commit').touch(exist_ok=False)

    def abort(self):
        # An uncommitted worker cannot switch anything, even if this app is closed later.
        if self.process is not None and self.process.poll() is None:
            (self.stage/'abort').touch(exist_ok=True)
            try:
                self.process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                return
        try:
            _discard(self.stage,self.root)
        except OSError:
            pass


def prepare(updates, version):
    package,digest,size = updates.installation(version)
    root = Path(sys.executable).resolve().parent
    if (not getattr(sys,'frozen',False) or os.name!='nt' or Path(sys.executable).name != EXE
            or not (root/'runtime'/HELPER).is_file() or linked(root/'runtime'/HELPER)):
        raise InstallError('请使用完整解压的 Windows 桌面版，或打开文件夹手动更新。')
    for name in ENTRIES:
        target=root/name
        if (linked(target) or target.resolve().parent != root or
                (target.exists() and target.is_dir() != (name in ('runtime','notices')))):
            raise InstallError('原安装目录不完整或含链接，请使用完整包手动升级。')
    handoff = Handoff(root)
    try:
        handoff.stage.mkdir()
    except OSError:
        raise InstallError('无法写入安装目录。请将手帐移到可写目录，或打开文件夹手动升级。') from None
    try:
        incoming = handoff.stage/'new'
        unpack(package,digest,size,incoming)
        _preflight(incoming,version)
        handoff.ready()
        return handoff
    except Exception as exc:
        handoff.abort()
        if isinstance(exc,PackageChanged):
            updates.invalidate(str(exc))
        if isinstance(exc,InstallError):
            raise
        if isinstance(exc,subprocess.TimeoutExpired):
            raise InstallError('新版自检超时，未改动当前版本。') from None
        raise InstallError('准备更新失败，请检查目录权限、剩余空间或重新下载。') from None


def take_restart():
    """Read once. Children launched by the new session inherit no upgrade capability."""
    msg = os.environ.pop(CONTEXT,'')
    if not msg:
        return None
    match = re.fullmatch(r'([a-f0-9]{32}):([a-f0-9]{64}):(updated|restored)',msg)
    if not match or not getattr(sys,'frozen',False):
        return None
    root = Path(sys.executable).resolve().parent
    stage = root/(PREFIX+match[1])
    if not _private(stage,root) or not (stage/'commit').is_file():
        return None
    return stage,match[1],match[2],match[3]


def signal_restart(context):
    stage,_,_,status = context
    (stage/(status+'.ready')).touch(exist_ok=False)

    def after_exit():
        # The helper must release its own executable before the temporary tree is removed.
        for _ in range(120):
            time.sleep(.25)
            if not (stage/'finished').is_file():
                continue
            try:
                if (stage/HELPER).exists():
                    (stage/HELPER).unlink()
                _discard(stage,stage.parent)
                return
            except OSError:
                continue
    threading.Thread(target=after_exit, name='update-cleanup', daemon=True).start()
