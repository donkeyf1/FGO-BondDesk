"""按本次选定局数统计茶壶，只在小窗详情展示。"""
from pathlib import Path
from unittest import TestCase

import widget_render as view
from widget_status import RunDisplay


def span(first, last, tea=True):
    return dict(start=first, end=last, tea=tea)


class WidgetTea(TestCase):
    def setUp(self):
        self.display = RunDisplay(Path('.'))

    def begin(self, first, last, *steps):
        history = {'intervals': [[1, first-1]]} if first > 1 else {}
        self.display.begin('a', 'key', steps[-1]['end'], history, first, last, None, steps=steps)

    def check(self, used, target):
        for state in (self.display.snapshot(), self.display.state()):
            self.assertEqual((state.get('teaUsed'), state.get('teaTarget')), (used, target))

    def test_off_on_off_and_next_job(self):
        steps = [span(1, 1, False), span(2, 2), span(3, 3, False)]
        self.begin(1, 3, *steps)
        self.check(0, 1)
        for number, used in enumerate((0, 1, 1), 1):
            self.display.advance(number=number)
            self.check(used, 1)
        self.display.finish(False, False, '完成')
        self.check(1, 1)
        self.assertEqual(self.display.state()['report']['teaUsed'], 1)
        self.begin(3, 3, *steps)
        self.check(None, None)

    def test_nine_rounds_exclude_extra_and_late_scores(self):
        self.begin(1, 9, span(1, 9))
        for i in range(1, 10):
            self.display.advance()
            self.display.touch()
            self.display.advance(extra=True)
            self.check(i, 9)

    def test_skip_pause_and_restart_limit_to_selected_interval(self):
        steps = [span(1, 9), span(10, 12, False), span(13, 20)]
        self.begin(6, 14, *steps)
        self.check(0, 6)
        self.display.advance(number=6)
        self.display.cut(6, 9)
        self.display.advance(number=10)
        self.display.finish(True, False, '暂停')
        self.check(1, 6)
        self.begin(11, 14, *steps)
        self.check(0, 2)
        for i in range(11, 15):
            self.display.advance(number=i)
        self.check(2, 2)

    def test_unplanned_stays_hidden(self):
        self.begin(1, 500000, span(1, 500000, False))
        self.display.advance()
        self.check(None, None)

    def test_only_details_change_even_with_apples_and_warning(self):
        state = dict(phase='running', elapsed=705, planned=5, total=9, apples={'copper': 11},
                     applesUnknown=1, warning='测试', title='周回测试')
        for scale in (1, 1.25, 1.5, 2):
            for characters in (True, False):
                bare = dict(state, characters=characters)
                tea = dict(bare, teaUsed=5, teaTarget=9)
                self.assertEqual(view.render(bare, scale).tobytes(), view.render(tea, scale).tobytes())
            normal = view.render_details(state, scale)
            zero = view.render_details(dict(state, teaUsed=0, teaTarget=0), scale)
            self.assertEqual(normal.tobytes(), zero.tobytes())
            full = view.render_details(tea, scale)
            self.assertEqual(full.size, (normal.width, normal.height + round(32 * scale)))
            unused = view.render_details(dict(tea, teaUsed=0), scale)
            self.assertNotEqual(unused.tobytes(), full.tobytes())
