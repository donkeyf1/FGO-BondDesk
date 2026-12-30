"""310 局离线回归。只替换游戏、BBC、时间与线程调度，使用临时存档。"""
import csv
from copy import deepcopy
import io
import threading
import time
from types import SimpleNamespace
from unittest import TestCase

import bbc_embers
import bridge
import device
import ds_recovery
import embers
import engine
import lantern
import navigation
import overflow
import rotation_host as host
import stagegoals
import supply
import watch
from widget_control import RoundPause

if __package__:
    from . import test_batchcfg as fixture
else:
    import test_batchcfg as fixture


def marathon():
    template = fixture.bundle()
    original = list(csv.reader(io.StringIO(template['csv'].removeprefix('\ufeff'))))
    stream = io.StringIO(newline='')
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
    writer.writerow(original[0])
    steps = []
    for n in range(31):
        team = n % 2
        lo, hi = 10*n + 1, 10*n + 10
        steps.append(dict(deepcopy(template['steps'][team]), start=lo, end=hi))
        for row in original[1+team*6:7+team*6]:
            writer.writerow([lo, hi, *row[2:]])
    feeds = [dict(afterRun=at, id=sid, name='角色'+str(sid), count=1, level=12)
             for at, sid in ((80, 8), (210, 2))]
    return dict(template, steps=steps, runs=310, feeds=feeds, feedCount=2, csv=stream.getvalue())


