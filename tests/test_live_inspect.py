"""只用合成图和内存配置，禁止外部 OCR、游戏操作或 BBC 请求。"""
from unittest import TestCase
from unittest.mock import patch
import numpy as np

import live_inspect as li


class Inspect(TestCase):
    def setUp(self):
        for name in ('bridge._request', 'device.Device.run', 'subprocess.Popen', 'lantern.read', 'overflow.detect'):
            self.enterContext(patch(name, side_effect=AssertionError(name)))
        self.a = np.zeros((720,1280,3), np.uint8)
        self.cfg = dict(server='CH', assistIdx=2, addFriend=1, servant_0_name='甲', servant_3_name='乙',
                        round1_turn0_skill=[1, 2, 3, [12,2,4], 4, [5,1], [6,1]])

    def paste(self, name, x, y):
        t = li.nav.REF[name]
        h, w = t.shape[:2]
        self.a[y:y+h, x:x+w] = t

    def show(self, mode='page', page=None):
        return '\n'.join(li.inspect_frame((None, self.a, page), self.cfg, mode))

    def test_script_does_not_require_frame_and_tracks_swap(self):
        lines = li.inspect_frame(None, self.cfg, 'script')
        self.assertIn('脚本依赖', lines[1])
        self.assertIn('未引用', lines[2])
        self.assertIn('助战', lines[3])
        self.assertIn('换人', lines[4])
        self.assertIn('技能', lines[4])
        self.assertNotIn('脚本未引用', '\n'.join(li.inspect_frame(None, dict(self.cfg,specialKeys=[1]), 'script')))

    def test_image_required(self):
        self.assertIn('1280×720', li.inspect_frame(None, self.cfg, 'team')[0])
        self.assertIn('队伍确认', self.show('team'))
        with self.assertRaises(ValueError):
            self.show('unsupported')

    def test_checked_layout_and_target(self):
        t = li.cardlayout.icons()['中']
        self.a[650:650+len(t), 6:6+len(t[0])] = t
        msg = self.show('page', 'sv')
        self.assertIn('当前页面 · 从者选择', msg)
        self.assertIn('小图', msg)
        self.assertIn('中图', msg)
        self.assertIn('未识别到补给', self.show('supply', 'sv'))

    def test_confirm_tea_state(self):
        with patch.object(li.teapot, 'tea_state', return_value=False):
            self.assertIn('茶壶关闭', self.show('supply', 'confirm'))
            self.assertIn('出击道具识别', self.show('page', 'confirm'))

    def test_only_mark_confirmed_slot_and_crown(self):
        slots = [dict(slot=i, name=f'角色{i}', recognized=i!=2, score=.94) for i in range(1,7)]
        with patch.object(li.vision,'_identify',return_value=slots), patch.object(li.vision,'_support',return_value=4), \
             patch.object(li.runner,'_crowns',return_value={1}), patch.object(li.runner,'_bond_emblem',return_value=True), \
             patch.object(li.ce,'_inspect_card',return_value=dict(empty=True)):
            msg = self.show('team','confirm')
        self.assertIn('与游戏不符', msg)
        self.assertIn('1 号位  冠位 角色1', msg)
        self.assertNotIn('角色2', msg)
        self.assertIn('4 号位  助战', msg)
        self.assertIn('6 号位', msg)
        self.assertIn('单帧无法核实', msg)

    def test_ce_and_friend_limit_markers_are_read_only(self):
        self.paste('ceTouch',505,672)
        self.paste('ceType',595,597)
        self.assertIn('礼装展示', self.show('rewards'))
        self.a.fill(0)
        self.paste('friendTitle',447,167)
        self.paste('friendEnd',289,589)
        self.paste('friendLimit',445,279)
        self.paste('friendDisabled',815,591)
        self.assertIn('申请已满，结束', self.show('rewards'))

    def test_supply_prompt_and_lantern(self):
        self.paste('recoverHeader',535,37)
        self.paste('apCancel',380,537)
        self.paste('apDecide',780,537)
        self.assertIn('行动力回复 · 确认框', self.show('supply'))
        self.a.fill(0)
        for name in ('popup', 'question', 'decide', 'cancel'):
            x, y, tpl = li.lantern.CONTROLS[name]
            self.a[y:y+len(tpl),x:x+len(tpl[0])] = tpl
        self.assertIn('梦火 · 二次确认框', self.show('supply'))

    def test_no_ocr_for_unknown_exit(self):
        with patch.object(li.rv, '_templates', return_value={'exit':[], 'lost':[]}), \
             patch.object(li.rv, '_match', side_effect=[1., 0.]), \
             patch.object(li.rv, 'detect_frame', side_effect=AssertionError('OCR')):
            self.assertIn('退出弹窗', self.show('rewards'))

    def test_unrecognized_dialog_never_confirms_inventory_limit(self):
        with patch.object(li.overflow,'_buttons',return_value=[((1,1),())]), \
             patch.object(li.overflow,'_lines',return_value=[[0,1,2,3]]):
            self.assertIn('无法判断是否满仓', self.show('supply'))
