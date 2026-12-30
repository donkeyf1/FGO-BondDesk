"""Offline coverage for the pre-spend OCR guard, unattended pauses and resuming."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np
import engine
import ds_recovery as ds
import lantern
import rotation_host as host


class PortraitGuard(TestCase):
    def setUp(self):
        self.f=dict(name='诸葛孔明〔埃尔梅罗Ⅱ世〕',id='501900',level=14,afterRun=33)
        self.rest=[('13/13',.999),('13/14',.999)]
        self.rng=np.random.default_rng(2026)
        self.chip=self.rng.integers(0,255,(67,81,3),dtype=np.uint8)
        self.a=screen('title','open','select','cost')
        self.a[250:317,140:221]=self.chip

    def test_only_two_level_boxes(self):
        with patch.object(lantern,'portrait_match',return_value=.98) as match,patch.object(lantern,'read',return_value=self.rest) as read:
            lantern.inspect(self.a,self.f)
            match.assert_called_once_with(self.a,'501900')
            read.assert_called_once_with(self.a,[[437,234,565,296],[892,234,1018,296]])
            self.rest[1]=('13/15',.99)
            with self.assertRaisesRegex(RuntimeError,'等级'):lantern.inspect(self.a,self.f)

    def test_stage_name_and_inventory_irrelevant(self):
        import cv2
        # 另一灵基阶段，名字和库存区域完全不同。
        self.a[620:650,:375]=255
        self.a[542:589,389:555]=168
        self.a[237:340,120:244]=cv2.resize(self.chip,(124,103))
        with patch.object(lantern,'face_templates',return_value=[np.zeros_like(self.chip),self.chip]),patch.object(lantern,'read',return_value=self.rest):
            lantern.inspect(self.a,self.f)
            lantern.capped_level(self.a,self.f,13)

    def test_wrong_card_even_if_text_matches(self):
        other=self.rng.integers(0,255,self.chip.shape,dtype=np.uint8)
        with patch.object(lantern,'face_templates',return_value=[other]),patch.object(lantern,'read') as read:
            with self.assertRaisesRegex(RuntimeError,'卡面'):lantern.inspect(self.a,self.f)
            read.assert_not_called()

    def test_in_between_scales_and_feature_relocation(self):
        import cv2
        chip=cv2.GaussianBlur(self.chip,(5,5),1.1)
        with patch.object(lantern,'face_templates',return_value=[chip]):
            for w in (82,104,118,147):
                frame=self.a.copy()
                frame[135:598,26:367]=0
                h=round(w*67/81)
                frame[237:237+h,116:116+w]=cv2.resize(chip,(w,h))
                area=frame[135:598,26:367]
                self.assertGreaterEqual(lantern.portrait_match(frame,501900),.89)
                self.assertGreaterEqual(lantern._feature_portrait(area,[chip]),.89)
                self.assertLess(lantern._feature_portrait(area,[self.rng.integers(0,255,chip.shape,dtype=np.uint8)]),.89)
        self.assertLess(lantern._refine_portrait(area,chip,108,169,225),.89)

    def test_missing_assets(self):
        with patch.object(lantern,'face_templates',return_value=[]),self.assertRaisesRegex(RuntimeError,'缺少'):
            lantern.inspect(self.a,self.f)

    def test_ignore_cards_outside_left_panel(self):
        self.a[250:317,600:681]=self.chip
        self.a[250:317,140:221]=0
        with patch.object(lantern,'face_templates',return_value=[self.chip]),self.assertRaisesRegex(RuntimeError,'卡面'):
            lantern.inspect(self.a,self.f)

    def test_alias_bound_to_id(self):
        alias=[('雾都弃子',.99)]*2
        f=dict(name='开膛手杰克',id='600500')
        self.assertTrue(lantern.verified_name(f,alias))
        self.assertFalse(lantern.verified_name(dict(f,id='600501'),alias))
        self.assertFalse(lantern.verified_name(f,alias[:1]))

    def test_stage_names_are_exact_and_bound_to_servant_id(self):
        for sid,names in lantern.CN_DISPLAY_NAMES.items():
            for name in names:
                self.assertTrue(lantern.verified_name(dict(id=int(sid),name=names[0]),[(name,.98)]*2))
        self.assertFalse(lantern.verified_name(dict(id=600500,name='开膛手杰克'),[('奥尔加玛丽·阿尼姆斯菲亚',.99)]*2))

    def test_already_submitted_never_resends(self):
        dev=Mock()
        with patch.object(lantern.pd,'feed_record',return_value={'state':'sending'}), self.assertRaises(RuntimeError):
            lantern.spend(dev,self.f,'test','plan')
        dev.run.assert_not_called()


def screen(*parts):
    image=np.zeros((720,1280,3),np.uint8)
    for part in parts:
        x,y,tile=lantern.CONTROLS[part]
        image[y:y+tile.shape[0],x:x+tile.shape[1]]=tile
    return image


def result_panel():
    import cv2
    a=screen('arrows')
    # 两行只模拟标签和数字的布局，不附带任何真实游戏截图。
    for y,cap in [(381,'13'),(556,'14')]:
        a[y-40:y+40,602:1050]=(222,188,145)
        cv2.putText(a,'BOND',(624,y+6),cv2.FONT_HERSHEY_SIMPLEX,.50,(0,191,255),2)
        cv2.putText(a,'13/',(680,y+10),cv2.FONT_HERSHEY_SIMPLEX,1.1,(20,25,25),4)
        cv2.putText(a,cap,(760,y+10),cv2.FONT_HERSHEY_SIMPLEX,.7,(0,190,255),2)
    return a


class SuccessReceipt(TestCase):
    def setUp(self):
        self.profile='b'*24
        self.feed=dict(id=1,name='测试',level=12,afterRun=20)
        temp=self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(lantern.pd,'DATA',Path(temp)))
        self.enterContext(patch('time.sleep'))
        self.enabled=self.enterContext(patch.object(ds,'enabled',return_value=False))
        self.dev=Mock(bbc_active=False,ds_quest=dict(name='原关卡'))
        self.dev.cancelled.return_value=False
        self.detail=screen('title','select','open','cost')
        self.detail[654:683,1052:1082]=218
        self.detail[654:683,1198:1220]=218
        self.popup=screen('popup','question','decide','cancel')
        self.success=result_panel()
        self.menu=screen('title','empty','back')
        self.anim=screen()
        self.anim[80:156,:]=(242,215,100)
        self.frames=[self.detail,self.detail,self.popup,self.popup]
        self.enterContext(patch.object(lantern,'portrait_match',return_value=.97))
        self.read=self.enterContext(patch.object(lantern,'read',return_value=[('11/11',1.),('11/12',1.)]))

    def run_frames(self,*frames):
        self.dev.snap.side_effect=[(None,a,None) if not isinstance(a,Exception) else a for a in frames]
        lantern.spend_selected(self.dev,self.feed,self.profile,'plan',self.detail)

    def taps(self):
        return [c.args[-2:] for c in self.dev.run.call_args_list]

    def state(self):
        return lantern.pd.feed_record(self.profile,1,12).get('state')

    def test_skip_once_record_immediately_without_balance_or_result_ocr(self):
        self.run_frames(*self.frames,self.popup,screen(),self.anim,self.anim,self.success,self.menu)
        self.assertEqual(self.state(),'done')
        self.read.assert_called_once()
        self.assertEqual(self.taps(),[(1140,667),(841,590),(640,360),(639,661)])
        with self.assertRaises(RuntimeError):lantern.spend(self.dev,self.feed,self.profile,'plan')
        self.assertEqual(self.taps().count((841,590)),1)

    def test_fast_success_needs_no_animation_tap(self):
        self.run_frames(*self.frames,self.success,self.menu)
        self.assertEqual(self.state(),'done')
        self.assertEqual(self.taps(),[(1140,667),(841,590),(639,661)])
        self.read.assert_called_once()

    def test_panel_only_recognized_even_when_ai_enabled(self):
        self.enabled.return_value=True
        with patch.object(ds,'decide',side_effect=AssertionError('不应上传结果页')) as decide:
            self.run_frames(*self.frames,self.anim,self.success,self.menu)
            self.assertEqual(self.state(),'done')
            self.assertEqual(self.taps(),[(1140,667),(841,590),(640,360),(639,661)])
            self.read.assert_called_once()
            decide.assert_not_called()

    def test_panel_rejects_unrelated_arrows_and_incomplete_rows(self):
        self.assertFalse(lantern.success_page(screen('arrows','limitHeading','success')))
        for y1,y2 in [(332,420),(434,493),(512,600)]:
            a=self.success.copy()
            a[y1:y2]=0
            self.assertFalse(lantern.success_page(a))
        self.assertFalse(lantern.success_page(self.popup))
        self.assertFalse(lantern.success_page(self.detail))
        self.assertFalse(lantern.success_page(self.anim))

    def test_failed_ai_wait_does_not_repeat_request_or_confirmation(self):
        self.enabled.return_value=True
        self.dev.snap.return_value=(None,screen(),None)
        with patch.object(ds,'fallback',side_effect=RuntimeError('HTTP 400')) as call, \
             patch.object(lantern.time,'monotonic',side_effect=[0,46]):
            with self.assertRaises(lantern.WaitStopped) as caught:
                lantern.wait(self.dev,lantern.success_page,stage='梦火已提交')
            self.assertFalse(lantern.assist(self.dev,caught.exception,'梦火已提交'))
            call.assert_called_once()
            self.dev.run.assert_not_called()

    def test_skip_may_also_dismiss_success(self):
        self.run_frames(*self.frames,self.anim,self.menu)
        self.assertEqual(self.state(),'done')
        self.assertEqual(self.taps(),[(1140,667),(841,590),(640,360)])

    def test_no_action_on_disabled_button(self):
        self.detail[654:683,1052:1082]=110
        with self.assertRaisesRegex(RuntimeError,'不可用'):self.run_frames(self.detail)
        self.dev.run.assert_not_called()
        self.assertIsNone(self.state())

    def test_portrait_mismatch_no_confirmation(self):
        self.popup[154:515,50:156]=190
        with self.assertRaisesRegex(RuntimeError,'立绘'):self.run_frames(*self.frames)
        self.assertEqual(self.taps(),[(1140,667)])
        self.assertIsNone(self.state())

    def test_lost_frame_after_commit_keeps_pending_and_never_repeats(self):
        with self.assertRaisesRegex(RuntimeError,'中断'):
            self.run_frames(*self.frames,screen(),RuntimeError('中断'))
        self.assertEqual(self.state(),'sending')
        with self.assertRaises(RuntimeError):lantern.spend(self.dev,self.feed,self.profile,'plan')
        self.assertEqual(self.taps(),[(1140,667),(841,590)])

    def test_menu_failure_after_success_cannot_lose_receipt(self):
        with self.assertRaisesRegex(RuntimeError,'中断'):
            self.run_frames(*self.frames,self.success,RuntimeError('中断'))
        self.assertEqual(self.state(),'done')

    def test_pending_receipt_from_another_plan_must_not_finish(self):
        with patch.object(lantern.pd,'feed_record',return_value=dict(state='sending',plan='other',afterRun=20)):
            with self.assertRaises(RuntimeError):lantern.finish_spend(self.dev,self.feed,self.profile,'plan')
        self.dev.run.assert_not_called()
        self.dev.snap.assert_not_called()

    def test_portrait_retry_same_person_no_duplicate_confirmation(self):
        self.dev.snap.side_effect=[(None,a,None) for a in
            [self.detail,self.detail,*self.frames,self.success,self.menu]]
        with patch.object(lantern,'choose',return_value=self.detail) as choose, \
                patch.object(lantern,'portrait_match',side_effect=[.85,.85,.94]), \
                patch.object(lantern,'return_to_picker',return_value=True) as back, \
                patch.object(ds,'fallback') as ai:
            lantern.spend(self.dev,self.feed,self.profile,'plan')
        self.assertEqual(choose.call_count,2)
        back.assert_called_once()
        ai.assert_not_called()
        self.assertEqual(self.state(),'done')
        self.assertEqual(self.taps().count((841,590)),1)

    def test_bad_match_ai_cannot_commit_and_received_target_context(self):
        self.dev.snap.return_value=(None,self.detail,None)
        self.enabled.return_value=True
        with patch.object(lantern,'choose',return_value=self.detail), \
                patch.object(lantern,'portrait_match',return_value=.85), \
                patch.object(lantern,'return_to_picker',return_value=True) as back, \
                patch.object(ds,'incident'),patch.object(ds,'secret',return_value='test'), \
                patch.object(ds,'settings',return_value={}), \
                patch.object(ds,'request',return_value=dict(action='recheck',reason='ready',
                             before='11/11',after='11/12',x=841,y=590)) as api:
            with self.assertRaises(lantern.PortraitMismatch):
                lantern.spend(self.dev,self.feed,self.profile,'plan')
        back.assert_called_once()
        api.assert_called_once()
        text=api.call_args.args[1][0]['text']
        for field in ('测试','11/11','11/12','85.00%','89%'):self.assertIn(field,text)
        self.assertNotIn(self.profile,text)
        self.assertTrue(any('目标详情可重读' in str(m) for m in self.dev.log.call_args_list))
        self.assertFalse(self.state())
        self.dev.run.assert_not_called()

    def test_translucent_question_uses_glyphs_but_still_requires_two_buttons(self):
        a=self.popup.copy()
        x,y,t=lantern.CONTROLS['question']
        h,w=t.shape[:2]
        roi=a[y:y+h,x:x+w]
        roi[t.max(axis=2)<100]=[78,55,36]
        with patch.object(lantern,'grade',side_effect=lambda im,k:.83 if k=='question' else 1.):
            self.assertTrue(lantern.ispage(a,'question'))
            roi[:]=33
            self.assertFalse(lantern.ispage(a,'question'))
        for key in ('cancel','decide'):
            b=self.popup.copy()
            x,y,t=lantern.CONTROLS[key]
            b[y:y+t.shape[0],x:x+t.shape[1]]=0
            with self.assertRaises(RuntimeError):lantern.popup(self.detail,b)

    def test_guided_resume_uses_fresh_screens_and_records_once(self):
        self.enabled.return_value=True
        self.dev.snap.side_effect=[(None,a,None) for a in [*self.frames,self.success,self.menu]]
        points=[dict(action='open_limit',x=1140,y=670),dict(action='confirm_limit',x=832,y=584)]
        with patch.object(lantern,'choose',return_value=self.detail),patch.object(ds,'advise',side_effect=points) as ask:
            lantern.spend(self.dev,self.feed,self.profile,'plan',recover_portrait=True)
        self.assertIs(ask.call_args_list[0].args[1],self.detail)
        self.assertIs(ask.call_args_list[1].args[1],self.popup)
        self.assertEqual(self.state(),'done')
        self.assertEqual(self.taps(),[(1140,670),(832,584),(639,661)])

    def test_guided_wrong_step_or_off_button_does_not_commit(self):
        self.enabled.return_value=True
        self.dev.snap.side_effect=[(None,a,None) for a in self.frames]
        for bad in [dict(action='confirm_limit',x=840,y=590),dict(action='open_limit',x=11,y=20)]:
            with patch.object(ds,'advise',return_value=bad),self.assertRaises(RuntimeError):
                lantern.spend_selected(self.dev,self.feed,self.profile,'plan',self.detail,guided=True)
        self.assertFalse(self.taps())
        with patch.object(ds,'advise',side_effect=[dict(action='open_limit',x=1141,y=670),
                dict(action='confirm_limit',x=440,y=590)]),self.assertRaises(RuntimeError):
            lantern.spend_selected(self.dev,self.feed,self.profile,'plan',self.detail,guided=True)
        self.assertEqual(self.taps(),[(1141,670)])
        self.assertFalse(self.state())

    def test_ds_recheck_resumes_verified_target(self):
        self.enabled.return_value=True
        self.dev.snap.side_effect=[(None,a,None) for a in
            [self.detail,self.detail,self.detail,*self.frames,self.success,self.menu]]
        with patch.object(lantern,'choose',return_value=self.detail), \
                patch.object(lantern,'inspect',side_effect=[RuntimeError('识别失败'),None]) as inspect, \
                patch.object(ds,'advise',return_value=dict(action='recheck')) as advise:
            lantern.spend(self.dev,self.feed,self.profile,'plan')
        self.assertEqual(self.state(),'done')
        self.assertEqual(inspect.call_count,2)
        self.assertEqual(advise.call_args.args[2],'梦火目标恢复')
        self.assertEqual(self.taps().count((841,590)),1)

    def test_ds_reselect_only_taps_local_picker(self):
        self.enabled.return_value=True
        self.dev.snap.return_value=(None,self.detail,None)
        with patch.object(lantern,'people_page',return_value=True):
            self.assertTrue(ds.apply_hint(self.dev,self.detail,'梦火目标恢复',dict(action='pick_again',x=841,y=590)))
        self.assertEqual(self.taps(),[(245,41)])
        for stage in ('梦火已提交','其他流程'):
            self.assertFalse(ds.apply_hint(self.dev,self.detail,stage,dict(action='pick_again')))
        self.assertEqual(len(self.taps()),1)

    def test_ds_can_wait_after_lost_reply_but_cannot_repeat(self):
        self.enabled.return_value=True
        self.dev.snap.side_effect=[(None,a,None) for a in self.frames]+[RuntimeError('中断')]+[
            (None,a,None) for a in [self.success,self.success,self.success,self.menu]]
        with patch.object(lantern,'choose',return_value=self.detail), \
                patch.object(ds,'advise',return_value=dict(action='wait')) as advise:
            lantern.spend(self.dev,self.feed,self.profile,'plan')
        self.assertEqual(advise.call_args.args[2],'梦火已提交')
        self.assertEqual(self.state(),'done')
        self.assertEqual(self.taps(),[(1140,667),(841,590),(639,661)])

    def test_no_ds_when_paused_or_bbc_owns_device(self):
        self.enabled.return_value=True
        self.dev.cancelled.return_value=True
        self.assertFalse(lantern.assist(self.dev,RuntimeError()))
        self.dev.cancelled.return_value=False
        self.dev.bbc_active=True
        self.assertFalse(lantern.assist(self.dev,RuntimeError()))
        self.dev.snap.assert_not_called()


class AnimatedOpen(TestCase):
    def test_pulsing_label_must_still_match_its_own_button(self):
        import numpy as np
        import cv2
        x,y,t=lantern.CONTROLS['open']
        h,w=t.shape[:2]
        for scale in (.94,1.,1.04,1.08):
            a=np.zeros((720,1280,3),np.uint8)
            b=cv2.resize(t,None,fx=scale,fy=scale)
            u,v=b.shape[:2]
            i,j=x+(w-v)//2,y+(h-u)//2
            a[j:j+u,i-250:i-250+v]=b
            self.assertFalse(lantern.ispage(a,'open'))
            a[j:j+u,i:i+v]=b
            self.assertTrue(lantern.ispage(a,'open'))
            self.assertFalse(lantern.ispage(a,'title','select','open','cost'))

    def test_animation_retries_reading_but_only_taps_once(self):
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.side_effect=[(None,x,None) for x in [True,False,True,True]]
        with patch('time.sleep'):
            lantern.press(dev,bool,(1140,667))
        dev.run.assert_called_once_with('shell','input','tap',1140,667)

    def test_changed_target_never_tapped(self):
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.side_effect=[(None,True,None),(None,False,None)]
        with self.assertRaises(RuntimeError):
            lantern.press(dev,bool,(1140,667),0)
        dev.run.assert_not_called()


class Overnight(TestCase):
    def test_resolved_feed_reenters_from_quest_list_without_resubmission(self):
        import run_entry, feed_task
        image = np.zeros((720,1280,3), np.uint8)
        feed = dict(id=500800, level=14, name='测试', afterRun=3)
        dev = Mock()
        dev.snap.return_value = (None, image, None)
        run = SimpleNamespace(dev=dev, first=4, number=4, ack=True, initial_assist=False,
                              info=dict(next=4, state='feeds', pending=True),
                              quest=dict(name='测试'), log=Mock(), cfg={}, step={}, services=Mock(),
                              bundle=dict(feeds=[feed], _profile='b'*24), lanterns=None, in_battle=False,
                              refresh=Mock())
        with patch.object(ds,'enabled',return_value=False), \
             patch.object(host.pd,'feed_record',return_value={'state':'done'}), \
             patch.object(run_entry.navigation.apguard,'panel',return_value=''), \
             patch.object(run_entry.navigation,'assist_page',return_value=False), \
             patch.object(run_entry.navigation,'last_quest',return_value=(881,211)) as find, \
             patch.object(run_entry.run_recovery,'if_full',return_value=run_entry.SKIP), \
             patch.object(run_entry.navigation,'back_to_team') as back:
            due=feed_task.due_on_start(run)
            self.assertFalse(due)
            entry=run_entry.inspect_entry(run,False,due)
            self.assertTrue(run.returned)
            run_entry.to_team(run,entry,due)
            back.assert_called_once_with(dev,run.quest,run.step,run.cfg,verified_list=True)
            self.assertFalse(run.returned)
            for state,ack,outstanding,next_run in [('uncertain',True,'',4),('feeds',False,'',4),
                                                   ('feeds',True,'待开放',4),('feeds',True,'',5)]:
                run.info.update(state=state,next=next_run)
                run.ack=ack
                run_entry.inspect_entry(run,False,outstanding)
                self.assertFalse(run.returned)
            find.assert_called_once()
            dev.run.assert_not_called()

    def test_unattended_dialog_survives_idle_and_resets_deadline(self):
        jobs=host.Jobs()
        jobs.last=0
        with patch.object(host.time,'monotonic',return_value=14400) as clock:
            self.assertFalse(jobs.in_use())
            jobs.pause_dialogs=1
            self.assertTrue(jobs.in_use())
            box=Mock()
            with patch('ctypes.windll',SimpleNamespace(user32=SimpleNamespace(MessageBoxW=box)),create=True):
                jobs.notify_pause('测试')
            box.assert_called_once()
            self.assertTrue(jobs.in_use())
            clock.return_value+=181
            self.assertFalse(jobs.in_use())
            jobs.busy=True
            self.assertTrue(jobs.in_use())

    def test_saved_feeds_must_resume_at_next_unsettled_run(self):
        key='a'*24
        jobs=host.Jobs()
        feed=dict(name='测试',id='123400',level=11,afterRun=33)
        jobs.plans[key]=(dict(runs=250,quest={'name':'测试'},steps=[],feeds=[feed],_manual=True),'b'*24)
        with TemporaryDirectory() as tmp, patch.object(engine,'STORE',Path(tmp)), \
             patch.object(host.pd,'DATA',Path(tmp)/'sync'), patch.object(host.dc,'configure'), \
             patch.object(host.dc,'status',return_value=dict(ocr=True)):
            host.pd.write(Path(tmp)/(key+'.json'),dict(state='feeds',pending=True,next=34,last=250))
            host.save_run(key,1,33)
            req=dict(key=key,mode='auto',serial='127.0.0.1:12345',last=250,autoFeed=True)
            for n in (7,33,35):
                with self.assertRaises(RuntimeError):jobs.preflight(dict(req,first=n))
            # 老界面带来的 limit 字段不再限制方案执行。
            self.assertTrue(jobs.preflight(dict(req,first=34,limit=0))['auto'])
            answer=jobs.preflight(dict(req,first=34))
            self.assertTrue(answer['ack'])
            self.assertEqual(answer['events'],[feed])
            self.assertNotIn('remain',jobs.ticket[-2])
            host.pd.record('b'*24,123400,11,'done','another',33)
            self.assertEqual(jobs.preflight(dict(req,first=34))['events'],[])
            self.assertFalse(jobs.busy)
            self.assertEqual(host.history(key)['intervals'],[[1,33]])
