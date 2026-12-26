import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import numpy as np

import diagnostics as dg
from rotation_host import Jobs


class JournalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.startPatch(patch.object(dg.dc, 'USER', self.root))
        self.startPatch(patch.object(dg.dc, 'path', return_value=self.root/'MuMu'/'adb.exe'))
        self.startPatch(patch.object(dg.dc, 'status', return_value=dict(bbcVersion='3.96')))
        self.addCleanup(dg.finish, False)
        self.jobs = Jobs()
        self.plan = {'steps':[{'start':1,'end':3}, {'start':4,'end':6}]}
        self.frame = np.zeros((720,1280,3), np.uint8)

    def startPatch(self, p):
        p.start()
        self.addCleanup(p.stop)

    def api(self, op, **kw):
        return self.jobs.api(dict(op='diag-'+op, **kw))

    def archive(self, **kw):
        data = base64.b64decode(self.api('export', **kw)['content'])
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            return {name:z.read(name) for name in z.namelist()}

    def test_automatic_crops_related_to_errors_and_opt_out(self):
        self.assertTrue(self.api('info')['details'])
        for i in range(7):
            dg.start('auto',self.plan,1,6)
            dg.recognition(self.frame,'ce','PNG')
            dg.error('run',RuntimeError('预览不符'))
            dg.finish(True)
        files=self.archive()
        names=[k for k in files if k.startswith('view-')]
        self.assertEqual(len(names),6)
        events=[json.loads(line) for k,b in files.items() if k.endswith('jsonl') for line in b.splitlines()]
        self.assertEqual(set(names),{x['detailImage'] for x in events if x['event']=='任务暂停'} & set(files))
        self.assertTrue(all(x['recent'][-1]['page']=='ce' for x in events if x['event']=='报错'))
        self.assertFalse(self.api('set',details=False)['details'])
        self.assertFalse(any(x.endswith('.png') for x in self.archive()))

    def test_capacity_crop_survives_transition_without_saving_map(self):
        dg.start('auto',self.plan,1,6)
        dg.remember_full(self.frame)
        dg.recognition(self.frame,None,'PNG')
        dg.finish(True)
        self.assertEqual(self.api('info')['count'],1)
        import cv2
        crop=next(data for name,data in self.archive().items() if name.startswith('view-'))
        self.assertEqual(cv2.imdecode(np.frombuffer(crop,np.uint8),1).shape,(490,878,3))

    def test_journal(self):
        self.assertFalse(self.api('info')['enabled'])
        dg.start('auto', self.plan, 1, 6)
        self.jobs.log('换段准备  ·  custom-secret-name')
        self.jobs.log('准备第 4 至 6 局。')
        dg.recognition(self.frame, 'edit', 'PNG')
        dg.recognition(self.frame, 'edit', 'PNG')
        dg.recognition(self.frame, 'dialog', 'RAW')
        self.jobs.log('第 5 局已结算，羁绊。')
        try:
            try:
                raise FileNotFoundError(r'C:\Users\example\1234567')
            except OSError as exc:
                raise RuntimeError(r'未核验 D:\Users\test\private_folder\mock.json，127.0.0.1:5555，token=HiddenToken') from exc
        except RuntimeError as exc:
            dg.error('run', exc)
        dg.finish(True)
        self.assertFalse(self.api('info')['image'])
        files = self.archive()
        self.assertFalse(any(s.startswith('game-') for s in files))
        journal = next(d for k,d in files.items() if k.endswith('.jsonl')).decode('utf8')
        for field in ('custom-secret-name','private_folder','Users','5555','127.0','HiddenToken','1234567'):
            self.assertNotIn(field, journal)
        rows = list(map(json.loads,journal.splitlines()))
        self.assertEqual(rows[0]['emulator'], 'MuMu')
        self.assertEqual(rows[0]['bbc'], '3.96')
        self.assertEqual(rows[0]['version'], dg.dc.VERSION)
        self.assertEqual([r['page'] for r in rows if 'page' in r], ['edit','dialog'])
        self.assertEqual(rows[-2]['stage'], 2)
        self.assertEqual(rows[-2]['run'], 5)
        self.assertEqual([e['type'] for e in rows[-2]['trace']], ['RuntimeError','FileNotFoundError'])
        self.assertTrue(any('test_diagnostics.py:' in f for f in rows[-2]['trace'][0]['frames']))

    def test_separate_capture_and_export_consent(self):
        self.assertTrue(self.api('set', enabled=True)['enabled'])
        for pause, cancelled, saved in ((False,False,False), (True,True,False), (True,False,True)):
            dg.start('team', self.plan, 2, 6)
            dg.recognition(self.frame, 'edit', 'PNG')
            dg.finish(pause, cancelled)
            self.assertEqual(bool(self.api('info')['image']), saved)
        name = self.api('info')['image']
        self.assertNotIn(name,self.archive())
        self.assertNotIn(name,self.archive(attach=1,image=name))
        with self.assertRaises(ValueError):
            self.archive(attach=True, image='stale')
        self.assertTrue(self.archive(attach=True,image=name)[name].startswith(b'\x89PNG'))
        self.assertFalse(self.api('set',enabled=False)['image'])
        self.assertFalse((dg._dir()/name).exists())
        with self.assertRaises(ValueError):
            self.archive(attach=True,image=name)

    def test_unrecognized_and_stale_frames_not_saved(self):
        self.api('set',enabled=True)
        dg.start('auto',self.plan,1,2)
        dg.recognition(self.frame,'confirm','PNG')
        dg.finish(True,failure=False)
        self.assertFalse(self.api('info')['image'])
        dg.start('check',self.plan,1,2)
        with patch('resultvision.detect_frame',return_value={'kind':'unknown'}):
            dg.recognition(self.frame,None,'RAW')
            dg.finish(True)
        self.assertFalse(self.api('info')['image'])
        dg.start('auto',self.plan,1,2)
        with patch('diagnostics.time.monotonic',return_value=0):
            dg.recognition(self.frame,'confirm','PNG')
        with patch('diagnostics.time.monotonic',return_value=60):
            dg.finish(True)
        self.assertFalse(self.api('info')['image'])

    def test_verified_filter_dialog_can_be_saved_only_with_consent(self):
        for enabled in (False,True):
            self.api('set',enabled=enabled)
            dg.start('team',self.plan,1,2)
            with patch('filters.sv_dialog',return_value=True):
                dg.recognition(self.frame,None,'RAW')
                dg.finish(True)
            self.assertEqual(bool(self.api('info')['image']),enabled)
            self.assertFalse(any(x.startswith('game-') for x in self.archive()))

    def test_retention_and_allowlist(self):
        with self.assertRaises(ValueError):
            self.api('set',enabled='yes')
        old = dg._dir()/'events-20000101.jsonl'
        user_data = dg._dir()/'login-account.json'
        old.write_text('old',encoding='utf8')
        user_data.write_text('hidden',encoding='utf8')
        dg.cleanup()
        self.assertFalse(old.exists())
        self.assertTrue(user_data.is_file())
        with self.assertRaises(ValueError):
            self.api('export')
        self.api('web',source='account.txt',kind='token-secret',line=7,column=9)
        archive = self.archive()
        self.assertNotIn(user_data.name,archive)
        data = next(d for k,d in archive.items() if k.endswith('.jsonl'))
        self.assertNotIn(b'token-secret',data)
        self.assertNotIn(b'account.txt',data)
        self.assertEqual(json.loads(data)['line'], 7)

    def test_io_error_does_not_interrupt_task(self):
        with patch('diagnostics._dir',side_effect=PermissionError()):
            dg.start('auto',self.plan,1,2)
            self.jobs.log('准备第 1 至 2 局。')
            dg.error('run', RuntimeError('测试'))
            dg.finish(True)
            self.assertIn('准备第',self.jobs.logs[-1])

    def test_raw_payloads_never_enter_log_or_archive(self):
        plan = dict(self.plan, _bindings={1:(2,'player-secret.json','private-digest')})
        dg.start('auto',plan,1,6)
        self.jobs.log('BBC 弹窗需处理，private-popup')
        self.jobs.log('BBC 未进入运行状态，请核对。private-top-label')
        self.jobs.log('用户名：private-user，账号: private-id，token=private-key，用户: private-account')
        self.jobs.log('打不开「player personal filename.json」')
        self.jobs.log('日志中包含 {"userSvt":"private-record"}')
        self.jobs.log('脚本中包含 {"servant_0_name":"private-record"}')
        dg.error('private-key',ValueError('{"token":"private-value"}'))
        dg.finish(True)
        for content in list(self.archive().values()) + [p.read_bytes() for p in dg._files(dg._LOG)]:
            for item in (b'private-',b'player',b'personal',b'servant_0_name',b'userSvt'):
                self.assertNotIn(item,content)
        self.assertEqual(json.loads(dg._files(dg._LOG)[0].read_text('utf-8').splitlines()[0])['formation'],2)

    def test_last_matching_frame_only(self):
        self.api('set',enabled=True)
        for _ in range(2):
            dg.start('auto',self.plan,1,5)
            dg.recognition(self.frame,'confirm','PNG')
            dg.finish(True)
        self.assertEqual(len(dg._files(dg._PHOTO)),1)

    def test_daily_rotation_is_bounded(self):
        with patch.object(dg,'_MAX',350):
            for i in range(10):
                dg._write('测试日志',info='x'*180)
            self.assertEqual(len(dg._files(dg._LOG)),2)
            self.assertTrue(all(p.stat().st_size <= 350 for p in dg._files(dg._LOG)))
            self.assertEqual(len([n for n in self.archive() if n.endswith('.jsonl')]),2)

    def test_disallow_toggle_while_busy(self):
        self.jobs.busy = True
        with self.assertRaises(RuntimeError):
            self.api('set',enabled=True)
        self.assertFalse(self.api('info')['enabled'])
