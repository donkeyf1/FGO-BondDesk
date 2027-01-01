"""Check public releases without any access to game, account or BBC data."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

PROJECT = 'donkeyf1/FGO-BondDesk'
RELEASES = 'https://github.com/' + PROJECT + '/releases'
API = 'https://api.github.com/repos/' + PROJECT + '/releases/latest'
HOSTS = {'api.github.com', 'github.com', 'release-assets.githubusercontent.com',
         'objects.githubusercontent.com', 'github-releases.githubusercontent.com'}
MAX_PACKAGE = 1024 ** 3
RETRYABLE = (OSError, http.client.HTTPException)
VERSION = re.compile(r'v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})(-[0-9a-zA-Z.-]+)?', re.ASCII)
SHA = re.compile(r'sha256:([a-fA-F0-9]{64})')


class UpdateError(Exception):
    """A short message safe to display, without tokens, local paths or raw exceptions."""


class Cancelled(Exception):
    pass


def newer(tag, current):
    """Only promote stable releases, including stable after a beta with the same numbers."""
    release = VERSION.fullmatch(tag) if isinstance(tag, str) else None
    local = VERSION.fullmatch(current)
    if not release or release[4] or not local:
        return False
    candidate = tuple(map(int, release.groups()[:3]))
    installed = tuple(map(int, local.groups()[:3]))
    return candidate > installed or (candidate == installed and bool(local[4]))


def _allowed(url):
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == 'https' and parts.netloc in HOSTS


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed(newurl):
            raise UpdateError('下载地址不属于 GitHub，已停止。')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _TagOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(url, *, start=0, tag_only=False):
    if not _allowed(url):
        raise UpdateError('更新来源无效。')
    headers = {'User-Agent': 'FGO-BondDesk', 'Accept-Encoding': 'identity'}
    if url == API:
        headers['Accept'] = 'application/vnd.github+json'
    if start:
        headers['Range'] = f'bytes={start}-'
    request = urllib.request.Request(url, headers=headers, method='HEAD' if tag_only else 'GET')
    opener = urllib.request.build_opener(_TagOnly() if tag_only else _Redirect())
    return opener.open(request, timeout=8 if url == API or tag_only else 20)


def _read(url, size):
    with _open(url) as response:
        raw = response.read(size + 1)
        if response.status != 200 or len(raw) > size:
            raise UpdateError('版本信息不完整，请稍后再试。')
    return raw


def _tag_from_web():
    # API 限流时只看 GitHub 正式版入口的重定向，不解析网页，也不从镜像取程序。
    try:
        with _open(RELEASES + '/latest', tag_only=True):
            pass
    except urllib.error.HTTPError as exc:
        with exc:
            if exc.code in (301, 302, 303, 307, 308):
                location = urllib.parse.urljoin(RELEASES + '/latest', exc.headers.get('Location', ''))
                if location.startswith(RELEASES + '/tag/'):
                    return location.removeprefix(RELEASES + '/tag/')
    raise UpdateError('无法连接 GitHub，请检查网络或稍后重试。')


def _notes(body):
    if not isinstance(body, str):
        return ''
    # 只展示版本变更段，跳过我们发布页开头的通用安装指南。
    heading = re.search(r'(?m)^#{1,3} +(这次更新了什么|更新内容|本次更新|更新日志|更新重点)\s*$', body)
    if heading:
        body = re.split(r'(?m)^#{1,2} ', body[heading.end():], maxsplit=1)[0]
    return body.strip()[:12000]


def parse_release(data, current):
    if not isinstance(data, dict) or data.get('draft') is not False or data.get('prerelease') is not False:
        raise UpdateError('没有可确认的正式版，请查看发布页。')
    tag = data.get('tag_name')
    match = VERSION.fullmatch(tag) if isinstance(tag, str) else None
    if not match or match[4]:
        raise UpdateError('正式版版本号无效，请查看发布页。')
    version = tag.removeprefix('v')
    result = dict(latest=version, url=RELEASES + '/tag/' + tag, available=newer(tag, current),
                  published=str(data.get('published_at') or '')[:25], notes=_notes(data.get('body')),
                  size=0, name='', digest='', checksum=False)
    if not result['available']:
        return result
    filename = f'BondDesk-{version}-win-x64.zip'
    prefix = RELEASES + '/download/' + tag + '/'
    assets = data.get('assets') or []
    if not isinstance(assets, list):
        return result
    def asset(name):
        matches = [a for a in assets if isinstance(a, dict) and a.get('name') == name
                   and a.get('state') == 'uploaded' and a.get('browser_download_url') == prefix + name]
        return matches[0] if len(matches) == 1 else {}
    package = asset(filename)
    size = package.get('size')
    if type(size) is not int or not 0 < size <= MAX_PACKAGE:
        return result
    raw = package.get('digest')
    digest = SHA.fullmatch(raw) if isinstance(raw, str) else None
    checksum = bool(asset('SHA256SUMS.txt'))
    if raw and not digest:
        return result
    if digest or checksum:
        result.update(name=filename, size=size, digest=digest[1].lower() if digest else '', checksum=checksum)
    return result


def latest(current):
    try:
        return parse_release(json.loads(_read(API, 1024 ** 2)), current)
    except (*RETRYABLE, ValueError, UpdateError):
        tag = _tag_from_web()
        return parse_release(dict(tag_name=tag, draft=False, prerelease=False), current)


def _digest(release, prefix):
    if release['digest']:
        return release['digest']
    text = _read(prefix + 'SHA256SUMS.txt', 64 * 1024).decode('utf-8-sig')
    values = re.findall(r'(?m)^([a-fA-F0-9]{64})[ \t]+\*?' + re.escape(release['name']) + r'\r?$', text)
    if len(values) != 1:
        raise UpdateError('未取得完整包的 SHA-256 校验值，未下载。')
    return values[0].lower()


def _check_zip(path, expected, size, cancel):
    if path.stat().st_size != size:
        raise UpdateError('下载不完整，可重试续传。')
    with path.open('rb') as fp:
        sha = hashlib.sha256()
        while block := fp.read(1024 ** 2):
            if cancel.is_set():
                raise Cancelled
            sha.update(block)
        if sha.hexdigest() != expected:
            raise UpdateError('SHA-256 校验不一致，请重新下载。')
        try:
            with zipfile.ZipFile(fp) as archive:
                if not {'BondDesk/BondDesk.exe', 'BondDesk/runtime/build-id.txt'} <= set(archive.namelist()):
                    raise UpdateError('文件不是手帐 Windows 完整包，请查看发布页。')
        except zipfile.BadZipFile:
            raise UpdateError('更新包格式有误，请重新下载。') from None


def _cached(release, root, cancel):
    """An update check may authenticate a finished local ZIP, never initiate a ZIP transfer."""
    if not release.get('available') or not release.get('name'):
        return ''
    path = root / release['name']
    if (root.is_symlink() or root.is_junction() or path.is_symlink() or path.is_junction()
            or not path.is_file() or path.stat().st_nlink != 1):
        return ''
    tag = release['url'].rsplit('/', 1)[-1]
    digest = _digest(release, RELEASES + '/download/' + tag + '/')
    try:
        _check_zip(path, digest, release['size'], cancel)
    except UpdateError:
        raise UpdateError('同名文件未通过校验，请打开文件夹移走旧文件后重试。') from None
    return digest


def _transfer(release, root, cancel, progress):
    name, size = release['name'], release['size']
    tag = release['url'].rsplit('/', 1)[-1]
    prefix = RELEASES + '/download/' + tag + '/'
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    part = root / (name + '.part')
    for item in (root, path, part):
        if item.is_symlink() or item.is_junction() or (item != root and item.exists()
                and (not item.is_file() or item.stat().st_nlink != 1)):
            raise UpdateError('本机更新目录异常，请改用发布页下载。')
    if path.exists():
        progress('verifying', size)
        found = _cached(release, root, cancel)
        if not found:
            raise UpdateError('更新包已移动，请重试。')
        return found
    expected = _digest(release, prefix)
    for attempt in range(3):
        if cancel.is_set():
            raise Cancelled
        done = part.stat().st_size if part.exists() else 0
        if done == size:
            break
        if done > size:
            part.unlink()
            done = 0
        progress('downloading', done)
        try:
            with _open(prefix + name, start=done) as response:
                if response.status == 200:
                    done = 0
                elif (response.status != 206 or
                      response.headers.get('Content-Range') != f'bytes {done}-{size-1}/{size}'):
                    raise UpdateError('下载响应不完整，请重试或打开发布页。')
                if cancel.is_set():
                    raise Cancelled
                with part.open('ab' if done else 'wb') as fp:
                    while not cancel.is_set():
                        data = response.read(256 * 1024)
                        if not data:
                            break
                        if done + len(data) > size:
                            raise UpdateError('更新包大小异常，已停止。')
                        fp.write(data)
                        done += len(data)
                        progress('downloading', done)
            if done == size:
                break
        except (PermissionError, FileNotFoundError):
            raise
        except RETRYABLE as exc:
            if isinstance(exc, OSError) and exc.errno == 28:
                raise UpdateError('磁盘空间不足，请清理空间后重试。') from None
        if attempt < 2 and cancel.wait(attempt + 1):
            raise Cancelled
    if cancel.is_set():
        raise Cancelled
    if not part.exists() or part.stat().st_size != size:
        raise UpdateError('下载中断，已保留进度。请重试或打开发布页。')
    progress('verifying', size)
    try:
        _check_zip(part, expected, size, cancel)
    except UpdateError:
        part.unlink(missing_ok=True)
        raise
    if cancel.is_set():
        raise Cancelled
    part.rename(path)
    return expected


class Updates:
    """One worker per desktop process. The browser cannot supply a URL, file or command."""

    def __init__(self, current, user):
        self.current = current
        self.root = Path(user) / 'updates'
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.worker = None
        self.release = {}
        self.verified_digest = ''
        self.phase = 'idle'
        self.error = ''
        self.done = 0
        self.checked = 0
        self.revision = 0
        self.exiting = False

    def _state(self):
        reveal = (self.phase in ('ready','error') and bool(self.release.get('name')) and
                  not self.root.is_symlink() and not self.root.is_junction() and self.root.is_dir())
        return dict(current=self.current, phase=self.phase, checked=self.checked, error=self.error, canReveal=reveal,
                    received=self.done, revision=self.revision, **self.release)

    def close(self):
        with self.lock:
            self.exiting = True
            self.cancel.set()

    def _progress(self, phase, count):
        with self.lock:
            self.revision += 1
            self.phase, self.done = phase, count

    def _run(self, checking):
        issue = ''
        info = None
        verified = ''
        try:
            if checking:
                info = latest(self.current)
                phase = 'available' if info['available'] else 'current'
                verified = _cached(info, self.root, self.cancel)
                if verified:
                    phase = 'ready'
            else:
                verified = _transfer(self.release, self.root, self.cancel, self._progress)
                phase = 'ready'
        except Cancelled:
            phase = 'cancelled'
        except UpdateError as exc:
            phase, issue = 'error', str(exc)
        except Exception:
            phase = 'error'
            issue = ('暂时无法检查更新，请检查网络或打开 GitHub 发布页。' if checking else
                     '更新包下载失败，请检查网络和本机磁盘空间后重试。')
        with self.lock:
            if info is not None:
                self.release = info
                self.checked = int(time.time())
                if verified:
                    self.done = info['size']
            self.phase, self.error = phase, issue
            self.verified_digest = verified
            self.worker = None
            self.revision += 1

    def installation(self, version):
        # The authenticated page can ask for a version, never an executable, path or URL.
        with self.lock:
            if (self.exiting or self.worker or self.phase != 'ready' or not self.verified_digest
                    or not self.release.get('available') or version != self.release.get('latest')
                    or not newer(version, self.current)
                    or self.release.get('name') != f'BondDesk-{version}-win-x64.zip'):
                raise RuntimeError('更新包尚未就绪或版本已变化，请重新检查更新。')
            return self.root / self.release['name'], self.verified_digest, self.release['size']

    def invalidate(self, message):
        with self.lock:
            self.phase = 'error'
            self.error = message
            self.verified_digest = ''
            self.revision += 1

    def api(self, data):
        op = data['op']
        with self.lock:
            if op == 'release-state':
                return self._state()
            if self.exiting:
                raise RuntimeError('手帐正在退出。')
            if op == 'release-cancel':
                if self.phase in ('downloading', 'verifying'):
                    self.cancel.set()
                return self._state()
            if op == 'release-reveal':
                if not self._state()['canReveal']:
                    raise RuntimeError('找不到本机下载目录，请重新检查更新。')
                try:
                    os.startfile(self.root)
                except OSError:
                    raise RuntimeError(r'请在资源管理器中打开 %LOCALAPPDATA%\BondDesk\updates。') from None
                return self._state()
            if op not in ('release-check', 'release-download'):
                raise RuntimeError('未知的程序更新请求。')
            checking = op == 'release-check'
            if self.worker or (checking and data.get('auto') is True and self.phase != 'idle'):
                return self._state()
            if not checking and (not self.release.get('available') or not self.release.get('name')
                                 or data.get('version') != self.release['latest']):
                raise RuntimeError('可用版本已变化，请重新检查更新。')
            self.cancel.clear()
            self.phase = 'checking' if checking else 'downloading'
            self.error, self.done = '', 0
            self.revision += 1
            self.worker = threading.Thread(target=self._run, args=(checking,), name='release-update', daemon=True)
            self.worker.start()
            return self._state()