class OfflineMarathon(TestCase):
    def setUp(self):
        self.lab = fixture.Switch()
        self.addCleanup(self.lab.doCleanups)
        self.lab.setUp()
        stub = self.lab.mock
        self.seconds = 0
        self.sessions = []
        self.cleaned = []
        self.teams = []
        self.attempted = set()
        # 只推进被测模块的时钟，不影响同进程其他测试的计时器。
        clock = SimpleNamespace(monotonic=lambda: self.seconds,
                                time=lambda: 1700000000 + self.seconds, strftime=time.strftime)
        for module in (host, supply, host.pd):
            stub(module, 'time', new=clock)
        stub(device, 'SERIAL', new=device.SERIAL)
        stub(supply, 'read', return_value=['黄金果实 消耗1个', '', '147/147'])
        stub(host, 'diagnostics')
        stub(host.dc, 'status', return_value={'ocr': True})
        stub(host.dc, 'devices', return_value=SimpleNamespace(transport=lambda serial: serial))
        stub(ds_recovery, 'enabled', return_value=False)
        stub(bbc_embers, 'check_version')
        stub(bridge, 'cap_available', return_value=False)
        stub(stagegoals, 'CapDetector')
        stub(navigation, 'last_quest', return_value=True)
        stub(overflow, 'detect', return_value=False)
        stub(embers, 'handle', side_effect=self.cleanup_bag)
        stub(lantern, 'to_list')
        stub(lantern, 'handle', side_effect=self.open_cap)
        self.jobs = host.Jobs()
        self.jobs.display.clock = clock.monotonic
        stub(self.jobs, 'notify_pause')
        # 在当前测试线程进入真实 Jobs.start 工作函数，异常也不会打开桌面弹窗。
        stub(host, 'threading', new=SimpleNamespace(Event=threading.Event,
             Thread=lambda target, daemon: SimpleNamespace(start=target)))
        self.key = self.jobs.register(dict(bundle=marathon(), manual=True, profile='1'*24,
             stamp=1700000000, session='2'*24, stageGoals=[dict(end=170, targets=[[2, 12]])]))['key']
        watch.launch.side_effect = self.play_batch

    def cleanup_bag(self, dev, bundle, step, cfg):
        checkpoint = engine.resume_info(bundle)
        self.assertEqual(checkpoint['state'], 'paused')
        self.assertFalse(checkpoint['pending'])
        self.assertNotIn('slots', [kind for kind, *_ in self.lab.leases])
        self.assertEqual(cfg, dev.guard())
        self.cleaned.append(checkpoint['next'] - 1)

    def open_cap(self, dev, bundle, events, options):
        event, = events
        at = event['afterRun']
        if at not in self.attempted:
            self.attempted.add(at)
            raise lantern.NeedBond(event)
        self.assertEqual(len(host.history(self.key)['extras'][str(at)]), 1)
        host.pd.record(options['profile'], event['id'], event['level'], 'done', self.key, at)

    def play_batch(self, dev, count, log, commit, cancelled, **kw):
        tracker = watch.Evidence(count)
        first = host.info(self.key)['next']
        extra = kw['levels'].extra
        lead = 8 if ((first - 1 - int(extra)) // 10) % 2 else 2
        self.assertEqual(self.lab.game[1], str(lead))
        self.assertEqual(dev.guard()['servant_1_name'], '角色'+str(lead))
        self.assertEqual(kw['order'], [1,0,2,3,4] if lead == 8 else [0,1,2,3,4])
        self.assertTrue(kw['manage_full'])
        control = kw['control']
        for number in range(first, first + count):
            self.teams.append(lead)
            if number == 3:
                # 首次明确看到 BBC 补给，后续仅估算，不能在结算时再加一枚。
                dev.supply.apple(None, 'gold')
                dev.supply.finish()
            # 同一结算连续出现三帧，只有一次入账，时间来自虚拟时钟。
            for kind, delay in (('battle', 0), ('victory', 119), ('victory', 1), ('victory', 0)):
                self.seconds += delay
                frame = dict(kind=kind, evidence=kind, proof=True)
                if tracker.accept(frame, self.seconds):
                    tracker.account(None, commit)
            self.assertEqual(tracker.won, number - first + 1)
            if extra or number in (1, 83, 84, 187, 188, 249, 250, 310):
                # 经过真实批次回调补录，再回放同一幅画面，不得重复写局数或 AP。
                rows=[None, [725, 20000-number], None, None, None]
                kw['update_scores'](tracker.won,rows)
                kw['update_scores'](tracker.won,rows)
            if extra:
                self.assertEqual(count, 1)
                continue
            if number in (83, 187, 249):
                self.assertTrue(control.request('now' if number == 187 else 'after'))
                action = control.take_result()
                self.assertTrue(action)
                raise RoundPause(immediate=action == 'now')
            if number in (24, 50, 80, 106, 134, 194, 225, 260, 291):
                raise overflow.Full(tracker.won)
            if number == 168:
                self.assertIsNotNone(kw['detector'])
                tracker.capped = True
                break
        return tracker

    def test_ten_hour_plan_through_three_restarts(self):
        first = 1
        for end, actual, skipped, extra, switches in (
                (83, 84, 0, 1, 8), (187, 102, 2, 0, 10), (249, 63, 0, 1, 6), (310, 61, 0, 0, 6)):
            answer = self.jobs.preflight(dict(first=first, last=310, key=self.key, mode='auto',
                autoSlots=True, scripts=[self.lab.mapping], serial='127.0.0.1:16384',
                endOnCap=True, autoFeed=True, catchUp=True,
                embers=dict(mode='store', stars=[5], nativeBBC=True, limit=0, authorized=False)))
            self.assertFalse(answer['ack'])
            status = self.jobs.start(dict(ticket=answer['ticket'], apMax=147, apStart=80))
            self.assertFalse(status['failed'], status['message'])
            self.assertFalse(status['busy'])
            self.assertEqual(self.lab.leases, [])
            self.assertEqual(self.lab.live, fixture.strategy())
            saved, widget = status['saved'], status['widget']
            self.assertEqual(saved['state'], 'done' if end == 310 else 'paused')
            self.assertFalse(saved['pending'])
            self.assertEqual(saved['next'], end+1)
            if end < 310:
                self.assertIn('立即暂停' if end == 187 else '预约暂停', status['message'])
            self.assertEqual(widget['canResume'], end != 310)
            self.assertEqual(widget['planned'], end)
            report = widget['report']
            self.assertEqual(report['phase'], saved['state'])
            self.assertEqual(report['elapsedMs'], actual*120000)
            self.assertEqual((report['runs'], report['skipped'], report['extra'], report['switches']),
                             (actual, skipped, extra, switches))
            self.assertTrue(report['applesEstimated'])
            self.assertEqual(report['apples']['stones'], 0)
            self.sessions.append(report)
            first = saved['next']
        self.assertEqual(self.seconds, 10*3600 + 20*60)
        self.assertEqual(sum(a != b for a,b in zip(self.teams, self.teams[1:])), 30)
        self.assertEqual(self.cleaned, [24, 50, 80, 106, 134, 194, 225, 260, 291])
        rec = status['history']
        self.assertEqual(rec['intervals'], [[1, 168], [171, 310]])
        self.assertEqual(len(rec['settledAt']), 308)
        self.assertEqual(rec['scoreRevision'],10)
        self.assertEqual(set(map(int,rec['scores'])),{1,83,84,187,188,249,250,310})
        self.assertEqual(rec['extras']['80'][0]['rows'][1],[725,19919])
        self.assertEqual(rec['extras']['210'][0]['rows'][1],[725,19789])
        self.assertEqual(rec['cuts'], [dict(after=168, end=170, targets=[[2,12]])])
        self.assertEqual({k: [r['id'] for r in v] for k,v in rec['extras'].items()},
                         {'80': [8], '210': [2]})
        self.assertEqual(sorted(r['afterRun'] for r in status['receipts']), [80, 210])
        # 310 场消耗 12400 AP。每次执行独立计自然回复，三次恢复沿用余量。
        self.assertEqual(sum(r['elapsedMs']//300000 for r in self.sessions), 122)
        self.assertEqual((rec['supply']['fruit']['gold'], rec['supply']['balance']), (83, 3))
        self.assertEqual(rec['supply']['observed']['gold'], 1)
        self.assertEqual(rec['supply']['projected']['gold'], 82)
        self.assertEqual([r['apples']['gold'] for r in self.sessions], [23, 27, 17, 16])
        self.assertEqual(sum(d['fruit']['gold'] for _,d in rec['supplyEvents']), 83)
        self.assertEqual(rec['supply']['stones'], 0)
