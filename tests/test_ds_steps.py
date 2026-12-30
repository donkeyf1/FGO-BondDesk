import unittest
from unittest.mock import patch

import numpy as np

import ds_steps as steps
import questguard


class TaskPrompts(unittest.TestCase):
    def test_every_step_gets_context_without_raw_log_or_secrets(self):
        from types import SimpleNamespace
        import diagnostics
        task=dict(labels=dict(run=17,module='调位与换人'),steps=[(1,20)],formations={})
        dev=SimpleNamespace(_resume_number=14)
        with patch.object(diagnostics._THREAD,'task',task,create=True),patch.object(diagnostics,'_write'):
            diagnostics.message('已核对本段 BBC 战斗脚本，private_setting')
            for stage in (*steps._STAGES,'梦火已提交','梦火目标恢复'):
                info=steps.progress(stage,dev,cause='等待编队页面超时，期望 confirm,edit,invalid，实际 private_error')
                for s in ('第 17 局','第 14 局','核对本段 BBC 脚本','队伍确认','队伍编制'):
                    self.assertIn(s,info)
                self.assertNotIn('private',info)
                self.assertNotIn('invalid',info)
            diagnostics.progress(17,18,'settled')
            self.assertNotIn('核对本段 BBC 脚本',steps.progress('助战选择',dev))

    def test_post_ember_handoff_and_restricted_button(self):
        from types import SimpleNamespace
        import diagnostics
        stage='种火处理后回关'
        dev=SimpleNamespace(_ember_return=dict(kind='train',following='store',limit=100,
                    counts=dict(train=52,store=0,sell=0),other='private'))
        task=dict(labels=dict(run=36,secret='private'),checkpoint=dict(kind='settled',credited=36,following=37))
        with patch.object(diagnostics._THREAD,'task',task,create=True):
            text=steps.progress(stage,dev)
            self.assertNotIn('52 张',steps.progress('网络重连',dev))
        for word in ('第 36 局已结算','第 37 局','已完成强化','52 张','还剩 48 张','存放'):
            self.assertIn(word,text)
        self.assertNotIn('private',text)
        self.assertIn('back_menu',steps.prompt(stage,'关卡'))
        self.assertTrue(steps.allowed(stage,'back_menu'))
        self.assertTrue(steps.allowed('周回启动回关','back_menu'))
        for name in steps._STAGES.keys()-{stage,'周回启动回关'}:
            self.assertFalse(steps.allowed(name,'back_menu'))

    def test_current_task_and_history(self):
        history = [('retry', 660, 540), ('close', 643, 579)]
        p = steps.prompt('礼装预览', '关卡甲', history)
        for word in ('关卡甲', '礼装预览', '满破', 'recheck', 'done', '复查',
                     'retry(660,540)', 'close(643,579)', '1280×720'):
            self.assertIn(word, p)
        self.assertLess(p.index('retry(660,540)'), p.index('close(643,579)'))
        self.assertNotIn('new_raid', p)
        self.assertNotIn('reset_filter', p)
        self.assertNotIn('关卡甲', steps.prompt('礼装预览', '关卡乙'))

    def test_restricted_actions(self):
        for stage, action in [('从者筛选', 'reset_filter'), ('助战选择', 'reselect'),
                              ('梦火首战回关', 'new_raid'), ('中断战斗', 'resume'),
                              ('结算回关', 'next'), ('支援失效回关', 'exit'),
                              ('闪退重登回关', 'chapter'), ('网络重连', 'retry')]:
            with self.subTest(stage=stage):
                self.assertTrue(steps.allowed(stage, action))
                self.assertIn(action, steps.prompt(stage, '关卡'))
                if action != 'retry':
                    self.assertFalse(steps.allowed('补给后返回', action))
        for stage in steps._STAGES:
            self.assertTrue(steps.allowed(stage, 'done'))
            for action in (None, {}, 'tap', 'pick_again', 'buy', 'sell', 'start', 'confirm', 'refill'):
                self.assertFalse(steps.allowed(stage, action))
        self.assertFalse(steps.allowed('未知', 'close'))
        self.assertFalse(steps.allowed('未知', 'done'))


