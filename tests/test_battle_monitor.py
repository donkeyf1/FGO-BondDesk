"""离线回放结算和奖励。无需启动 BBC 或访问模拟器。"""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import navigation
import watch
from battle_rewards import BattleRewards, RewardResult
from settlement import Evidence, Settlement


def frame(kind, **values):
    return dict(kind=kind, proof=kind in ('victory', 'loot'), evidence=kind, **values)


class BattleMonitor(TestCase):
    def setUp(self):
        self.dev = Mock(expected={'fullFriendshipStop': 1})
        self.image = SimpleNamespace(shape=(720, 1280, 3))
        self.dev.snap.return_value = (None, self.image, None)
        self.commit = Mock()
        self.log = Mock()
        self.board = Evidence(3)
        self.batch = Settlement(self.board, self.commit)
        self.rewards = BattleRewards(self.batch, custom_runs=True)

    def observe(self, kind, at=1):
        return self.batch.sample(self.dev, self.image, frame(kind), at, armed=True,
                                 active=True, cancelled=lambda: False, log=self.log)

    def reconcile(self, left, kind, at):
        return self.batch.reconcile(self.image, frame(kind), dict(run_times=left, battle_type_index=0),
                                    at, armed=True, active=True, log=self.log)

    def award(self, active=True, owned=True):
        return self.rewards.step(self.dev, self.image, 'unknown', armed=True,
                                 active=active, owned=owned, log=self.log)

    def win(self):
        self.assertFalse(self.observe('battle'))
        self.assertFalse(self.observe('victory'))
        self.assertTrue(self.observe('victory'))

    def test_accounting_does_not_require_launch_and_preserves_score_order(self):
        self.assertIs(watch.Evidence, Evidence)
        rows = [[101, 1000], [102, 2000], [103, 3000], [104, 4000], [105, 5000]]
        with patch('bondscore.Observations') as observations:
            observations.return_value.result.return_value = rows
            self.batch = Settlement(self.board, self.commit, score_base=100, order=[1, 2, 3, 4, 0])
            self.win()
            self.assertFalse(self.observe('victory'))
            self.assertFalse(self.observe('loot'))
            self.commit.assert_called_once_with(1, 'victory', rows[1:] + rows[:1])
            self.assertEqual(observations.call_count, 2)
            self.dev.peek.assert_not_called()

    def test_advance_only_once_after_counter_and_followup(self):
        self.observe('battle')
        self.assertFalse(self.reconcile(3, 'battle', 1))
        self.assertFalse(self.reconcile(2, 'repeat', 2))
        self.assertFalse(self.reconcile(2, 'repeat', 3))
        self.assertEqual(self.batch.mismatch, 2)
        self.commit.assert_not_called()
        self.assertTrue(self.reconcile(2, 'friend', 4))
        self.assertIsNone(self.batch.mismatch)
        self.assertFalse(self.reconcile(2, 'friend', 5))
        self.commit.assert_called_once_with(1, self.board.last_result)

    def test_reward_clicks_require_current_confirmed_batch_and_do_not_count(self):
        with patch.object(navigation, 'bond_card_action', return_value=(navigation.BOND_UP, (641, 641))), \
             patch.object(navigation, 'BondCardTask') as task:
            self.assertEqual(self.award(), RewardResult.OBSERVE)
            self.win()
            self.assertEqual(self.award(owned=False), RewardResult.OBSERVE)
            self.batch.mismatch = 1
            self.assertEqual(self.award(), RewardResult.OBSERVE)
            task.assert_not_called()
            self.batch.mismatch = None
            self.assertEqual(self.award(), RewardResult.OBSERVE)
            self.assertEqual(self.award(active=False, owned=False), RewardResult.RESCAN)
            self.assertEqual(task.return_value.step.call_count, 2)
            self.assertEqual(self.board.won, 1)
            self.commit.assert_called_once()

    def test_two_cards_and_summary_are_not_three_clears(self):
        self.board.limit = 1
        self.win()
        with patch('time.sleep'), patch('time.monotonic', side_effect=[1, 2, 3, 4, 6]), \
             patch.object(navigation, 'BondCardTask') as task, \
             patch.object(navigation, 'bond_card_action', side_effect=[
                 None, (navigation.CE_SHOW, (1, 1)), (navigation.CE_INFO, (1, 1)), None, None]), \
             patch('resultvision.bond_summary', return_value=True):
            results = [self.rewards.stopped(self.dev, self.image, frame('victory', bond_summary=True),
                                            {}, [], grace=10, now=i, cancelled=lambda: False,
                                            log=self.log) for i in range(5)]
        self.assertEqual(results, [RewardResult.RESCAN] * 4 + [RewardResult.FINISHED])
        self.dev.run.assert_called_once_with('shell', 'input', 'tap', 641, 641)
        self.assertEqual(task.return_value.step.call_count, 2)
        self.commit.assert_called_once()
        self.assertEqual(self.board.won, 1)

    def test_reward_after_missed_battle_cannot_trigger_custom_resume(self):
        with patch.object(navigation, 'bond_card_action') as detect:
            for left, count in ((3, 0), (0, 1)):
                if count:
                    self.win()
                outcome = self.rewards.stopped(
                    self.dev, self.image, frame('victory', bond_reward=True),
                    dict(run_times=left, battle_type_index=0), [], grace=10, now=4,
                    cancelled=lambda: False, log=self.log)
                self.assertEqual(outcome, RewardResult.OBSERVE)
                self.assertFalse(self.board.reward_stop)
                self.assertEqual(self.commit.call_count, count)
            detect.assert_not_called()
