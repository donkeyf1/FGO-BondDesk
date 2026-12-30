"""加载提示仅用于状态小窗和静止计时，不更改 BBC 的战斗判定。"""
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

import diagnostics
import watch
import widget_render


def tip():
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    image[:520] = (97, 45, 25)
    image[705:708] = 230
    image[682:701, 930:1017:3] = 255
    image[640:690, 1170:1210] = 255
    return image


class LoadingWatch(TestCase):
    def test_only_unknown_frame_with_complete_footer(self):
        a = tip()
        self.assertEqual(watch._watch_scene('unknown', a), 'loading')
        for kind in ('ap','disconnect','battle','victory','support_lost','loot','friend'):
            self.assertEqual(watch._watch_scene(kind, a), kind)
        for region in (np.s_[703:710], np.s_[677:704,925:1026], np.s_[620:704,1136:1279]):
            missing = a.copy()
            missing[region] = 0
            self.assertEqual(watch._watch_scene('unknown', missing), 'unknown')
        a[:600] = (18, 131, 170)
        self.assertEqual(watch._watch_scene('unknown', a), 'loading')
        for invalid in (None, a[:610], np.zeros_like(a), np.full_like(a,255)):
            self.assertEqual(watch._watch_scene('unknown', invalid), 'unknown')

    def test_load_then_battle_updates_even_during_existing_run(self):
        timer = watch.WatchTimers(0, Mock())
        with patch('widget_events.enabled',return_value=True), patch('widget_events.phase') as phase:
            timer.display(0,tip(),'loading',True,True)
            timer.display(3,tip(),'loading',True,True)
            phase.assert_called_once_with('loading')
            timer.display(4,tip(),'battle',True,True)
            phase.assert_called_with('running')

    def test_warning_only_on_long_stall_then_cleared(self):
        w = diagnostics.BBCStallWatch()
        a = tip()
        with patch('diagnostics.stall') as stall, patch('widget_events.pulse') as pulse:
            for t in (0,35,90,149):
                w.observe(a,('loading',2,6),t,'BBC 等待关卡加载',watch._STALL_DELAYS['loading'])
            stall.assert_not_called()
            w.observe(a,('loading',2,6),150,'BBC 等待关卡加载',watch._STALL_DELAYS['loading'])
            stall.assert_called_once_with('BBC 等待关卡加载',150)
            pulse.reset_mock()
            w.observe(a,('battle',2,6),151,'BBC 等待战斗',145)
            pulse.assert_called_once_with()

    def test_overlay_keeps_other_warnings_and_manual_pause(self):
        state = dict(phase='loading',completed=2,total=22,elapsed=587)
        with patch.object(widget_render, '_frame', wraps=widget_render._frame) as frame:
            for warning,pausing,kind in (('','','loading'),('BBC 等待关卡加载','','slow_load'),
                                         ('BBC 有待处理弹窗','','error'),('BBC 等待关卡加载','after','loading')):
                widget_render.render(dict(state,warning=warning,pausing=pausing))
                self.assertEqual(frame.call_args.args[0],kind)