class LocalReview(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((720, 1280, 3), np.uint8)
        self.quest = {'name': '关卡甲'}
        self.screen = self.enterContext(patch('resultvision.detect_frame', return_value={'kind': 'unknown'}))
        self.page = self.enterContext(patch('device.classify', return_value=None))
        self.assist = self.enterContext(patch('navigation.assist_page', return_value=False))
        self.hit = self.enterContext(patch('navigation.last_quest', return_value=None))

    def ready(self, stage):
        return steps.done(stage, self.frame, self.quest)

    def test_done_does_not_bypass_quest_name_check(self):
        for stage in ('支援失效回关', '闪退重登回关', '结算回关'):
            self.hit.return_value = (780, 270)
            self.assertFalse(self.ready(stage))
            self.hit.return_value = questguard.NamedPoint((780, 270))
            self.assertTrue(self.ready(stage))
        self.hit.side_effect = RuntimeError('多个标记')
        self.assertFalse(self.ready('支援失效回关'))

    def test_specific_matching_page_required(self):
        self.assist.return_value = True
        self.assertTrue(self.ready('助战选择'))
        self.assertFalse(self.ready('支援失效回关'))
        self.assertFalse(self.ready('助战后返回队伍'))
        self.page.return_value = 'confirm'
        self.assertTrue(self.ready('助战后返回队伍'))
        self.assertTrue(self.ready('补给后返回'))
        self.assertFalse(self.ready('礼装预览'))
        self.assertFalse(self.ready('助战选择'))
        for kind in ('ap', 'disconnect', 'defeat', 'support_lost'):
            self.screen.return_value = {'kind': kind}
            self.assertFalse(self.ready('补给后返回'))
            self.assertFalse(self.ready('网络重连'))

    def test_card_and_filter_anchors(self):
        with patch('filters.sv_dialog', return_value=True):
            self.assertTrue(self.ready('从者筛选'))
        self.page.return_value = 'ce'
        with patch('cardlayout.size', side_effect=[None, '小']):
            self.assertFalse(self.ready('卡片尺寸'))
            self.assertTrue(self.ready('卡片尺寸'))
        with patch('cevision._list_page', side_effect=[False, True]):
            self.assertFalse(self.ready('礼装预览'))
            self.assertTrue(self.ready('礼装预览'))

    def test_unrecognized_frames(self):
        self.assertFalse(steps.done('结算回关', self.frame[:360], self.quest))
        self.assertFalse(steps.done('结算回关', self.frame.astype(np.float32), self.quest))
        self.assertFalse(steps.done('未知', self.frame, self.quest))
        self.screen.assert_not_called()
        self.assertFalse(self.ready('网络重连'))
        self.screen.return_value = {'kind': 'battle'}
        self.assertTrue(self.ready('网络重连'))
        self.assertFalse(self.ready('结算回关'))

    def test_gear_requires_all_anchors(self):
        import gear
        for name, x, y in [('header', 1044, 3), ('close', 78, 18), ('skill', 562, 324)]:
            template = gear.REF[name]
            h, w = template.shape[:2]
            self.frame[y:y+h, x:x+w] = template
            self.assertEqual(self.ready('目标御主服预览'), name == 'skill')
        self.assertTrue(self.ready('服装列表滚动'))
        self.assertTrue(self.ready('御主装备页'))
        self.assertFalse(self.ready('编队页面'))

    def test_result_handoff_requires_both_template_matches(self):
        import navigation as nav
        for name, x, y in [('ceTouch', 505, 672), ('ceType', 595, 597)]:
            template = nav.REF[name]
            h, w = template.shape[:2]
            self.frame[y:y+h, x:x+w] = template
            self.assertEqual(self.ready('结算回关'), name == 'ceType')
        self.assertFalse(self.ready('补给后返回'))


if __name__ == '__main__':
    unittest.main()
