"""戴冠战弹窗、助战交接和 AI 定位。只使用合成图与模拟设备。"""
import base64
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

import admission
import bridge
import diagnostics
import engine
import ds_recovery as ds
import ds_steps
import navigation as nav
import run_entry
import runstate
import sortie
import stage_task
import watch


class GrandShortage(TestCase):
    def setUp(self):
        self.quest = dict(name='冠位钻研战〔Saber〕 Ⅶ', ap=40)
        self.dev = Mock(ds_quest=self.quest, bbc_active=False, expected={}, supply=None)
        self.dev.cancelled.return_value = False
        a = self.a = np.zeros((720,1280,3),np.uint8)
        a[546:580,524:752] = 238
        a[275:307:4,509:770] = 255
        a[315:347:4,665:735] = 255
        self.dev.snap.return_value = (None, self.a, None)
        self.read = self.enterContext(patch('lantern.read',return_value=[
            ['挑战该任务所需',.99], ['不足',.99], ['关闭',.99]]))
        self.record = self.enterContext(patch.object(diagnostics,'incident'))
        self.fallback = self.enterContext(patch.object(ds,'fallback',side_effect=AssertionError('不应交给 AI')))
        self.retry = self.enterContext(patch('run_recovery.prepare_retry',side_effect=AssertionError('不应重选')))
        self.start = self.enterContext(patch.object(bridge,'start_batch',side_effect=lambda n,c,send:send()))
        self.stop = self.enterContext(patch.object(bridge,'stop'))
        self.enterContext(patch('time.sleep'))
        self.enterContext(patch('relaunch.observe_missing',return_value=False))
        self.enterContext(patch.object(bridge,'select_device'))
        self.enterContext(patch.object(engine,'exclusive',nullcontext))
        self.enterContext(patch.object(engine,'STORE',Path(self.enterContext(TemporaryDirectory()))))
        self.enterContext(patch.object(engine.device,'SERIAL',None))
        self.enterContext(patch.object(engine.device,'Device',return_value=self.dev))
        self.enterContext(patch.object(engine,'_connect'))
        self.enterContext(patch.object(engine.task_wake,'scope',return_value=nullcontext()))
        self.enterContext(patch.object(engine.feed_task,'due_on_start',return_value=''))
        self.enterContext(patch.object(ds,'enabled',return_value=False))
        self.enterContext(patch.object(runstate.Run,'script',nullcontext))
        self.enterContext(patch.object(engine.runner,'targets'))
        self.bundle = dict(quest=self.quest, steps=[dict(start=1,end=3,slots=[])], feeds=[], runs=3)
        self.progress = Mock()

    def execute(self, first=1):
        return engine.run('auto',self.bundle,first,3,'127.0.0.1:16384',Mock(),lambda:False,self.progress)

    def interrupted_batch(self, left):
        def play(task):
            def commit(won, proof, rows=None):
                stage_task.commit_run(task,1,won,proof,rows)
            return sortie._observe(task,sortie.Batch({},3,[],commit),3)
        self.enterContext(patch.object(run_entry,'inspect_entry',return_value=self.a))
        self.enterContext(patch.object(run_entry,'to_team',return_value=runstate.NEXT))
        self.enterContext(patch.object(stage_task,'execute',side_effect=play))
        kinds = ['battle','loot','battle','loot','unknown','unknown']
        self.enterContext(patch.object(watch.rv,'detect_frame',side_effect=[
            dict(kind=k,proof=k=='loot',evidence=k) for k in kinds]))
        states = [dict(device_running=i<5,battle_settings=dict(battle_type_index=0,run_times=rem))
                  for i,rem in enumerate((3,2,2,1,1,left,left))]
        self.enterContext(patch.object(bridge,'state',side_effect=states))
        return self.execute()

    def test_exhausted_in_bbc_keeps_two_results_and_stops_before_third(self):
        with patch.object(watch.overflow,'detect') as capacity:
            message = self.interrupted_batch(1)
            capacity.assert_not_called()
        saved = engine.resume_info(self.bundle)
        self.assertIn('风暴罐不足',message)
        self.assertIn('第 3 局未出击',message)
        self.assertEqual((saved['state'],saved['next'],saved['pending']),('paused',3,False))
        self.assertEqual(self.progress.call_args_list,[call(2),call(3)])
        self.read.assert_called_once()
        self.start.assert_called_once()
        self.stop.assert_not_called()
        self.dev.run.assert_not_called()
        self.record.assert_called_once()

    def test_counter_disagreement_does_not_create_a_third_result(self):
        with self.assertRaisesRegex(RuntimeError,'风暴罐不足'):
            self.interrupted_batch(0)
        saved = engine.resume_info(self.bundle)
        self.assertEqual((saved['state'],saved['next'],saved['pending']),('uncertain',3,True))
        self.assertEqual(self.progress.call_count,2)
        self.fallback.assert_not_called()

    def test_existing_dialog_keeps_next_and_never_starts_bbc(self):
        engine.save(self.bundle,3,3,'paused')
        self.assertIn('风暴罐不足',self.execute(3))
        saved = engine.resume_info(self.bundle)
        self.assertEqual((saved['state'],saved['next'],saved['pending']),('paused',3,False))
        self.progress.assert_not_called()
        self.start.assert_not_called()
        self.dev.run.assert_not_called()

    def test_existing_notice_does_not_resolve_an_unrelated_pending_battle(self):
        engine.save(self.bundle,3,3,'uncertain','前次尚未结算',True)
        saved = engine.resume_info(self.bundle)
        with self.assertRaisesRegex(RuntimeError,'上次待核实'):
            engine.run('auto',self.bundle,3,3,'127.0.0.1:16384',Mock(),lambda:False,self.progress,ack=True)
        self.assertEqual(engine.resume_info(self.bundle),saved)
        self.start.assert_not_called()

    def test_direct_card_tap_refused_before_map_retry(self):
        with patch.object(nav,'targets'), self.assertRaises(admission.OutOfPasses):
            nav.back_to_team(self.dev,self.quest,{}, {},verified_list=True)
        self.assertEqual(self.dev.snap.call_count,2)
        self.dev.run.assert_not_called()
        self.fallback.assert_not_called()

    def test_only_specific_idle_single_button_alert(self):
        other = dict(name='每日任务',ap=40)
        self.assertFalse(admission.refused(self.dev,self.a,other))
        dual = self.a.copy()
        dual[545:581,280:980] = 238
        self.assertFalse(admission.refused(self.dev,dual,self.quest))
        self.dev.bbc_active = True
        self.assertFalse(admission.refused(self.dev,self.a,self.quest))
        self.dev.bbc_active = False
        self.read.assert_not_called()
        self.dev.snap.return_value = (None,dual,None)
        self.assertFalse(admission.refused(self.dev,self.a,self.quest))
        self.read.return_value[0][0] = '恢复行动力'
        self.dev.snap.return_value = (None,self.a,None)
        self.assertFalse(admission.refused(self.dev,self.a,self.quest))
        self.record.assert_not_called()
        self.dev.run.assert_not_called()


