"""Isolated loopback servers only. Do not use the installed desktop's port or session."""
from contextlib import contextmanager, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import http.client
import json
import time
import unittest
from unittest.mock import patch,Mock
import desktop as desk
import instance_switch as sw


@contextmanager
def serving(app):
    app.timeout=.03
    def loop():
        with app:
            while app.alive():app.handle_request()
    t=Thread(target=loop,daemon=True)
    t.start()
    try:yield app
    finally:
        app.retiring=True
        app.stopped.set()
        t.join(3)
        assert not t.is_alive()


class Switching(unittest.TestCase):
    def setUp(self):
        home=TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.session=Path(home.name)/'test.session'
        app=desk.App(0)
        self.session.write_text(app.token,encoding='ascii')
        self.port=app.server_port
        self.app=self.enterContext(serving(app))
        self.ask=self.enterContext(patch.object(sw,'ask',return_value='switch'))
        self.present=self.enterContext(patch.object(desk,'present'))

    def start(self):
        return desk.acquire(self.port,self.session)

    def peer(self):
        return sw.Peer(self.port,self.session)

    def test_cancel_retains_existing_backend(self):
        self.ask.return_value='cancel'
        self.assertIsNone(self.start())
        self.assertFalse(self.peer().busy())
        self.assertEqual(self.app.token,self.session.read_text())
        self.assertFalse(self.app.retiring)
        self.present.assert_not_called()

    def test_immediate_relaunch_waits_for_closing_app_without_prompt(self):
        with patch.object(desk,'WINDOW_GRACE',.25):
            self.app.window_event('b'*32,True)
            self.app.window_event('b'*32,False)
            with self.start() as fresh:
                self.assertFalse(fresh.retiring)
                self.assertEqual(fresh.server_port,self.port)
                self.assertTrue(self.app.closing)
                self.ask.assert_not_called()

    def test_handover_same_version_and_old_page_notice(self):
        new=self.start()
        self.assertTrue(self.app.stopped.is_set())
        self.assertNotEqual(new.token,self.app.token)
        self.assertEqual(new.server_port,self.port)
        self.session.write_text(new.token)
        with serving(new):
            with closing(http.client.HTTPConnection(sw.HOST,self.port,timeout=3)) as c:
                c.request('POST',sw.ROUTE,'{"op":"state"}',{'Origin':'http://'+new.host,
                  'Content-Type':'application/json','X-Plan-Key':self.app.token})
                self.assertEqual(c.getresponse().status,410)
            self.assertFalse(self.peer().busy())

    def test_busy_opens_existing_backend_only(self):
        self.app.jobs.busy=True
        self.ask.return_value='show'
        self.assertIsNone(self.start())
        self.assertTrue(self.ask.call_args.args[2])
        self.present.assert_called_once_with(self.app.token)
        self.assertFalse(self.app.retiring)

    def test_job_started_while_prompt_open(self):
        def begin(*args):
            self.app.jobs.busy=True
            return 'switch'
        self.ask.side_effect=begin
        with self.assertRaisesRegex(RuntimeError,'任务'):self.start()
        self.assertFalse(self.app.retiring)

    def test_block_each_background_activity(self):
        peer=self.peer()
        for k in ('launching','picking','pause_dialogs','busy'):
            with patch.object(self.app.jobs,k,True):
                self.assertTrue(peer.busy())
                with self.assertRaises(RuntimeError):peer.close()
                self.assertFalse(self.app.retiring)
        with patch.dict(desk.cfg.installer.state,busy=True):
            with self.assertRaises(RuntimeError):peer.close()
        self.assertTrue(self.app.enter())
        try:
            with self.assertRaises(RuntimeError):peer.close()
        finally:self.app.leave()
        self.assertFalse(peer.busy())

    def test_no_partial_switch_on_race(self):
        def replace(*args):
            self.session.write_text('c'*64)
            return 'switch'
        self.ask.side_effect=replace
        with self.assertRaisesRegex(RuntimeError,'变化'):self.start()
        self.assertFalse(self.app.retiring)

    def test_nonmatching_listener_never_closed(self):
        self.session.write_text('f'*64)
        with patch.object(sw,'legacy') as terminate:
            with self.assertRaises(RuntimeError):self.start()
            terminate.assert_not_called()
        self.ask.assert_not_called()
        self.assertFalse(self.app.retiring)

    def test_idle_expiration_and_no_late_jobs(self):
        with desk.App(0) as a:
            a.jobs.last=time.monotonic()-181
            self.assertFalse(a.alive())
            self.assertFalse(a.enter())
        self.assertFalse(self.app.retire('not-current'))
        self.assertTrue(self.app.retire(desk.cfg.VERSION))
        self.assertFalse(self.app.enter())

    def test_legacy_busy_or_different_image_never_exits(self):
        peer=self.peer()
        peer.modern=False
        peer.identity=(peer.version,False)
        peer.probe=Mock(return_value=peer.identity)
        peer.busy=Mock(return_value=True)
        for ver in ('other-version',peer.version):
            with patch.object(sw,'legacy',side_effect=lambda _,confirm:confirm(ver)):
                with self.assertRaises(RuntimeError):peer.close()


