"""列表先出现、筛选按钮还在淡入时，只重读当前列表，不重复提交。"""
from unittest import TestCase
from unittest.mock import Mock, call, patch

import numpy as np

import filters


KINDS = ('sv', 'ce', 'reward')


def frame(kind, active, fading=False):
    key = ('' if kind == 'sv' else 'ce') + ('on' if active else 'off')
    icon = filters.REF[key]
    h, w = icon.shape[:2]
    image = np.zeros((720, 1280, 3), np.uint8)
    image[106:106+h, 921:921+w] = icon * .80 if fading else icon
    return None, image, kind


class ListFilterSettle(TestCase):
    def setUp(self):
        self.enterContext(patch('filters.time.sleep'))

    def menu(self, kind, frames):
        menu = object.__new__(filters.Menu)
        menu.kind = kind
        menu.dev = Mock()
        menu.dev.peek.return_value = (None, object(), None)
        menu.dev.wait.side_effect = frames
        menu.valid = Mock(return_value=True)
        return menu

    def test_fading_button_recovers_without_reapplying(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                fading = frame(kind, True, fading=True)
                ready = frame(kind, True)
                self.assertIsNone(filters.button(fading[1], kind))
                menu = self.menu(kind, [fading, ready])
                self.assertIs(menu.apply(True, lambda _: True), ready)
                self.assertEqual(menu.dev.wait.call_args_list, [call((kind,), 4), call((kind,), 2)])
                menu.dev.run.assert_called_once_with('shell', 'input', 'tap', 1055, 636)
                menu.dev.log.assert_called_once()

    def test_ready_button_returns_immediately(self):
        for kind in KINDS:
            for expected in (True, False):
                with self.subTest(kind=kind, expected=expected):
                    ready = frame(kind, expected)
                    menu = self.menu(kind, [ready])
                    self.assertIs(menu.apply(expected, lambda _: True), ready)
                    menu.dev.wait.assert_called_once_with((kind,), 4)
                    menu.dev.log.assert_not_called()

    def test_persistent_mismatch_is_bounded(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                menu = self.menu(kind, [frame(kind, False)] * 4)
                with self.assertRaisesRegex(RuntimeError, '未应用预期筛选'):
                    menu.apply(True, lambda _: True)
                self.assertEqual(menu.dev.wait.call_args_list, [call((kind,), 4)] + [call((kind,), 2)] * 3)
                menu.dev.run.assert_called_once_with('shell', 'input', 'tap', 1055, 636)
                menu.dev.log.assert_called_once()