class GrandPrompt(TestCase):
    def setUp(self):
        self.quest = dict(name='冠位钻研战〔Saber〕 Ⅶ', ap=40)
        self.target = ('剑士','vii')
        self.a = np.zeros((720,1280,3),np.uint8)
        self.a[550:579,345:932] = 222
        for x in (790,806):
            cv2.line(self.a,(x,105),(798,130),(240,240,240),2)
        self.a[104:132,810:813] = self.a[104:132,815:817] = 240
        self.a[340:422,470:912] = 255
        self.dev = Mock(ds_quest=self.quest,bbc_active=False,supply=None,first_raid=False)
        self.dev.cancelled.return_value = False
        self.dev.snap.return_value = (None,self.a,None)
        self.labels = ['冠位钻研战〔剑士〕V','是否挑战该关卡？','取消','任务开始','撤退或败北之时，将只消耗AP。','40']
        self.weak = 3
        def read(a,boxes,**kw):
            self.assertEqual(boxes,nav._GRAND_TEXT)
            rows = [(s,[.99]*len(s)) for s in self.labels]
            if self.weak is not None:rows[self.weak][1][0]=.51
            return rows
        self.enterContext(patch('lantern.read',side_effect=read))
        self.enterContext(patch('time.sleep'))
        self.enterContext(patch.object(nav.apguard,'panel',return_value=None))
        self.options = dict(enabled=True,maskGame=True,screenNotice='game-v1')
        self.enterContext(patch.object(ds,'settings',return_value=self.options))
        self.enterContext(patch.object(ds,'secret',return_value='offline'))
        self.enterContext(patch.object(ds.ds_privacy,'sensitive',return_value=''))
        self.enterContext(patch.object(diagnostics,'ds_begin'))
        self.incident = self.enterContext(patch.object(ds,'incident'))
        self.trace = self.enterContext(patch.object(diagnostics,'recovery_step'))
        self.answer = dict(action=ds_steps.GRAND_ACTION,name='冠位钻研战〔剑士〕Ⅶ',x=840,y=565,reason='match')
        self.request = self.enterContext(patch.object(ds,'request',return_value=self.answer))

    def review(self):
        return nav.grand_prompt(self.dev,self.a,self.target,
                                review=lambda *args:ds.grand_entry(self.dev,*args))

    def test_verified_card_to_assist_only_once_with_actual_encoded_prompt(self):
        card,assist = np.zeros_like(self.a),np.full_like(self.a,199)
        point = nav.questguard.NamedPoint((930,190))
        self.dev.snap.side_effect = [(None,a,None) for a in (card,self.a,self.a,self.a,assist,assist)]
        self.enterContext(patch.object(nav,'targets'))
        self.enterContext(patch.object(nav,'_check_capacity'))
        self.enterContext(patch.object(nav,'assist_page',side_effect=lambda a:a is assist))
        self.enterContext(patch.object(nav,'_action',side_effect=lambda a,*args,**kw:
            ('上次执行的关卡',point) if a is card else None))
        self.enterContext(patch.object(nav,'checked_card',return_value=(card,point)))
        self.enterContext(patch.object(nav.rv,'detect_frame',return_value={'kind':'unknown'}))
        pick = self.enterContext(patch.object(nav,'select_support'))
        task = dict(labels=dict(run=8,module='回关与助战'),runEnd=9,
                    checkpoint=dict(kind='settled',credited=7,following=8))
        with patch.object(diagnostics._THREAD,'task',task,create=True):
            nav.back_to_team(self.dev,self.quest,{},{},verified_list=True)
        self.assertEqual(self.dev.run.call_args_list,[call('shell','input','tap',930,190),
                                                    call('shell','input','tap',840,565)])
        pick.assert_called_once()
        self.request.assert_called_once()
        text,image = self.request.call_args.args[1]
        for label in ('冠位钻研战〔剑士〕VII','第 7 局已结算','第 8 局','第 9 局',
                      '任务开始按钮置信度偏低','不用读取','助战选择',ds_steps.GRAND_ACTION):
            self.assertIn(label,text['text'])
        raw=base64.b64decode(image['image_url']['url'].split(',')[1])
        sent=cv2.imdecode(np.frombuffer(raw,np.uint8),1)
        self.assertEqual(sent.shape,self.a.shape)
        self.assertFalse(sent[350:414,490:890].any())
        self.assertGreater(sent[561,840].min(),180)
        self.trace.assert_called_once_with(ds_steps.GRAND_ACTION,840,565,'changed')
        self.assertEqual(self.incident.call_count,2)

    def test_local_before_network_and_no_right_to_submit_formation(self):
        for i,bad in ((0,'冠位钻研战〔骑兵〕Ⅶ'),(1,'是否恢复行动力？'),(2,'同意'),
                      (3,'开始任务'),(3,'购买'),(4,'道具不足'),(5,'50')):
            with self.subTest(text=bad):
                old=self.labels[i]
                self.labels[i]=bad
                self.assertFalse(self.review())
                self.labels[i]=old
        self.a[540:590,740:940]=96
        self.assertFalse(self.review())
        self.request.assert_not_called()
        self.dev.run.assert_not_called()
        self.assertFalse(ds_steps.allowed('结算回关',ds_steps.GRAND_ACTION))
        self.assertFalse(ds.fallback(self.dev,self.a,ds_steps.GRAND_ENTRY))

    def test_wrong_response_or_coordinate_never_taps(self):
        for error in (dict(x=417),dict(y=610),dict(x='840'),dict(x=True),dict(action='stop'),
                      dict(reason='unavailable'),dict(action='quest'),dict(name='冠位钻研战〔Saber〕Ⅵ'),
                      dict(name='冠位钻研战〔Archer〕Ⅶ'),dict(name=None)):
            with self.subTest(error=error):
                self.request.return_value=dict(self.answer,**error)
                self.assertFalse(self.review())
        self.dev.run.assert_not_called()
        self.assertFalse(self.dev._ds_in_step)

    def test_wait_may_recheck_once_but_never_click_twice(self):
        self.request.side_effect=[dict(action='wait'),dict(action='wait')]
        self.assertFalse(self.review())
        self.dev.run.assert_not_called()
        self.request.side_effect=[dict(action='wait'),self.answer]
        self.assertEqual(self.review(),'任务开始')
        self.dev.run.assert_called_once_with('shell','input','tap',840,565)
        self.request.side_effect=None
        self.assertFalse(self.review())
        self.assertEqual(self.dev.run.call_count,1)

    def test_page_change_or_ownership_change_discards_model_response(self):
        other=self.a.copy()
        other[549:578,754:900]=0
        self.dev.snap.side_effect=[(None,self.a,None),(None,other,None)]
        self.assertFalse(self.review())
        self.dev.snap.side_effect=None
        for field in ('bbc','pause','disable'):
            with self.subTest(field=field):
                def take_over(*args):
                    if field=='bbc':self.dev.bbc_active=True
                    if field=='pause':self.dev.cancelled.return_value=True
                    if field=='disable':self.options['enabled']=False
                    return self.answer
                self.request.side_effect=take_over
                self.assertFalse(self.review())
                self.dev.bbc_active=False
                self.dev.cancelled.return_value=False
                self.options['enabled']=True
        self.dev.run.assert_not_called()

    def test_only_the_matching_paused_record_or_a_clear_new_start(self):
        info=dict(state='paused',next=8,last=9,pending=False,reason='换段时未能确认结算、上次执行标记或队伍页。')
        run=SimpleNamespace(dev=self.dev,number=8,first=8,last=9,quest=self.quest,info=info,
                            in_battle=False,live_battle=False,sent=False,returned=False,
                            meter=None,cancelled=lambda:False)
        check=lambda:run_entry._grand_entry_start(run,self.a,None)
        self.assertTrue(check())
        self.assertFalse(run_entry._grand_entry_start(run,self.a,'待喂梦火'))
        for changes in (dict(pending=True),dict(next=9),dict(last=10),dict(state='uncertain'),
                        dict(battlePaused=True),dict(resumeLogin=True),dict(reason='已手动停止')):
            run.info=dict(info,**changes)
            self.assertFalse(check())
        run.info={}
        run.first=run.number=1
        run.last=3
        self.assertFalse(check())
        self.weak=None
        self.assertTrue(check())
        self.labels[3:5]=['回复AP','当前AP不足，无法开始该关卡。']
        self.assertFalse(check())
        self.request.assert_not_called()
        self.dev.run.assert_not_called()
