import io
import json
import unittest
import zipfile

import diagnostics
import ds_report


RID = '123456789abc'
BEFORE = 'recovery-20261224-120000-123abcdf.png'
AFTER = 'recovery-20261224-120001-123abcdf.png'
GAME = 'game-20261224-115959-123abcdf.png'


def report(rows, attach=True, added=(BEFORE, AFTER, GAME)):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        written = ds_report.write(z, rows, set(added), attach, diagnostics._overlay)
        if not written:
            assert not z.namelist()
            return None
    with zipfile.ZipFile(buffer) as z:
        return z.read('DeepSeek恢复索引.html').decode(), json.loads(z.read('ds-recoveries.json'))


def row(n, event, **extra):
    return dict(time=f'2026-12-24T12:00:0{n}', event=event, recoveryId=RID, **extra)


class RecoveryReport(unittest.TestCase):
    def setUp(self):
        self.rows = [
            row(1, 'DS介入', message='找不到 <位置>', scene='回关', task='abcdef01', stage=2,
                run=3, source='abc.py:13', raw='PRIVATE', response={'content': 'PRIVATE'}),
            row(2, '异常恢复', frames=[dict(file=BEFORE, page='recovery'), dict(file=GAME)]),
            row(3, '步骤', message='DeepSeek 建议重试'),
            row(4, '手帐操作', xy=[202, 365], action='tap', seq=8, sent=True, durationMs=20),
            row(5, '异常恢复', frames=[dict(file=AFTER, page='recovery')]),
            row(6, 'DS复查', message='页面已变化'),
            row(7, 'DS结束', outcome='recheck', message='交回本地核验'),
        ]

    def test_chronology_and_overlay(self):
        html, cases = report(reversed(self.rows))
        self.assertEqual(len(cases), 1)
        self.assertEqual(cases[0]['outcome'], 'recheck')
        self.assertEqual(cases[0]['events'][3]['beforeImage'], BEFORE)
        self.assertEqual(cases[0]['events'][3]['afterImage'], AFTER)
        self.assertIn(f'href="{AFTER}">操作后</a>', html)
        self.assertNotIn('已恢复', html)
        self.assertNotIn('PRIVATE', html + str(cases))
        for text in ('abc.py:13', '找不到 &lt;位置&gt;', '操作前', '操作后 #8', '页面已变化',
                     'DeepSeek 建议重试', '交回本地核验', 'cx="202" cy="365"', f'href="{GAME}"'):
            self.assertIn(text, html)
        self.assertLess(html.index(BEFORE), html.index('<svg'))
        self.assertLess(html.index('<svg'), html.index(AFTER))
        self.assertEqual(html.count('<svg'), 1)
        self.assertNotIn('marks', self.rows[1]['frames'][0])

    def test_statistics_group_by_build_skip_unresolved_and_cancellations(self):
        rows=[]
        for i,status in enumerate(('resolved','resolved','paused','stopped','recheck','unknown','paused')):
            common=dict(recoveryId=f'{i:012x}',build='a'*12 if i<6 else 'b'*12)
            rows.extend([dict(row(1,'DS介入',scene='<回关>'),**common),
                         dict(row(2,'DS复查'),**common)])
            if status!='unknown':
                rows.append(dict(row(3,'DS结束',outcome=status,elapsedMs=(i+1)*1000),**common))
        html,cases=report(rows)
        a,b=ds_report.statistics(cases)
        self.assertEqual((a['total'],a['resolvedPercent'],a['timed'],a['meanMs']),(6,66.7,5,3000))
        self.assertEqual(b['resolvedPercent'],0)
        self.assertIn('66.7%',html)
        self.assertNotIn('<回关>',html)
        self.assertIsNone(ds_report.statistics([{'outcome':'stopped'}])[0]['resolvedPercent'])

    def test_no_photos_and_invalid_paths(self):
        bad = '../' + AFTER
        self.rows[4]['frames'] = [dict(file=bad), dict(file=AFTER)]
        self.rows.insert(5, row(5, '手帐操作', xy=[1, 2], action='tap', seq=9))
        html, cases = report(self.rows, added=(BEFORE, bad))
        self.assertNotIn(AFTER, html + str(cases))
        self.assertNotIn('afterImage', cases[0]['events'][3])
        self.assertNotIn('beforeImage', cases[0]['events'][5])
        html, cases = report(self.rows, attach=False)
        self.assertNotIn('<img', html)
        self.assertNotIn('.png', html + str(cases))
        self.assertIn('#8 点击 (202, 365)', html)

    def test_separate_incomplete_and_resolved(self):
        other = dict(row(3, 'DS结束', outcome='resolved'), recoveryId='abcdef012345')
        html, cases = report(self.rows[:-1] + [other])
        self.assertEqual([c['outcome'] for c in cases], ['resolved', 'unknown'])
        self.assertIn('缺少结束记录', html)
        self.assertIn('已恢复', html)

    def test_legacy_logs(self):
        self.assertIsNone(report([dict(event='异常恢复'), dict(recoveryId='bad')]))
