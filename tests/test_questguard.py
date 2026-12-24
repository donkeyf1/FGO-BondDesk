"""Offline regression tests. All cards are synthetic, no game or account required."""
import unittest
from unittest.mock import Mock, patch

import numpy as np
import questguard as guard

POINT = (254, 143)
QUEST = dict(name="test A", ap=40, id=1)


def example(seed):
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    rng = np.random.default_rng(seed)
    image[100:216, :506] = rng.integers(0, 250, size=(116, 506, 3), dtype=np.uint8)
    image[100:123, :61] = 242
    return image


class QuestCheck(unittest.TestCase):
    def setUp(self):
        self.ask = Mock()
        self.route = guard.QuestRoute(dict(quest=QUEST, _ambiguous=False, _confirm=self.ask), Mock())
        self.a, self.b = example(10), example(20)
        self.dark = self.a // 3
        patcher = patch.object(guard, "inspect", return_value=(QUEST["name"], .99, 40))
        self.read = patcher.start()
        self.addCleanup(patcher.stop)

    def verify(self, *frames):
        remaining = iter(frames[1:])
        return self.route.check(frames[0], POINT, lambda: (next(remaining, frames[-1]), POINT))

    def test_ignore_fade_and_recheck(self):
        self.verify(self.dark, self.dark, self.a)
        self.verify(self.dark, self.b, self.a)
        self.ask.assert_not_called()
        self.read.assert_called_once()

    def test_stable_change_requires_approval(self):
        self.verify(self.a)
        self.verify(self.b)
        self.verify(self.b)
        self.ask.assert_called_once()

    def test_ap_mismatch_stops(self):
        self.verify(self.a)
        self.read.return_value = ("test B", .99, 35)
        with self.assertRaisesRegex(RuntimeError, "35 AP"):
            self.verify(self.b)
        self.ask.assert_not_called()

    def test_stale_confirmation(self):
        self.verify(self.a)
        original = self.route.ref
        with self.assertRaisesRegex(RuntimeError, "再次变化"):
            self.verify(self.b, self.b, self.b, self.b, self.a)
        self.assertIs(self.route.ref, original)

    def test_never_approve_black_screen(self):
        with self.assertRaisesRegex(RuntimeError, "未稳定"):
            self.verify(self.dark)
        self.read.assert_not_called()
        self.ask.assert_not_called()

    def test_cancel_does_not_change_reference(self):
        self.verify(self.a)
        original = self.route.ref
        self.ask.side_effect = RuntimeError("cancel")
        with self.assertRaisesRegex(RuntimeError, "cancel"):
            self.verify(self.b)
        self.assertIs(self.route.ref, original)


if __name__ == "__main__":
    unittest.main()

