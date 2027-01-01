"""从实机测试器导入三个格式的模拟文件，不需要账号、BBC 或模拟器。"""
import csv
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import live_plan
import planbundle


def example():
    slots = [dict(servant=100100, ce='迦勒底午餐时光'), dict(servant='玛修·基列莱特'), '助战',
             dict(servant='100500', rewardCe=9408990), dict(servant='齐格飞'), dict(servant='阿蒂拉')]
    return dict(format='bond-desk-teams/1', name='两段轮换', segments=[
        dict(start=1, end=10, slots=slots),
        dict(start=11, end=20, slots=[*slots[:3], dict(servant=101300), *slots[4:]])])


class LivePlan(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / '测试.json'

    def read(self, doc):
        self.path.write_text(json.dumps(doc, ensure_ascii=False), 'utf-8-sig')
        return live_plan.load(self.path)

    def test_custom_to_runner(self):
        a, b = self.read(example())
        self.assertEqual(set(a), {'start', 'end', 'slots', 'tea'})
        self.assertEqual(set(a['slots'][0]), set(planbundle.SLOT_KEYS))
        self.assertEqual(a['slots'][0]['ce'], '迦勒底午餐时光 · 满破')
        self.assertEqual(a['slots'][1]['id'], '800100')
        self.assertEqual(a['slots'][2]['name'], '助战')
        self.assertEqual(a['slots'][3]['grand'], '迦勒底之人 · 满破')
        self.assertEqual(b['slots'][3]['id'], '101300')
        self.assertFalse(a['tea'] or b['tea'])

    def test_typo_zero_empty_boolean_or_duplicate_rejected(self):
        for field in ('ce', 'rewardCe', 'servant'):
            for value in (0, '0', '', ' ', False, '玛修基列莱错', [], {}, 9401970.0):
                with self.subTest(field=field, value=value):
                    plan = example()
                    plan['segments'][0]['slots'][0][field] = value
                    with self.assertRaises(ValueError):
                        self.read(plan)
        for field, value in [('rewardCe', '迦勒底之人'), ('servant', '800100'), ('cee', None),
                             ('servant', '阿尔托莉雅·潘德拉贡')]:
            plan = example()
            plan['segments'][0]['slots'][0][field] = value
            with self.assertRaises(ValueError):
                self.read(plan)
        plan = example()
        plan['segments'][0]['slots'][0]['ce'] = None
        self.assertEqual(self.read(plan)[0]['slots'][0]['ce'], '')

    def test_optional_tea_is_not_an_authorization(self):
        doc=example()
        doc['segments'][0]['tea']=True
        doc['segments'][1]['tea']=False
        self.assertEqual([s['tea'] for s in self.read(doc)],[True,False])
        for field,value in [('tea',1),('tea','false'),('tea',None),('allow_items',True)]:
            with self.subTest(field=field,value=value):
                bad=example()
                bad['segments'][0][field]=value
                with self.assertRaises(ValueError):
                    self.read(bad)

    def test_bad_boundaries_and_support(self):
        for start in (True, 0, 10, 12, 1000000):
            plan = example()
            plan['segments'][1]['start'] = start
            with self.assertRaises(ValueError):
                self.read(plan)
        plan = example()
        slots = plan['segments'][1]['slots']
        slots[0], slots[2] = slots[2], slots[0]
        with self.assertRaisesRegex(ValueError, '助战位置'):
            self.read(plan)

    def test_equipment_scope_and_mixed_ids(self):
        plan=example()
        plan['segments'][0]['slots'][0]['rewardCe']=9401970
        with self.assertRaisesRegex(ValueError,'第 1 位报酬提升礼装.*第 1 位通常礼装'):
            self.read(plan)
        slots=self.read(example())[0]['slots']
        slots[2]['ce']=slots[0]['ce']
        slots[4]['ce']=slots[5]['ce']='其它五星'
        live_plan.check_equipment(slots,'第 1 局')

    def test_five_star_never_mix_either_order_and_ignore_support(self):
        slots=self.read(example())[0]['slots']
        slots[2]['ce']='迦勒底午餐时光'
        live_plan.check_equipment(slots,'第 1 局')
        slots[4]['grand']='迦勒底午餐时光'
        for _ in range(2):
            with self.assertRaisesRegex(ValueError,'第 5 位报酬提升礼装.*第 1 位通常礼装.*不能混用'):
                live_plan.check_equipment(slots,'第 1 局')
            slots[0]['ce'],slots[4]['grand']=slots[4]['grand'],slots[0]['ce']

    def test_five_star_remaining_inventory_and_hard_cap(self):
        slots=self.read(example())[0]['slots']
        name='迦勒底午餐时光'
        for row in slots:
            row['ce']=name
        for owned in [None, {}, {'ce_unmerged':{9401970:7}}]:
            live_plan.check_equipment(slots,'第 1 局',owned=owned)
            slots[1]['grand']=name
            with self.assertRaisesRegex(ValueError,'未满破可用 5 张'):
                live_plan.check_equipment(slots,'第 1 局',owned=owned)
            slots[1]['grand']=''
        for count in range(5):
            with self.assertRaisesRegex(ValueError,'没有可用未满破库存' if not count else f'未满破可用 {count} 张'):
                live_plan.check_equipment(slots,'测试',owned={'ce_unmerged':{9401970:count}})
        with self.assertRaisesRegex(ValueError,'没有可用未满破库存'):
            live_plan.check_equipment(slots,'测试',owned={'ce':{9401970:1},'ce_unmerged':{9401970:5}})

    def test_support_is_borrowed_at_either_level_even_when_not_owned(self):
        for own in ('', '迦勒底之人', '迦勒底之人 · 满破'):
            for borrowed in ('迦勒底之人', '迦勒底之人 · 满破'):
                inventory={'ce_complete':True}
                if own:
                    inventory['ce' if own.endswith('满破') else 'ce_unmerged']={9408990:1}
                slots=[{'ce':own},{'name':'助战','ce':borrowed}]
                live_plan.check_equipment(slots,'测试',owned=inventory)
                slots.reverse()
                live_plan.check_equipment(slots,'测试',owned=inventory)

    def test_custom_requires_mlb_even_when_unmerged_available(self):
        self.read(example())
        for owned in [{'ce':{9401970:0}}, {'ce_unmerged':{9401970:5}}]:
            with self.assertRaisesRegex(ValueError,'没有可用满破库存'):
                live_plan.load(self.path,owned=owned)
        live_plan.load(self.path,owned={'ce':{9401970:2},'ce_unmerged':{9401970:4}})

    def test_four_star_stacks_remain_independent(self):
        owned={'ce':{9405720:2}, 'ce_unmerged':{9405720:2}}
        slots=[{'ce':'一阳来复 · 满破','grand':'一阳来复'} for _ in range(2)]
        live_plan.check_equipment(slots,'测试',owned=owned)
        slots.append({'ce':'一阳来复'})
        with self.assertRaisesRegex(ValueError,'未满破可用 2 张'):
            live_plan.check_equipment(slots,'测试',owned=owned)

    def test_same_series_cannot_stack_even_across_limit_break_status(self):
        for first,second in [(9400970,9400980),(9308160,9308100)]:
            plan=example()
            slots=plan['segments'][0]['slots']
            slots[1]['ce']=first
            slots[4]['rewardCe']=second
            with self.assertRaisesRegex(ValueError,'第 5 位报酬提升礼装.*同系列合计可用 1 张.*第 2 位通常礼装'):
                self.read(plan)
            rows=self.read(example())[0]['slots']
            rows[1]['ce']=live_plan._tables()[1].ids[first]['name']
            rows[2]['ce']=live_plan._tables()[1].ids[second]['name']+' · 满破'
            live_plan.check_equipment(rows,'测试')
            rows[4]['grand']=rows[2]['ce']
            with self.assertRaisesRegex(ValueError,'同系列'):
                live_plan.check_equipment(rows,'测试')

    def test_import_checks_known_inventory_without_disabling_other_cards(self):
        plan=example()
        slots=plan['segments'][0]['slots']
        slots[1]['ce']=slots[4]['rewardCe']=9405720
        self.read(plan)
        live_plan.load(self.path,owned={'ce':{9405720:2}})
        with self.assertRaisesRegex(ValueError,'满破可用 1 张'):
            live_plan.load(self.path,owned={'ce':{9405720:1}})

    def test_bundle_and_csv_verify_content_and_strip_permissions(self):
        steps = self.read(example())
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(['起始局', '结束局', '位置', '从者', '普通礼装', '冠位礼装', '茶壶',
                         '战斗形象', '礼装形象条件', '从者ID', '职阶'])
        for part in steps:
            for i, s in enumerate(part['slots'], 1):
                writer.writerow([part['start'], part['end'], i, s['name'], s['ce'], s['grand'], '',
                                 s['form'], s['condition'], s['id'], s['class']])
        path = self.root / '轮换.csv'
        path.write_bytes(buf.getvalue().encode('utf-8-sig'))
        self.assertEqual(live_plan.load(path), steps)
        mixed = buf.getvalue().replace('迦勒底之人 · 满破','迦勒底午餐时光')
        path.write_text(mixed,'utf-8')
        with self.assertRaisesRegex(ValueError,'不能混用'):
            live_plan.load(path)
        event = dict(id=800100, afterRun=10, name='玛修·基列莱特', level=11, count=1)
        bundle = dict(format=planbundle.SCHEMA, quest=dict(name='测试'), runs=20, csv=buf.getvalue(),
                      steps=steps, feeds=[event], feedCount=1)
        self.assertEqual(self.read(bundle), steps)
        clash=buf.getvalue().replace('迦勒底之人','迦勒底午餐时光')
        path.write_text(clash,'utf-8')
        steps[0]['slots'][3]['grand']=steps[0]['slots'][0]['ce']
        for check in (lambda:live_plan.load(path),lambda:self.read(dict(bundle,csv=clash))):
            with self.assertRaisesRegex(ValueError,'第 4 位报酬提升礼装.*第 1 位通常礼装'):
                check()
        steps[0]['slots'][3]['grand']='迦勒底之人 · 满破'
        bundle['steps'][1]['slots'][3]['ce'] = '未核对'
        with self.assertRaisesRegex(ValueError, 'CSV 不一致'):
            self.read(bundle)

    def test_size_limit_and_duplicate_fields(self):
        with patch.object(planbundle, 'LIMIT', 8), self.assertRaisesRegex(ValueError, '32 MiB'):
            self.read(example())
        self.path.write_text('{"format":1,"format":2}', 'utf8')
        with self.assertRaisesRegex(ValueError, '重复字段'):
            live_plan.load(self.path)
