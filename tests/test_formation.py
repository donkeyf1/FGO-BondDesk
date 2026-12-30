"""离线编队测试。所有画面、识别结果和动作均来自内存。"""
from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock, call, patch

import runner
from formation import FormationIO, FormationTask
from formation_cards import Conflict, apply_equipment


CONFIRM = (None, 'before', 'confirm')
EDIT = (None, 'changed', 'edit')
FINAL = (None, 'saved', 'confirm')


class FormationTests(TestCase):
    def setUp(self):
        self.target = ['1', '2', '@support', '4', '5', '6']
        self.slots = [dict(name=sid, id=sid, ce='', grand='') for sid in self.target]
        self.slots[2].update(id='', name='助战')
        self.cards = {(n, 'ce'): '' for n in (1, 2, 4, 5, 6)}
        self.dev = Mock(support=3, own_only=True, mutable=(2, 4, 5, 6))
        self.dev.batch_formation = False
        self.dev.wait.return_value = CONFIRM
        self.dev.act.return_value = FINAL
        self.dev.servant.return_value = EDIT
        self.io = FormationIO(
            roster=Mock(return_value=self.target), faces=Mock(), crowns=Mock(return_value=set()),
            read_cards=Mock(return_value=(CONFIRM, self.cards, set())), read_editor=Mock(),
            equip_plan=Mock(return_value=EDIT), verify_form=Mock(),
        )
        self.log = Mock()
        self.cancelled = Mock(return_value=False)
        self.task = FormationTask(self.dev, self.slots, self.io, self.log, self.cancelled)
        self.locked = {0: '1', 2: '@support'}

    def test_timing_logs_readonly_and_failed_stage_without_error_payload(self):
        with patch('formation.perf_counter',side_effect=[0,.25,.75]):
            self.task.run(self.locked,switch=False,apply=False)
        summary=self.log.call_args.args[0]
        self.assertIn('编队只读 · 符合方案，共 0.75 秒',summary)
        self.assertIn('识别与调位 0.25 秒，礼装识别 0.50 秒',summary)
        self.slots[3]['ce']='午餐'
        self.io.equip_plan.side_effect=RuntimeError('隐藏异常内容')
        with self.assertRaisesRegex(RuntimeError,'隐藏异常内容'):
            self.task.run(self.locked,switch=False,apply=True)
        summary=self.log.call_args.args[0]
        self.assertIn('编队调整 · 中断',summary)
        self.assertIn('礼装调整',summary)
        self.assertNotIn('核对与保存',summary)
        self.assertNotIn('隐藏异常内容',summary)
        self.assertFalse(self.dev.batch_formation)

    def test_grand_phase_changes_only_when_member_selection_has_finished(self):
        self.io.crowns.return_value={6}
        self.io.roster.side_effect=[[*self.target[:5],'9'],self.target,self.target]
        self.slots[5]['grand']='午餐'
        final=(EDIT,{**self.cards,(6,'grand'):'午餐'},{6})
        self.io.read_editor.return_value=final
        with patch('formation.diagnostics.phase') as phase:
            def pick(*_):
                self.assertEqual(phase.call_args.args,('调位与换人',))
                return EDIT
            def fit(*_):
                self.assertEqual(phase.call_args.args,('礼装调整',))
                return final
            self.dev.servant.side_effect=pick
            task=replace(self.task,io=replace(self.io,fit_grand=fit))
            task.run(self.locked,switch=False,apply=True)
        self.io.crowns.assert_called_once_with(CONFIRM[1])
        self.assertEqual(phase.call_args.args,('保存编队',))

    def test_afterglow_gets_one_new_frame_and_never_repeats_input(self):
        from device import UnclearPortrait
        self.dev.batch_formation=True
        fresh=(None,'settled','edit')
        self.dev.snap.return_value=fresh
        self.io.roster.side_effect=[UnclearPortrait(),self.target]
        self.assertEqual(self.task.observe(EDIT),(fresh,self.target))
        self.dev.snap.assert_called_once()
        self.dev.act.assert_not_called()
        self.dev.servant.assert_not_called()

    def test_afterglow_does_not_ignore_changed_page_or_support(self):
        from device import UnclearPortrait
        self.dev.batch_formation=True
        self.dev.snap.return_value=FINAL
        self.io.roster.side_effect=UnclearPortrait()
        with self.assertRaisesRegex(RuntimeError,'原编队页'):self.task.observe(EDIT)
        self.io.roster.side_effect=RuntimeError('助战不符')
        with self.assertRaisesRegex(RuntimeError,'助战不符'):self.task.observe(EDIT)
        self.dev.snap.assert_called_once()

    def test_noop_and_readonly_never_apply(self):
        same = self.task.run(self.locked, switch=False, apply=True)
        self.assertTrue(same['same'])
        self.assertFalse(same['changed'])
        self.io.roster.return_value = [*self.target[:5], '9']
        self.cards[4, 'ce'] = Conflict('午餐')
        diff = self.task.run(self.locked, switch=False, apply=False)
        self.assertFalse(diff['same'])
        self.assertFalse(diff['changed'])
        self.assertEqual(diff['target_ids'], self.target)
        self.io.faces.assert_not_called()
        self.dev.reorder.assert_not_called()
        self.dev.servant.assert_not_called()
        self.io.equip_plan.assert_not_called()
        self.dev.act.assert_not_called()

    def test_replacement_rebuilds_grand_slots_before_equipping(self):
        before = [*self.target[:5], '9']
        self.slots[5].update(ce='其它五星', grand='检查报告')
        self.io.roster.side_effect = [before, self.target, self.target]
        old = {**self.cards, (6, 'ce'): '其它五星'}
        current = {**self.cards, (6, 'grand'): ''}
        desired = {**current, (6, 'grand'): '检查报告'}
        self.io.read_cards.side_effect = [(CONFIRM, old, set())]
        self.io.read_editor.side_effect = [(EDIT, current, {6}), (EDIT, desired, {6})]
        result = self.task.run(self.locked, switch=False, apply=True)
        self.assertTrue(result['changed'])
        self.assertEqual(result['cards'], desired)
        self.assertEqual(result['target_cards'], desired)
        self.io.faces.assert_called_once_with('6')
        self.dev.servant.assert_called_once_with(CONFIRM, 6, '6')
        self.assertEqual(self.io.read_editor.call_args_list, [
            call(self.dev, EDIT, self.target, old, before, slots=self.slots, observed_ids=self.target),
            call(self.dev, EDIT, self.target, slots=self.slots, observed_ids=self.target),
        ])
        self.io.equip_plan.assert_called_once_with(
            self.dev, EDIT, current, desired, self.target, {6}, self.slots)
        self.dev.act.assert_called_once_with(EDIT, (1159, 668), ('confirm',), save=True, delay=1.65)
        self.io.verify_form.assert_called_once_with('changed', self.slots)
        self.assertEqual(self.io.roster.call_count, 3)
        self.assertFalse(self.dev.batch_formation)

    def test_no_save_after_cancel_or_conflict(self):
        self.cancelled.return_value = True
        self.io.read_editor.return_value = (EDIT, self.cards, set())
        with self.assertRaisesRegex(RuntimeError, '未保存'):
            self.task.verify_and_save(EDIT, self.target, self.cards)
        self.cancelled.return_value = False
        self.io.read_editor.return_value = (EDIT, {**self.cards, (6, 'ce'): Conflict('午餐')}, set())
        with self.assertRaisesRegex(RuntimeError, '感叹号'):
            self.task.verify_and_save(EDIT, self.target, self.cards)
        self.dev.act.assert_not_called()

    def test_auto_return_does_not_resubmit_and_save_waits_for_confirm_only(self):
        self.io.read_editor.return_value = (FINAL, self.cards, set())
        self.task.verify_and_save(FINAL, self.target, self.cards)
        self.dev.act.assert_not_called()
        self.io.read_editor.return_value = (EDIT, self.cards, set())
        self.io.read_cards.side_effect = AssertionError('不应在保存后重扫编队')
        self.dev.act.return_value = EDIT
        with self.assertRaisesRegex(RuntimeError, '未返回队伍确认页'):
            self.task.verify_and_save(EDIT, self.target, self.cards)
        self.dev.act.assert_called_once()

    def test_change_two_members_then_correct_only_the_missed_slot_and_ce(self):
        before = [*self.target[:4], '8', '9']
        missed = [*self.target[:4], '8', '6']
        self.io.roster.side_effect = [before, missed, self.target, self.target]
        self.slots[3]['ce'] = '午餐'
        self.slots[4]['ce'] = '晚餐'
        desired = {**self.cards, (4,'ce'):'午餐', (5,'ce'):'晚餐'}
        partial = {**self.cards, (4,'ce'):'午餐'}
        self.io.read_editor.side_effect = [
            (EDIT, self.cards, set()), (EDIT, partial, set()), (EDIT, desired, set())]
        batch = []
        def select(frame, pos, sid):
            batch.append((self.dev.batch_formation, pos))
            return EDIT
        self.dev.servant.side_effect = select
        with patch('formation.diagnostics.incident') as incident:
            result = self.task.run(self.locked, switch=False, apply=True)
        self.assertEqual(batch, [(True,6),(True,5),(False,5)])
        self.assertEqual(incident.call_count, 2)
        self.assertEqual(self.io.equip_plan.call_count, 2)
        self.assertEqual(self.io.equip_plan.call_args.args[2:4], (partial, desired))
        self.assertEqual(result['cards'], desired)
        self.assertTrue(result['same'])
        self.dev.act.assert_called_once()
        self.io.read_cards.assert_called_once()

    def test_conflict_even_with_identical_text_triggers_repair(self):
        desired = {**self.cards, (4,'ce'):'午餐'}
        observed = {**self.cards, (4,'ce'):Conflict('午餐')}
        self.io.read_editor.side_effect = [(EDIT, observed, set()), (EDIT, desired, set())]
        with patch('formation.diagnostics.incident'):
            self.task.verify_and_save(EDIT, self.target, desired)
        self.io.equip_plan.assert_called_once()
        self.dev.act.assert_called_once()

    def test_missed_member_on_confirm_recovers_before_reading_dynamic_slots(self):
        before = [*self.target[:5], '9']
        self.io.roster.side_effect = [before, before, self.target]
        self.dev.servant.side_effect = [CONFIRM, EDIT]
        self.io.read_editor.return_value = (EDIT, self.cards, set())
        with patch('formation.diagnostics.incident'):
            result = self.task.run(self.locked, switch=False, apply=True)
        self.assertEqual(self.dev.servant.call_args_list, [call(CONFIRM,6,'6'),call(CONFIRM,6,'6')])
        self.assertEqual(self.io.read_editor.call_args_list[0].args[1], EDIT)
        self.assertTrue(result['same'])
        self.dev.act.assert_called_once()

    def test_no_save_persistent_mismatch_and_mode_resets(self):
        self.slots[3]['ce'] = '午餐'
        self.io.read_editor.return_value = (EDIT, self.cards, set())
        with patch('formation.diagnostics.incident'), self.assertRaisesRegex(RuntimeError, '4 号位通常礼装'):
            self.task.run(self.locked, switch=False, apply=True)
        self.assertEqual(self.io.equip_plan.call_count, 3)
        self.dev.act.assert_not_called()
        self.assertFalse(self.dev.batch_formation)

    def test_repair_releases_occupied_servant_and_never_saves_wrong_swap(self):
        before = [*self.target[:4], '6', '9']
        self.task.repair_members(EDIT, before, self.target)
        self.assertEqual(self.dev.servant.call_args_list, [call(EDIT, 5, '5'), call(EDIT, 6, '6')])
        self.dev.servant.reset_mock()
        rotated = [*self.target[:4], '6', '5']
        with self.assertRaisesRegex(RuntimeError, '互相占位'):
            self.task.repair_members(EDIT, rotated, self.target)
        self.dev.reorder.assert_not_called()
        self.dev.servant.assert_not_called()
        self.dev.act.assert_not_called()

    def test_repair_cannot_touch_protected_or_support(self):
        for pos in (0,2):
            before = self.target.copy()
            before[pos] = '9'
            with self.assertRaisesRegex(RuntimeError, '受保护'):
                self.task.repair_members(EDIT, before, self.target)
        self.dev.servant.assert_not_called()
        self.dev.act.assert_not_called()

    def test_cancellation_interrupts_batch_before_second_member(self):
        self.io.roster.return_value = [*self.target[:4], '8', '9']
        self.dev.servant.side_effect = lambda *_: setattr(self.cancelled, 'return_value', True) or EDIT
        with self.assertRaisesRegex(RuntimeError, '已停止'):
            self.task.run(self.locked, switch=False, apply=True)
        self.dev.servant.assert_called_once()
        self.dev.act.assert_not_called()
        self.assertFalse(self.dev.batch_formation)

    def test_legacy_entrypoint_binds_runtime_dependencies_and_guard(self):
        step = dict(_own_only=True, _forms_ok=True, _guard_cfg={'team': ['A']})
        with patch.object(runner, 'Device', return_value=self.dev), \
                patch.object(runner, 'targets', return_value=(self.slots, self.locked, 3)), \
                patch.object(runner, 'roster', self.io.roster), \
                patch.object(runner, 'read_cards', self.io.read_cards), \
                patch.object(runner.paladin, 'verify') as verify:
            result = runner.prepare(step, {}, self.log, self.cancelled, apply=False)
        self.assertTrue(result['same'])
        self.assertEqual(self.dev.guard.call_count, 2)
        self.assertEqual(self.dev.mutable, (2, 4, 5, 6))
        self.assertFalse(self.dev.inspect_dialogs)
        step['_guard_cfg']['team'].clear()
        self.assertEqual(self.dev.expected, {'team': ['A']})
        verify.assert_not_called()

    def test_equipment_conflict_can_be_handled_without_roster_actions(self):
        first, second = (2, 'ce'), (4, 'ce')
        current = {first: Conflict('午餐'), second: '午餐'}
        desired = {first: '', second: '午餐'}
        change = Mock(return_value=EDIT)
        reread = Mock()
        self.dev.cancelled.return_value = False
        apply_equipment(self.dev, EDIT, current, desired, self.target, set(), self.slots,
                        change_card=change, reread=reread, names=dict, has_ocr=lambda: False)
        self.assertEqual([(c.args[2], c.args[4]) for c in change.call_args_list],
                         [(first, ''), (second, ''), (second, '午餐')])
        reread.assert_not_called()
        self.dev.servant.assert_not_called()
        self.dev.act.assert_not_called()
