"""编队草稿、分段与正式格式往返，完全离线。"""
from copy import deepcopy
from unittest import TestCase

import live_plan
import live_teams as teams


def squad():
    doc = teams.fresh()
    slots = doc['segments'][0]['slots']
    for index, sid in ((0, 100100), (1, 800100), (3, 100500), (4, 101300), (5, 100300)):
        slots[index]['servant'] = sid
    slots[0].update(ce=9401970, rewardCe=9408990)
    return doc


class Teams(TestCase):
    def test_draft_is_not_executable_until_complete(self):
        doc = teams.fresh(6)
        self.assertTrue(teams.valid_draft(doc))
        self.assertEqual(doc['segments'][0]['slots'][5], '助战')
        with self.assertRaisesRegex(ValueError, '第 1 段第 1 位'):
            teams.compile_team(doc)
        doc['segments'][0]['end'] = 0
        doc['name'] = ''
        self.assertTrue(teams.valid_draft(doc))
        self.assertIn('无效', teams.range_issue(doc, 0))
        with self.assertRaises(ValueError):
            teams.compile_team(doc)

    def test_whole_slot_moves_across_all_segments(self):
        doc = squad()
        self.assertEqual(teams.append_segment(doc, 0), 1)
        first, second = doc['segments']
        second['slots'][0]['ce'] = None
        before = deepcopy(doc)
        teams.set_support(doc, 1)
        for part in (first, second):
            self.assertEqual(part['slots'][0], '助战')
            self.assertEqual(part['slots'][2]['rewardCe'], 9408990)
        self.assertEqual(first['slots'][2]['ce'], 9401970)
        self.assertIsNone(second['slots'][2]['ce'])
        teams.set_support(doc, 3)
        self.assertEqual(doc, before)
        for pos in (False, -1, 0, 7, 1.0, '1', None):
            with self.assertRaises(ValueError):
                teams.set_support(doc, pos)
        self.assertEqual(doc, before)

    def test_append_and_delete_keep_durations(self):
        doc = squad()
        parts = doc['segments']
        parts[0]['end'] = 3
        teams.append_segment(doc, 0)
        parts[1]['end'] = 4
        teams.append_segment(doc, 0)
        self.assertEqual([(p['start'], p['end']) for p in parts], [(1, 3), (4, 4), (5, 7)])
        self.assertEqual(teams.remove_segment(doc, 0), 0)
        self.assertEqual([(p['start'], p['end']) for p in doc['segments']], [(1, 1), (2, 4)])
        self.assertEqual(teams.remove_segment(doc, 1), 0)
        with self.assertRaises(ValueError):
            teams.remove_segment(doc, 0)

    def test_mutations_do_not_partially_apply(self):
        doc = squad()
        teams.append_segment(doc, 0)
        teams.append_segment(doc, 1)
        doc['segments'][2]['end'] = 0
        before = deepcopy(doc)
        with self.assertRaises(ValueError):
            teams.remove_segment(doc, 0)
        self.assertEqual(doc, before)
        doc['segments'][2]['slots'][0] = '助战'
        before = deepcopy(doc)
        with self.assertRaises(ValueError):
            teams.set_support(doc, 5)
        self.assertEqual(doc, before)
        for index in (-1, True, 3, None):
            for action in (teams.remove_segment, teams.append_segment, teams.range_issue):
                with self.assertRaises(ValueError):
                    action(doc, index)
        self.assertEqual(doc, before)

    def test_ranges(self):
        doc = squad()
        teams.append_segment(doc, 0)
        self.assertEqual(teams.range_issue(doc, 1), '')
        for start, why in ((10, '重叠'), (12, '缺局'), (False, '无效'), (0, '无效')):
            doc['segments'][1]['start'] = start
            self.assertIn(why, teams.range_issue(doc, 1))
            with self.assertRaisesRegex(ValueError, why):
                teams.compile_team(doc)
        doc = squad()
        doc['segments'][0]['end'] = 999998
        teams.append_segment(doc, 0)
        self.assertEqual(doc['segments'][1]['end'], 999999)
        with self.assertRaises(ValueError):
            teams.append_segment(doc, 0)

    def test_compile_and_roundtrip(self):
        doc = squad()
        teams.append_segment(doc, 0)
        teams.set_support(doc, 6)
        steps = teams.compile_team(doc)
        self.assertEqual(steps, live_plan._custom(doc))
        self.assertEqual(steps[0]['slots'][0]['ce'], '迦勒底午餐时光 · 满破')
        self.assertEqual(steps[0]['slots'][0]['grand'], '迦勒底之人 · 满破')
        self.assertEqual(teams.from_steps(steps), doc)
        doc['segments'][0]['slots'][1] = dict(servant='玛修·基列莱特')
        self.assertFalse(teams.valid_draft(doc))
        self.assertEqual(teams.compile_team(doc), steps)

    def test_slot_conflicts_and_support_mismatch(self):
        for key, value, why in [('servant', 100100, '重复上阵'), ('rewardCe', 9401970, '重复使用'),
                                ('ce', 9408990, '重复使用'), ('servant', None, '选择从者')]:
            doc = squad()
            doc['segments'][0]['slots'][1][key] = value
            self.assertTrue(teams.valid_draft(doc))
            with self.assertRaisesRegex(ValueError, '第 2 位.*' + why):
                teams.compile_team(doc)
        doc = squad()
        teams.append_segment(doc, 0)
        slots = doc['segments'][1]['slots']
        slots[0], slots[2] = slots[2], slots[0]
        self.assertFalse(teams.valid_draft(doc))
        with self.assertRaisesRegex(ValueError, '助战位置'):
            teams.compile_team(doc)

    def test_rejects_unknown_or_injected_fields(self):
        doc = squad()
        for bad in (None, [], {}, dict(doc, enabled=True), dict(doc, format='other'),
                    dict(doc, name='\n'), dict(doc, segments=[{}]), dict(doc, segments=[])):
            self.assertFalse(teams.valid_draft(bad))
            with self.assertRaises(ValueError):
                teams.compile_team(bad)
        for field, value in (('servant', True), ('ce', 0), ('ce', []), ('rewardCe', -1), ('feed', True)):
            doc = squad()
            doc['segments'][0]['slots'][0][field] = value
            self.assertFalse(teams.valid_draft(doc))
            with self.assertRaises(ValueError):
                teams.compile_team(doc)

    def test_tea_plan_can_roundtrip_and_new_segment_defaults_off(self):
        doc=squad()
        doc['segments'][0]['tea']=True
        teams.append_segment(doc,0)
        self.assertTrue(teams.valid_draft(doc))
        steps=teams.compile_team(doc)
        self.assertEqual([s['tea'] for s in steps],[True,False])
        self.assertEqual(teams.compile_team(teams.from_steps(steps)),steps)
        for bad in ('true',1,None,{},[]):
            doc['segments'][0]['tea']=bad
            self.assertFalse(teams.valid_draft(doc))
            with self.assertRaisesRegex(ValueError,'茶壶'):
                teams.compile_team(doc)

    def test_from_steps_refuses_lossy_conversion(self):
        for pos, field, value in ((None, 'tea', 1), (None, 'extra', 1), (0, 'form', '第一阶段'),
                                  (0, 'condition', '限制'), (0, 'ce', '迦勒底之人'), (0, 'name', '其他名字'),
                                  (2, 'grand', '迦勒底之人 · 满破')):
            steps = teams.compile_team(squad())
            obj = steps[0] if pos is None else steps[0]['slots'][pos]
            obj[field] = value
            before = deepcopy(steps)
            with self.assertRaises(ValueError):
                teams.from_steps(steps)
            self.assertEqual(before, steps)
