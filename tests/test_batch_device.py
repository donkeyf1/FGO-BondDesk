"""批量调位、连续换人和编制页帧复用，只使用内存中的画面。"""
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np
import device


class BatchDeviceTests(TestCase):
    def setUp(self):
        self.dev = d = device.Device(Mock(), lambda: False)
        d.batch_formation = True
        d.support, d.mutable = 3, (4, 5, 6)
        d.guard, d.run = Mock(), Mock()
        self.image = np.zeros((720, 1280, 3), np.uint8)
        self.edit = (None, self.image, 'edit')
        self.confirm = (None, self.image, 'confirm')
        self.arrange = (None, self.image, 'arrange')
        self.ids = list('123456')
        self.sleep = self.enterContext(patch('device.time.sleep'))
        self.support = self.enterContext(patch('device.vision._support', return_value=3))
        self.scan = self.enterContext(patch('device.roster', return_value=list('123645')))

    def prepare_swaps(self):
        d = self.dev
        d.run.reset_mock()
        d.act = Mock(side_effect=[self.arrange, self.confirm])
        d.peek = Mock(return_value=self.arrange)
        d.wait = Mock(return_value=self.arrange)
        return d

    def test_batch_checks_arrange_once_before_submit(self):
        d = self.prepare_swaps()
        result = d.reorder(self.confirm, self.ids, [(6,4), (6,5)])
        self.assertEqual(result[1], list('123645'))
        self.assertEqual((d.guard.call_count, d.peek.call_count, d.run.call_count), (2,2,2))
        d.wait.assert_called_once_with(('arrange',))
        self.scan.assert_called_once()
        self.assertTrue(d.act.call_args.kwargs['save'])

    def test_repairs_only_missed_swap(self):
        d = self.prepare_swaps()
        self.scan.side_effect = [list('123654'), list('123645')]
        d.reorder(self.confirm, self.ids, [(6,4), (6,5)])
        self.assertEqual(d.run.call_count, 3)
        self.assertEqual(d.run.call_args.args[3:7], (1149,284,949,284))
        self.assertEqual(self.scan.call_count, 2)

    def test_still_wrong_or_locked_changed_never_submits(self):
        for ids in [list('123456'), list('423156'), list('123457')]:
            d = self.prepare_swaps()
            self.scan.return_value = ids
            with self.assertRaises(RuntimeError):
                d.reorder(self.confirm, self.ids, [(5,4)])
            self.assertEqual(d.act.call_count, 1)
            self.assertLessEqual(d.run.call_count, 2)

    def test_does_not_move_support_or_locked_slot(self):
        d = self.prepare_swaps()
        for src in (1,2,3):
            with self.assertRaises(RuntimeError):
                d.reorder(self.confirm, self.ids, [(src,5)])
            with self.assertRaises(RuntimeError):
                d.servant(self.edit, src, '7')
        d.act.assert_not_called()
        self.support.return_value = 4
        with self.assertRaisesRegex(RuntimeError,'助战'):
            d.reorder(self.confirm, self.ids, [(5,4)])
        d.run.assert_not_called()

    def test_batch_servant_keeps_face_check_without_intermediate_scan(self):
        d = self.dev
        page = (None,self.image,'sv')
        d.act = Mock(side_effect=[page, self.edit])
        d.find_servant = Mock(return_value=(page,(120,270)))
        self.assertIs(d.servant(self.edit,4,'7'),self.edit)
        self.assertEqual(d.act.call_args.kwargs['target'],'7')
        self.scan.assert_not_called()

    def test_recent_frame_can_open_own_slot_once(self):
        d = self.dev
        d._frame = Mock(side_effect=[self.edit, (None,self.image,'dialog'), self.confirm])
        frame = d.wait(('edit',))
        d.act(frame, (749,475), ('dialog',))
        d.guard.assert_called_once()
        d.run.assert_called_once_with('shell','input','tap',749,475)
        with self.assertRaisesRegex(RuntimeError, '页面发生'):
            d.act(frame, (749,475), ('dialog',))
        d.run.assert_called_once()

    def test_expired_frame_and_save_require_new_capture(self):
        d = self.dev
        for point,save in [((749,287),False), ((1159,668),True)]:
            d._frame = Mock(side_effect=[self.edit, self.confirm])
            with patch('device.time.monotonic', return_value=1.) as clock:
                frame = d.wait(('edit',))
                if not save:clock.return_value = 1.5
                with self.assertRaisesRegex(RuntimeError,'页面发生'):
                    d.act(frame, point, ('confirm',), save=save)
        d.run.assert_not_called()

    def test_fast_open_checks_support_and_guard(self):
        d = self.dev
        d._frame = Mock(return_value=self.edit)
        self.support.return_value = 4
        with self.assertRaisesRegex(RuntimeError, '助战'):
            d.act(d.wait(('edit',)),(749,287),('sv',))
        d.guard.side_effect = RuntimeError('已停止')
        with self.assertRaisesRegex(RuntimeError, '已停止'):
            d.act(d.wait(('edit',)),(749,475),('ce',))
        d.run.assert_not_called()

    def test_delayed_preview_rereads_without_second_tap(self):
        d = self.dev
        old = (None,self.image,'ce')
        changed = (None,self.image.copy(),'ce')
        changed[1][200:316,100:220] = 255
        d.peek = Mock(return_value=old)
        d.wait = Mock(side_effect=[old,changed])
        with patch('cardlayout.size',return_value='中'), \
                patch('cevision.first_choice',return_value=dict(x=450,y=500)):
            self.assertIs(d.act(old,(450,500),('ce',),card=('目标','available')),changed)
        d.run.assert_called_once()
        self.assertLess(self.sleep.call_args_list[0].args[0],.5)

    def test_recent_ce_decide_reuses_button_but_never_target_location(self):
        d = self.dev
        page = (None,self.image,'ce')
        d._frame = Mock(side_effect=[page,self.edit,page,self.edit])
        with patch('cardlayout.size', return_value='中'), patch('cevision._list_page', return_value=True):
            d.act(d.wait(('ce',)),(1129,302),('edit',))
            d.run.assert_called_once_with('shell','input','tap',1129,302)
            with self.assertRaisesRegex(RuntimeError,'页面发生'):
                d.act(d.wait(('ce',)),(404,511),('ce',),card=('目标','available'))
        d.run.assert_called_once()

    def test_recent_grand_dialog_only_for_its_own_buttons(self):
        d=self.dev
        dialog=(None,self.image,'dialog')
        d._frame=Mock(side_effect=[dialog,self.edit,dialog,self.confirm])
        with patch('cevision._grand_dialog',return_value=True):
            d.act(d.wait(('dialog',)),(439,561),('edit',))
            self.assertEqual(d._frame.call_count,2)
            with self.assertRaisesRegex(RuntimeError,'页面发生'):
                d.act(d.wait(('dialog',)),(839,563),('edit',))
        d.run.assert_called_once_with('shell','input','tap',439,561)

    def test_filter_commit_uses_only_fresh_verified_menu(self):
        import filters
        d = self.dev
        menu = object.__new__(filters.Menu)
        menu.dev, menu.kind, menu.a = d, 'sv', self.image
        menu.valid = Mock(return_value=True)
        d.wait = Mock(return_value=(None,self.image,'sv'))
        d.peek = Mock(return_value=self.edit)
        with patch('filters.button', return_value=True):
            menu.read_at = filters.time.monotonic()
            menu.apply(True,lambda a: a is self.image)
            d.peek.assert_not_called()
            menu.read_at = filters.time.monotonic()-1
            with self.assertRaisesRegex(RuntimeError, '未提交'):
                menu.apply(True,lambda a: True)
        d.run.assert_called_once()
