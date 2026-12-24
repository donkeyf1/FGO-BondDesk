"""Offline checks for battle counting and the per-batch BBC option."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, Mock

import bbc_assist
import bridge
import watch


def frame(name, proof=True):
    return dict(kind=name, proof=proof, evidence=name)


def rows(a, b, extra=None):
    return [[100, a] if a else None, None, [150, b] if b else None, extra, None]


class Accounting(TestCase):
    def replay(self, current, loot=200, repeat=201, prior=None, limit=3, confirmed=True):
        history = prior if prior is not None else {-1: rows(900, None), 0: rows(None, 800)}
        e = watch.Evidence(limit, history)
        seen = []

        def commit(won, why, scores=None):
            seen.append((won, scores))

        for at, kind in [(0, 'battle'), (1, 'victory'), (2, 'victory'), (loot, 'loot'),
                         (repeat, 'repeat'), (245, 'battle'), (345, 'victory'), (346, 'victory')]:
            if e.accept(frame(kind, confirmed or kind != 'loot'), at):
                e.account(current if at == 346 else None, commit)
        return seen

    def test_missing_battle_requires_next_victory_and_two_columns(self):
        current = rows(500, 350)
        self.assertEqual(self.replay(current), [(1, None), (2, None), (3, current)])

    def test_no_extra_credits_from_ordinary_pages(self):
        for kwargs in [dict(loot=4, repeat=6), dict(loot=155), dict(confirmed=False),
                       dict(limit=2), dict(prior={})]:
            self.assertEqual(len(self.replay(rows(500, 350), **kwargs)), 2)

    def test_no_match_on_missing_or_conflicting_scores(self):
        for current in [None, rows(500, None), rows(600, 500), rows(600, 350),
                        rows(500, 3500), rows(0, 350)]:
            self.assertEqual(len(self.replay(current)), 2)
        prior = {0: rows(800, 800, [100, 600])}
        self.assertEqual(len(self.replay(rows(500, 350, [100, 400]), prior=prior)), 2)

    def test_loss_and_support_errors_still_stop(self):
        for kind in ('defeat', 'disconnect', 'support_lost'):
            with self.assertRaises(RuntimeError):
                watch.Evidence(3).accept(frame(kind))


class ContinueBond(TestCase):
    def setUp(self):
        self.page = SimpleNamespace(SS={'fullFriendshipStop': 1, 'apple_type': 'unchanged'},
                                    device=SimpleNamespace(running=False, available=True), stopping=False)
        self.start = Mock(return_value={'success': True})
        self.handlers = {'start_battle': self.start}
        self.scope = dict(CommandDispatcher=SimpleNamespace(HANDLERS=self.handlers),
                          get_bb_page=lambda: self.page,
                          popup_event_queue=SimpleNamespace(empty=lambda: True))
        exec(bbc_assist.EXTENSION, self.scope)
        self.thread = patch('threading.Thread')
        self.thread.start()
        self.addCleanup(self.thread.stop)

    def test_scoped_success_and_no_double_start(self):
        self.assertTrue(self.handlers['bond_continue_start']()['success'])
        self.assertEqual(self.page.SS['fullFriendshipStop'], 0)
        self.assertFalse(self.handlers['start_battle']()['success'])
        self.page.device.running = True
        self.assertFalse(self.handlers['bond_continue_finish']()['success'])
        self.page.device.running = False
        self.assertTrue(self.handlers['bond_continue_finish']()['success'])
        self.assertEqual(self.page.SS, {'fullFriendshipStop': 1, 'apple_type': 'unchanged'})
        self.start.assert_called_once()

    def test_original_start_and_failure_restore(self):
        self.handlers['start_battle']()
        self.assertEqual(self.page.SS['fullFriendshipStop'], 1)
        self.start.return_value = {'success': False}
        self.assertFalse(self.handlers['bond_continue_start']()['success'])
        self.assertEqual(self.page.SS['fullFriendshipStop'], 1)
        self.start.side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            self.handlers['bond_continue_start']()
        self.assertEqual(self.page.SS['fullFriendshipStop'], 1)

    def test_watcher_restores_when_planner_exits(self):
        self.handlers['bond_continue_start']()
        page = self.page
        running = iter((True, True, False))

        def advance(delay):
            page.device.running = next(running)

        with patch('time.sleep', side_effect=advance):
            self.scope['_bd_watch'](self.scope['_bd_session'])
        self.assertEqual(page.SS['fullFriendshipStop'], 1)

    @patch('bridge._request')
    def test_compatibility(self, request):
        self.assertFalse(bridge.check_bond_mode(self.page.SS, False))
        self.assertFalse(bridge.check_bond_mode({'fullFriendshipStop': 0}, True))
        request.assert_not_called()
        request.return_value = {'version': 1}
        with self.assertRaises(RuntimeError):
            bridge.check_bond_mode(self.page.SS, True)
        request.return_value = self.handlers['bond_assist_status']()
        self.assertTrue(bridge.check_bond_mode(self.page.SS, True))

