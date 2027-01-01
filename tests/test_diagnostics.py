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

    def test_recent_bbc_resend_keeps_image_and_omits_popup_body(self):
        dg.start('auto',self.plan,1,2)
        old=dg._save_frame(None,'game',self.frame)
        dg._write('报错',frames=[dict(file=old)])
        self.frame[100:165,118:236]=202
        dg.bbc_status('get_popups',dict(popups=[dict(type='showwarning',title='脚本停止',
                      message='测试私密文本 abc.123 战斗界面')]))
        latest=dg.incident('续战 · BBC 启动后提前停止',self.frame)
        dg.finish(False)
        self.assertTrue(old and latest)
        self.assertGreater(dg._priorities()[latest],dg._priorities()[old])
        with patch.object(dg,'_PICTURE_COUNT',1):
            dg._trim_images()
        self.assertTrue((dg._dir()/latest).is_file())
        self.assertFalse((dg._dir()/old).exists())
        lines=''.join(p.read_text('utf8') for p in dg._dir().glob('events-*.jsonl'))
        self.assertIn('脚本停止',lines)
        self.assertNotIn('测试私密文本',lines)
        self.assertNotIn('abc.123',lines)

    def test_automatic_crops_related_to_errors_and_opt_out(self):
        self.assertTrue(self.api('info')['details'])
        for i in range(7):
            dg.start('auto',self.plan,1,6)
            dg.recognition(self.frame,'ce','PNG')
            dg.error('run',RuntimeError('预览不符'))
            dg.finish(True)
        files=self.archive()
        names=[k for k in files if k.startswith('view-')]
        self.assertEqual(len(names),7)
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
        self.assertTrue(self.api('info')['enabled'])
        self.api('set',enabled=False)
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

    def test_current_module_and_transition_are_visible_in_export(self):
        dg.start('auto', self.plan, 1, 2)
        dg.phase('出击准备')
        dg.phase('茶壶开关')
        self.assertIn('手帐当前模块为茶壶开关',dg.recovery_progress())
        dg.phase('出击准备')
        dg.phase('战斗与结算')
        dg.phase('do-not-include-private-input')
        dg.error('run', RuntimeError('test'))
        dg.finish(True)
        archive = self.archive()
        page = archive['故障索引.html'].decode('utf8')
        self.assertIn('模块 战斗与结算', page)
        self.assertIn('进入模块 · 出击准备', page)
        self.assertIn('进入模块 · 茶壶开关', page)
        self.assertNotIn(b'do-not-include-private-input', b''.join(archive.values()))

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

    def test_all_matching_frames(self):
        self.api('set',enabled=True)
        for _ in range(2):
            dg.start('auto',self.plan,1,5)
            dg.recognition(self.frame,'confirm','PNG')
            dg.finish(True)
        self.assertEqual(len(dg._files(dg._PHOTO)),2)

    def test_ai_success_groups_click_and_both_images_even_without_failure(self):
        dg.start('auto',self.plan,1,6)
        dg.phase('梦火开放')
        dg.recognition(self.frame,'detail','PNG')
        dg.ds_begin('梦火目标恢复','卡面不匹配，85.96%，token=sk-SECRETTEST')
        dg.incident('恢复前',self.frame)
        dg.message('DeepSeek 建议定位开放按钮')
        dg.operation(('shell','input','tap',1140,670),True,.04)
        dg.recognition(self.frame+70,'prompt','PNG')
        dg.ds_begin('梦火确认框')
        dg.phase('编队脚本')
        dg.finish(False)
        state=self.api('info')
        archive=self.archive(attach=True,image=state['image'],revision=state['revision'])
        report=archive['DeepSeek恢复索引.html'].decode()
        cases=json.loads(archive['ds-recoveries.json'])
        self.assertEqual(len(cases),1)
        self.assertEqual(cases[0]['outcome'],'resolved')
        self.assertIn('85.96%',cases[0]['reason'])
        self.assertNotIn('SECRETTEST',report)
        self.assertIn('cx="1140" cy="670"',report)
        self.assertGreaterEqual(sum(k.startswith('recovery-') for k in archive),2)
        self.assertIn('DeepSeek恢复索引.html',archive['故障索引.html'].decode())
        self.assertNotIn('<img',self.archive()['DeepSeek恢复索引.html'].decode())

    def test_recovery_and_failure_zip(self):
        import cv2
        dg.start('auto',self.plan,1,6)
        dg.recognition(self.frame,'confirm','PNG')
        dg.message('准备第 4 至 6 局。')
        dg.incident('恢复预览',self.frame)
        first=self.api('info')
        dg.recognition(self.frame+42,'ce','PNG')
        dg.error('run',RuntimeError('预览失败<script>'))
        dg.finish(True)
        state=self.api('info')
        with self.assertRaises(ValueError):
            self.archive(attach=True,image=state['image'],revision=first['revision'])
        f=self.archive(attach=True,image=state['image'],revision=state['revision'])
        cases=json.loads(f['incidents.json'])
        self.assertEqual(len(cases),2)
        self.assertEqual(cases[1]['run'],4)
        self.assertEqual(len(cases[1]['frames']),2)
        self.assertNotIn(b'<script>',f['故障索引.html'])
        for case in cases:
            for pic in case['frames']:
                im=cv2.imdecode(np.frombuffer(f[pic['file']],np.uint8),1)
                self.assertEqual(im.shape,self.frame.shape)
                self.assertIn(pic['file'].encode(),f['故障索引.html'])
        self.api('set',enabled=False)
        self.assertFalse(dg._photos())

    def test_daily_rotation_is_bounded(self):
        with patch.object(dg,'_MAX',350):
            for i in range(10):
                dg._write('测试日志',info='x'*180)
            self.assertEqual(len(dg._files(dg._LOG)),2)
            self.assertTrue(all(p.stat().st_size <= 350 for p in dg._files(dg._LOG)))
            self.assertEqual(len([n for n in self.archive() if n.endswith('.jsonl')]),2)

    def test_disallow_toggle_while_busy(self):
        self.api('set',enabled=False)
        self.jobs.busy = True
        with self.assertRaises(RuntimeError):
            self.api('set',enabled=True)
        self.assertFalse(self.api('info')['enabled'])


    def test_commands_attached_to_precise_before_frame_and_snapshot(self):
        import device,bridge,cv2
        from unittest.mock import Mock
        dg.start('auto',self.plan,1,6)
        dev=device.Device(Mock(),lambda:False)
        status=dict(success=True,device_running=False,device_available=True,ready=True,popup_queue_size=2,
                    battle_settings=dict(battle_type_index=0,run_times='5',secret='never-export'),
                    arbitrary='never-export',popups=[dict(title='never-export')])
        with patch.object(bridge,'_exchange',return_value=status):
            bridge._request('get_status')
            bridge._request('get_status')
        with patch.object(device.subprocess,'check_output',return_value=b''):
            dg.recognition(self.frame,'ce','PNG')
            dev.run('shell','input','tap',618,292)
            dg.recognition(self.frame+11,'ce','PNG')
            dev.run('shell','input','swipe',616,285,610,680,540)
            dev.run('shell','dumpsys','never-export')
            for i in range(6):dg.recognition(self.frame+i+40,'edit' if i%2 else 'sv','PNG')
        dg.error('run',RuntimeError('测试报错'))
        dg.message('报错后步骤')
        dg.finish(True)
        info=self.api('info')
        z=self.archive(attach=True,image=info['image'])
        case=json.loads(z['incidents.json'])[0]
        self.assertEqual(case['bbcState']['run_times'],5)
        self.assertEqual(case['bbcState']['popup_queue_size'],2)
        self.assertIn('bbcAgeMs',case)
        self.assertEqual(sum(e['event']=='BBC状态' for e in case['before']),1)
        self.assertEqual(case['after'][0]['message'],'报错后步骤')
        marked={m['seq']:(m,cv2.imdecode(np.frombuffer(z[pic['file']],np.uint8),1)) for pic in case['frames'] for m in pic.get('marks',[])}
        self.assertEqual(marked[1][0]['xy'],[618,292])
        self.assertEqual(marked[2][0]['xy'],[616,285,610,680])
        self.assertTrue(np.array_equal(marked[1][1],self.frame))
        self.assertTrue(np.array_equal(marked[2][1],self.frame+11))
        html=z['故障索引.html'].decode()
        for key in ['操作时间线','BBC 快照','cx="618" cy="292"','x2="610" y2="680"']:self.assertIn(key,html)
        self.assertNotIn(b'never-export',b''.join(z.values()))
        plain=self.archive()
        self.assertNotIn('<svg',plain['故障索引.html'].decode())
        self.assertFalse(any(name.startswith('game-') for name in plain))

    def test_static_scene_with_no_model_and_recovery(self):
        import ds_recovery
        from unittest.mock import Mock
        dev=Mock(ds_quest=dict(name='test'),bbc_active=True)
        dev.cancelled.return_value=False
        w=dg.BBCStallWatch()
        dg.start('auto',self.plan,1,6)
        with patch.object(ds_recovery,'enabled',return_value=False),patch.object(ds_recovery,'decide') as ai:
            for second in [0,1,12,13,14]:
                dg.recognition(self.frame,'confirm','PNG',dev)
                w.observe(self.frame,'disconnect',second,'BBC 网络提示',12)
            ai.assert_not_called()
        dev.run.assert_not_called()
        dg.message('连接已经恢复')
        dg.finish(False)
        z=self.archive(attach=True,image=self.api('info')['image'])
        rows=json.loads(z['incidents.json'])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['event'],'卡顿')
        self.assertEqual(rows[0]['seconds'],12)
        self.assertEqual(rows[0]['after'][0]['message'],'连接已经恢复')
        self.assertTrue(rows[0]['included'])

    def test_manual_screen_stall_without_capture_and_failed_input(self):
        import device
        self.api('set',enabled=False)
        dg.start('team',self.plan,1,6)
        dev=device.Device(lambda _:None,lambda:False)
        with patch('time.monotonic') as clock:
            for second in range(40):
                clock.return_value=second
                dg.recognition(self.frame,'sv','PNG',dev)
        with patch.object(device.subprocess,'check_output',side_effect=OSError('never-export')):
            with self.assertRaises(RuntimeError):dev.run('shell','input','tap',380,320)
        dg.finish(True)
        z=self.archive()
        cases=json.loads(z['incidents.json'])
        self.assertEqual([c['event'] for c in cases],['卡顿','任务暂停'])
        self.assertFalse(cases[0]['included'])
        self.assertFalse(cases[0]['after'][0]['sent'])
        self.assertNotIn(b'never-export',b''.join(z.values()))
