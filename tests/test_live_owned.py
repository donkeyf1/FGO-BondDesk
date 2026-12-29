"""模拟最近一次登录的持有清单，禁止读取真实同步目录。"""
from unittest import TestCase
from unittest.mock import patch

import live_owned


def person(sid):
    return dict(svtId=sid, status='2', friendship=1000, friendshipRank='2', friendshipExceedCount=0)


def card(sid, level=1, limit=0, status=0):
    return dict(svtId=sid, lv=level, limitCount=limit, status=status)


class Owned(TestCase):
    def setUp(self):
        captures = self.enterContext(patch.object(live_owned.local_data, 'Captures'))
        self.latest = captures.return_value.latest
        self.data = dict(userSvtCollection=[person('100100')], userSvt=[card(100100, 20)])
        self.latest.return_value = dict(profile='private', data=self.data, resources={'stone': 8})

    def test_latest_and_ready(self):
        self.latest.assert_not_called()
        self.data['userSvt'] += [card('100100', '90', '4'), card(100100, 120, status='5'),
                                 card('9408990', limit=1), card(9408990, limit='4')]
        self.assertEqual(live_owned.read(), {'servant': {100100: 90}, 'ce': {9408990: 1}, 'ce_unmerged': {}, 'ce_complete': True})
        self.latest.assert_called_once_with()

    def test_five_star_capture_limits_and_missing_cards(self):
        self.data['userSvt'] += [card(9401970, limit=k) for k in (0,4,4,3)]
        self.data['userSvt'] += [card(9408990, limit=1) for _ in range(6)]
        result=live_owned.read()
        self.assertEqual(result['ce'], {9401970:1})
        self.assertEqual(result['ce_unmerged'], {9408990:5})
        for sid,limits in [(9401970,(1,0)),(9408990,(0,5)),(9409490,(0,0))]:
            self.assertEqual(tuple(live_owned.live_plan.card_limit(sid,result,mlb=m) for m in (True,False)),limits)

    def test_count_by_status_and_ignore_storage(self):
        self.data['userSvt'] += [card(9405720, limit=k) for k in (4, 4, 1, 2, 3)]
        self.data['userSvt'].append(card(9405720, limit=4, status=4))
        result = live_owned.read()
        self.assertEqual(result['ce'], {9405720: 2})
        self.assertEqual(result['ce_unmerged'], {9405720: 3})

    def test_no_storage_unowned_or_incomplete_servants(self):
        self.data['userSvtCollection'] += [
            person(100500), person(101300), dict(person(100200), status=1),
            dict(person(100300), friendship=None), person(123456789)]
        self.data['userSvt'] += [card(101300, status=4), card(100200), card(100300), card(123456789)]
        self.data['userSvtStorage'] = [card(100500), card(9401970, limit=4)]
        self.assertEqual(live_owned.read(), {'servant': {100100: 20}, 'ce': {}, 'ce_unmerged': {}, 'ce_complete': True})

    def test_mash_is_retained_without_active_base(self):
        self.data['userSvtCollection'].append(person(800100))
        self.data['userSvt'].append(card(800190, 100))
        self.assertEqual(live_owned.read()['servant'], {100100: 20, 800100: 0})
        self.data['userSvt'].append(card(800100, 90, 4))
        self.assertEqual(live_owned.read()['servant'][800100], 90)

    def test_only_selectable_active_mlb(self):
        self.data['userSvt'] += [card(9408990, limit=3), card(9401970, limit=4, status=4),
                                 card(9408810, limit=4), card(9999999, limit=4)]
        self.assertEqual(live_owned.read()['ce'], {})

    def test_no_data_or_bad_snapshot(self):
        for snapshot in (None, {}, {'data': {}}, {'data': dict(self.data, userSvt=[])},
                         {'data': dict(self.data, userSvtCollection=[])}):
            with self.subTest(snapshot=snapshot):
                self.latest.return_value = snapshot
                with self.assertRaisesRegex(ValueError, '登录数据'):
                    live_owned.read()

    def test_error_message_never_contains_source_details(self):
        self.latest.side_effect = RuntimeError('private-user-or-file')
        with self.assertRaisesRegex(ValueError, '同步目录') as exc:
            live_owned.read()
        self.assertNotIn('private', str(exc.exception))
        self.assertIsNone(exc.exception.__context__)