class WindowLifetime(unittest.TestCase):
    """Use an ephemeral, authenticated local server without launching the desktop."""
    first = 'a' * 32
    second = 'b' * 32
    grace = .2

    def setUp(self):
        self.enterContext(patch.object(desk, 'WINDOW_GRACE', self.grace))
        self.enterContext(patch.object(desk.cfg, 'USER', Path(self.enterContext(TemporaryDirectory()))))
        self.installer = Mock(state={'busy': False}, cancel=Event())
        self.enterContext(patch.object(desk.cfg, 'installer', self.installer))
        self.app = self.enterContext(serving(desk.App(0)))

    def request(self, op, window, *, token=None, origin=None, status=200):
        headers = {
            'Origin': origin or 'http://' + self.app.host,
            'Content-Type': 'application/json',
            'X-Plan-Key': token or self.app.token,
        }
        with closing(http.client.HTTPConnection(sw.HOST, self.app.server_port, timeout=3)) as conn:
            conn.request('POST', sw.ROUTE, json.dumps(dict(op=op, window=window)), headers)
            response = conn.getresponse()
            response.read()
            self.assertEqual(response.status, status)

    def assert_kept_open(self):
        # Allow the grace period and several iterations of the local server loop to pass.
        self.assertFalse(self.app.jobs.stop.wait(self.grace + .12))
        self.assertFalse(self.app.retiring)
        self.assertNotEqual(self.app.socket.fileno(), -1)

    def assert_exited(self):
        deadline = time.monotonic() + 3
        while self.app.socket.fileno() != -1 and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertEqual(self.app.socket.fileno(), -1)
        self.assertFalse(self.app.enter())

    def test_last_window_releases_port_even_with_pause_notice(self):
        self.request('window-open', self.first)
        self.request('window-open', self.first)  # heartbeat, not a second window
        self.app.jobs.pause_dialogs = 1
        self.request('window-close', self.first)
        self.request('window-open', self.first)  # heartbeat arriving after pagehide
        self.assert_exited()

    def test_refresh_replaces_old_document_and_ignores_late_close(self):
        self.request('window-open', self.first)
        self.request('window-close', self.first)
        self.request('window-open', self.second)
        self.request('window-close', self.first)
        self.assert_kept_open()
        self.request('window-close', self.second)
        self.assert_exited()

    def test_each_open_window_keeps_server_alive(self):
        self.request('window-open', self.first)
        self.request('window-open', self.second)
        self.request('window-close', self.second)
        self.assert_kept_open()
        self.request('window-close', self.first)
        self.assert_exited()

    def test_untrusted_requests_cannot_close_or_keep_open(self):
        self.request('window-open', self.first)
        for _ in range(12):
            self.request('window-close', self.first, token='wrong', status=403)
        self.request('window-close', self.first, origin='https://example.invalid', status=403)
        self.request('window-open', self.second, token='wrong', status=403)
        for bad in (None, 'f' * 31, '0' * 33, 'z' * 32):
            self.request('window-open', bad, status=400)
            self.request('window-close', bad, status=400)
        self.assert_kept_open()
        self.request('window-close', self.first)
        self.assert_exited()

    def test_close_requests_stop_and_waits_for_job_to_finish(self):
        self.request('window-open', self.first)
        self.app.jobs.busy = True
        try:
            self.request('window-close', self.first)
            self.assertTrue(self.app.jobs.stop.wait(2))
            self.assertFalse(self.app.enter())
            self.assertNotEqual(self.app.socket.fileno(), -1)
        finally:
            self.app.jobs.busy = False
        self.assert_exited()

    def test_close_cancels_pending_download(self):
        self.request('window-open', self.first)
        self.installer.state['busy'] = True
        try:
            self.request('window-close', self.first)
            self.assertTrue(self.installer.cancel.wait(2))
        finally:
            self.installer.state['busy'] = False
        self.assert_exited()
