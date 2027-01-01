"""Offline release fixtures: no external network, user data, GUI or game access."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import zipfile
from unittest.mock import patch

import release_update as ru


def package():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('BondDesk/BondDesk.exe', b'dummy')
        z.writestr('BondDesk/runtime/build-id.txt', b'000000000000')
    return buf.getvalue()


DATA = package()
NAME = 'BondDesk-1.2.0-win-x64.zip'
PREFIX = ru.RELEASES + '/download/v1.2.0/'
DIGEST = hashlib.sha256(DATA).hexdigest()


def release():
    def asset(name):
        return dict(name=name, size=len(DATA), state='uploaded', digest='sha256:' + DIGEST,
                    browser_download_url=PREFIX + name)
    return dict(draft=False, prerelease=False, tag_name='v1.2.0',
                body='## 下载与升级\n不用展示\n## 这次更新了什么\n\n- **新功能**\n## 反馈与校验\n测试',
                assets=[asset('BondDesk-1.2.0-source.zip'), asset(NAME), asset('SHA256SUMS.txt')])


class Response(io.BytesIO):
    def __init__(self, raw=DATA, code=200, contentRange=None):
        super().__init__(raw)
        self.status = code
        self.headers = {'Content-Range': contentRange}


class VersionTests(unittest.TestCase):
    def test_only_newer_stable_release(self):
        for tag, installed, wanted in (
                ('v1.1.12', '1.1.9', True), ('1.1.2', '1.1.2', False), ('v1.1.3', '1.1.3-beta.2', True),
                ('v1.1.2', '1.1.3-beta', False), ('v1.1.4-rc1', '1.1.2', False), ('v2.0.0', '1.9.99', True),
                ('v1.2.0-beta', '1.1.1-beta', False), ('v1.1.3', 'v1.1.3', False),
                ('v1.7.7/../bad', '1.0.0', False), (None, '1.0.0', False)):
            with self.subTest(tag=tag):
                self.assertEqual(ru.newer(tag, installed), wanted)

    def test_select_windows_zip_only(self):
        info = ru.parse_release(release(), '1.1.1')
        self.assertEqual(info['name'], NAME)
        self.assertEqual(info['notes'], '- **新功能**')
        self.assertEqual(info['url'], ru.RELEASES + '/tag/v1.2.0')
        self.assertEqual(info['digest'], DIGEST)
        self.assertNotIn('assets', info)
        self.assertNotIn('body', info)

    def test_never_offer_draft_or_prerelease(self):
        for bad in ({'draft': True}, {'prerelease': True}, {'tag_name': 'v1.2.0-beta'},
                    {'tag_name': 'v1.1.2/?evil'}, {'tag_name': 1}):
            with self.assertRaises(ru.UpdateError):
                ru.parse_release({**release(), **bad}, '1.0.0')

    def test_unverified_or_ambiguous_package_only_offers_release_link(self):
        for changes in ({'state': 'starter'}, {'digest': 'not-a-hash'}, {'size': 0},
                        {'size': ru.MAX_PACKAGE + 1}, {'browser_download_url': 'https://example.org/fake'}):
            data = release()
            data['assets'][1].update(changes)
            info = ru.parse_release(data, '1.1.0')
            self.assertTrue(info['available'])
            self.assertEqual(info['name'], '')
        for kind in ('duplicate', 'no-digest'):
            data = release()
            if kind == 'duplicate':
                data['assets'].append(data['assets'][1])
            else:
                data['assets'].pop()
                data['assets'][1]['digest'] = None
            self.assertFalse(ru.parse_release(data, '1.1.0')['name'])

    def test_no_untrusted_redirect(self):
        for url in ['http://github.com/foo', 'https://github.com.evil.org/foo', 'file:///tmp/x',
                    'https://x@github.com/foo', 'https://localhost/a']:
            with self.assertRaises(ru.UpdateError):
                ru._Redirect().redirect_request(None, None, 302, '', {}, url)
        self.assertTrue(ru._allowed('https://release-assets.githubusercontent.com/a'))

    def test_public_metadata_only(self):
        with patch.object(ru,'_open',return_value=Response(json.dumps(release()).encode())) as opened:
            self.assertTrue(ru.latest('1.0.0')['available'])
            opened.assert_called_once_with(ru.API)

    def test_fallback_check_is_notification_only(self):
        for loc in (ru.RELEASES + '/tag/v1.2.0', '/donkeyf1/FGO-BondDesk/releases/tag/v1.2.0'):
            response = urllib.error.HTTPError('url', 302, 'Moved', {'Location': loc}, io.BytesIO())
            with patch.object(ru,'_open',side_effect=[TimeoutError(),response]):
                info = ru.latest('1.1.2')
            self.assertTrue(info['available'])
            self.assertFalse(info['name'])

    def test_bad_fallback_domain(self):
        response = urllib.error.HTTPError('url', 302, 'Moved', {'Location':'https://example.com/tag/v2.2.0'}, io.BytesIO())
        with patch.object(ru,'_open',side_effect=[TimeoutError(),response]), self.assertRaises(ru.UpdateError):
            ru.latest('1.1.2')


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.update = ru.Updates('1.1.3-beta', self.root)
        self.release = ru.parse_release(release(), self.update.current)
        self.target = self.update.root / NAME
        self.part = self.target.with_suffix('.zip.part')
        self.events = []

    def transfer(self):
        ru._transfer(self.release, self.update.root, self.update.cancel,
                     lambda phase, done: self.events.append((phase,done)))

    def wait(self):
        worker = self.update.worker
        if worker:
            worker.join(4)
            self.assertFalse(worker.is_alive())
        return self.update.api(dict(op='release-state'))

    def test_download_exact_zip_then_reuse(self):
        with patch.object(ru,'_open',return_value=Response()) as get:
            self.transfer()
            self.transfer()
            get.assert_called_once_with(PREFIX + NAME, start=0)
        self.assertEqual(self.events[-1], ('verifying',len(DATA)))
        self.assertEqual(self.target.read_bytes(), DATA)
        self.assertFalse(self.part.exists())

    def test_checksum_file_when_no_api_hash(self):
        self.release['digest'] = ''
        with patch.object(ru,'_open',side_effect=[Response((DIGEST+'  '+NAME+'\r\n').encode()), Response()]):
            self.transfer()
        self.assertEqual(self.target.read_bytes(), DATA)

    def test_bad_checksum_file_never_requests_package(self):
        self.release['digest'] = ''
        with patch.object(ru,'_open',return_value=Response(b'no matching file')) as get:
            with self.assertRaises(ru.UpdateError):self.transfer()
            get.assert_called_once_with(PREFIX+'SHA256SUMS.txt')
        self.assertFalse(self.target.exists())

    def test_resume_with_and_without_range(self):
        for code in (206,200):
            self.update.root.mkdir(exist_ok=True)
            self.part.write_bytes(DATA[:21])
            response = Response(DATA[21:] if code==206 else DATA, code, f'bytes 21-{len(DATA)-1}/{len(DATA)}')
            with patch.object(ru,'_open',return_value=response) as get:
                self.transfer()
                get.assert_called_once_with(PREFIX+NAME, start=21)
            self.assertEqual(self.target.read_bytes(), DATA)
            self.target.unlink()

    def test_bad_range_or_size_does_not_create_package(self):
        for response in (Response(DATA,206,'bytes 2-3/4'), Response(DATA+b'!')):
            with patch.object(ru,'_open',return_value=response), self.assertRaises(ru.UpdateError):
                self.transfer()
            self.assertFalse(self.target.exists())

    def test_mismatch_or_malformed_zip_never_promoted(self):
        for malformed in (False,True):
            data = b'0'*len(DATA)
            if malformed:self.release['digest'] = hashlib.sha256(data).hexdigest()
            with patch.object(ru,'_open',return_value=Response(data)), self.assertRaises(ru.UpdateError):
                self.transfer()
            self.assertFalse(self.target.exists())
            self.assertFalse(self.part.exists())

    def test_existing_unknown_package_is_never_overwritten(self):
        self.update.root.mkdir()
        self.target.write_bytes(b'not ours')
        with patch.object(ru,'_open') as get, self.assertRaises(ru.UpdateError):
            self.transfer()
        get.assert_not_called()
        self.assertEqual(self.target.read_bytes(), b'not ours')

    def test_restart_rechecks_download_and_offers_install_without_fetching_zip(self):
        self.update.root.mkdir()
        self.target.write_bytes(DATA)
        with patch.object(ru,'latest',return_value=self.release),patch.object(ru,'_open') as download:
            self.update.api(dict(op='release-check',auto=True))
            status=self.wait()
            self.assertEqual(status['phase'],'ready')
            self.assertEqual(status['received'],len(DATA))
            self.assertEqual(self.update.installation('1.2.0'),(self.target,DIGEST,len(DATA)))
            download.assert_not_called()
        self.update.invalidate('changed')
        self.assertRaises(RuntimeError,self.update.installation,'1.2.0')

    def test_restart_keeps_the_changed_zip_and_never_installs_it(self):
        self.update.root.mkdir()
        self.target.write_bytes(b'changed')
        with patch.object(ru,'latest',return_value=self.release),patch.object(ru,'_open') as download:
            self.update.api(dict(op='release-check'))
            self.assertEqual(self.wait()['phase'],'error')
            self.assertRaises(RuntimeError,self.update.installation,'1.2.0')
            download.assert_not_called()
        self.assertEqual(self.target.read_bytes(),b'changed')

    def test_one_background_check_no_auto_download(self):
        started = threading.Event()
        resume = threading.Event()
        def check(current):
            started.set()
            resume.wait(2)
            return self.release
        with patch.object(ru, 'latest', side_effect=check) as lookup, patch.object(ru,'_transfer') as transfer:
            cmd = dict(op='release-check',auto=True)
            self.update.api(cmd)
            self.assertTrue(started.wait(1))
            self.assertEqual(self.update.api(cmd)['phase'],'checking')
            resume.set()
            self.assertEqual(self.wait()['phase'],'available')
            self.update.api(cmd)
            lookup.assert_called_once()
            transfer.assert_not_called()
        self.assertFalse(self.update.root.exists())

    def test_stale_version_and_user_paths_are_not_accepted(self):
        with self.assertRaises(RuntimeError):
            self.update.api(dict(op='release-download',version='1.2.0',url='file:///x'))
        self.update.release = self.release
        with self.assertRaises(RuntimeError):
            self.update.api(dict(op='release-download',version='1.3.0'))
        with self.assertRaises(RuntimeError):
            self.update.api(dict(op='release-reveal',path='C:'))
        with patch.object(ru,'_open',return_value=Response()) as get:
            self.update.api(dict(op='release-download',version='1.2.0',url='https://example.org',path='elsewhere'))
            self.assertEqual(self.wait()['phase'],'ready')
            get.assert_called_once_with(PREFIX+NAME,start=0)
        with patch.object(ru.os,'startfile',create=True) as open_dir:
            self.update.api(dict(op='release-reveal',path='other'))
            open_dir.assert_called_once_with(self.update.root)

    def test_background_failure_is_quiet_manual_check_recovers(self):
        with patch.object(ru,'latest',side_effect=[TimeoutError('private'),self.release]):
            self.update.api(dict(op='release-check',auto=True))
            fail = self.wait()
            self.assertEqual(fail['phase'],'error')
            self.assertNotIn('private',fail['error'])
            self.update.api(dict(op='release-check'))
            self.assertEqual(self.wait()['latest'],'1.2.0')

    def test_cancel_download_and_exit(self):
        self.update.release = self.release
        pending = threading.Event()
        def cancel_wait(info,root,cancel,progress):
            pending.set()
            if cancel.wait(2):raise ru.Cancelled()
        with patch.object(ru,'_transfer',side_effect=cancel_wait):
            command = dict(op='release-download',version='1.2.0')
            self.update.api(command)
            self.assertTrue(pending.wait(1))
            self.update.api(dict(op='release-cancel'))
            self.assertEqual(self.wait()['phase'],'cancelled')
            self.update.api(command)
            self.update.close()
            self.assertEqual(self.wait()['phase'],'cancelled')
        with self.assertRaises(RuntimeError):
            self.update.api(command)
        self.assertFalse(self.target.exists())
