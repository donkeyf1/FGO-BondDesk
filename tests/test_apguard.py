from unittest import TestCase
from unittest.mock import Mock, patch, call
import numpy as np
import cv2
import apguard as ap
import bridge
import navigation as nav
import watch


def icon(a,y,kind):
    t=cv2.resize(nav.REF['fruit_'+kind],None,fx=3,fy=3)
    a[y-25:y-25+len(t),318:318+len(t[0])]=t

def screen(kind):
    a=np.zeros((720,1280,3),np.uint8)
    def paste(key,x,y):
        t=nav.REF[key]
        a[y:y+t.shape[0],x:x+t.shape[1]]=t
    paste('recoverHeader',535,37)
    if kind=='list':
        paste('apClose',572,591)
        for y in (147,294,441):paste('apRow',455,y+48)
        for y,k in [(147,'stone'),(294,'gold'),(441,'silver')]:icon(a,y,k)
        paste('apGold',452,276)
        paste('apSilver',452,423)
    if kind=='confirm':
        paste('apCancel',380,537)
        paste('apDecide',780,537)
    return a


class Refill(TestCase):
    def setUp(self):
        self.a=screen('list')
        self.b=screen('confirm')
        self.dev=Mock(refill_apple='gold')
        self.dev.cancelled.return_value=False
        self.dev.snap.return_value=(None,self.a,None)
        self.enterContext(patch('time.sleep'))
        self.settings=self.enterContext(patch.object(bridge,'settings',return_value={'apple_type':'gold'}))
        self.read=self.enterContext(patch('lantern.read',side_effect=AssertionError('不应读取确认框文字')))

    def frames(self,*frames):
        self.dev.snap.side_effect=[(None,x,None) for x in frames]

    def test_recognize_and_never_credit_ap(self):
        for a in (self.a,self.b):
            d=nav.rv.detect_frame(a)
            self.assertEqual(d['kind'],'ap')
            self.assertFalse(d['proof'])
        self.assertEqual(ap._find(self.a,'gold'),294)
        self.assertEqual(ap._find(self.a,'silver'),441)
        self.assertNotEqual(ap.panel(screen('header')),'list')
        self.assertFalse(ap.panel(None))

    def test_approved_route(self):
        q=np.zeros_like(self.a)
        support=q.copy()
        self.frames(q,self.a,self.a,self.b,self.b,self.b,self.a,support)
        with patch.object(nav,'targets'),patch.object(nav,'select_support') as assist, \
             patch.object(nav,'_action',return_value=('上次执行的关卡',(810,211))), \
             patch.object(nav,'assist_page',side_effect=lambda a:a is support), \
             patch.object(nav,'checked_card',return_value=(q,(810,211))) as checked:
            nav.back_to_team(self.dev,{'ap':40},{},{},verified_list=True)
            checked.assert_called_once()
            assist.assert_called_once()
        self.assertEqual(self.dev.run.call_args_list,[
            call('shell','input','tap',810,211),call('shell','input','tap',610,322),
            call('shell','input','tap',840,564)])

    def test_list_provenance_required_even_if_map_is_known(self):
        with patch.object(nav,'targets'),self.assertRaisesRegex(RuntimeError,'并非来自'):
            nav.back_to_team(self.dev,{'ap':40},{},{},verified_list=True)
        self.dev.run.assert_not_called()

    def test_do_not_adopt_existing_confirmation_or_quartz(self):
        with self.assertRaises(RuntimeError):ap.replenish(self.dev,self.b)
        self.dev.refill_apple='colorful'
        with self.assertRaises(RuntimeError):ap.replenish(self.dev,self.a)
        self.dev.run.assert_not_called()

    def test_confirm_ignores_unreadable_body_and_changing_ap(self):
        for kind,row in [('gold',294),('silver',441)]:
            self.dev.refill_apple=kind
            self.settings.return_value={'apple_type':kind}
            changed=self.b.copy()
            changed[190:435,425:870]=255
            self.frames(self.a,self.b,changed)
            self.dev.run.reset_mock()
            result=ap.replenish(self.dev,self.a)
            self.assertEqual((result.apple,result.count),(kind,1))
            self.assertEqual(self.dev.run.call_args_list,[
                call('shell','input','tap',610,row+28),
                call('shell','input','tap',840,564)])
            self.read.assert_not_called()

    def test_disabled_or_missing_button_does_not_confirm(self):
        for x in (380,780):
            changed=self.b.copy()
            changed[536:587,x:x+125]=0
            self.frames(self.a,self.b,changed)
            self.dev.run.reset_mock()
            with self.assertRaisesRegex(RuntimeError,'窗口已变化'):
                ap.replenish(self.dev,self.a)
            self.dev.run.assert_called_once_with('shell','input','tap',610,322)

    def test_no_retry_if_missing_confirm(self):
        with self.assertRaisesRegex(RuntimeError,'未出现所选苹果'):ap.replenish(self.dev,self.a)
        self.dev.run.assert_called_once_with('shell','input','tap',610,322)

    def test_default_quantity_with_multiple_copper_and_no_text_or_ap(self):
        self.dev.refill_apple='copper'
        self.settings.return_value={'apple_type':'copper'}
        a=self.a.copy()
        a[103:562]=0
        for y,k in [(172,'silver'),(319,'blue'),(467,'copper')]:icon(a,y,k)
        a[103:392]//=3
        self.assertEqual(ap._rows(a),[])
        self.assertEqual(list(ap.choices(a)),['copper'])
        self.frames(a,self.b,self.b)
        result=ap.replenish(self.dev,a)
        self.assertEqual(result.apple,'copper')
        self.assertLess(abs(self.dev.run.call_args_list[0].args[-1]-495),18)
        self.assertEqual(self.dev.run.call_count,2)
        self.read.assert_not_called()

    def test_missing_preferred_respects_bbc_and_never_uses_stone(self):
        a=self.a.copy()
        a[237:368]//=3
        self.assertEqual(ap.choices(a),{'silver':441})
        for flag in (0,1,'0','1',None):
            self.dev.guard.return_value={'allowOtherApple':flag}
            self.dev.run.reset_mock()
            self.frames(a,a,a,self.b,self.b)
            if flag in (1,'1'):
                self.assertEqual(ap.replenish(self.dev,a).apple,'silver')
                self.assertIn(call('shell','input','tap',610,469),self.dev.run.call_args_list)
            else:
                with self.assertRaisesRegex(RuntimeError,'未允许其他苹果'):ap.replenish(self.dev,a)
                self.dev.run.assert_not_called()
        a[380:546]//=3
        self.dev.guard.return_value={'allowOtherApple':1}
        self.frames(a,a,a,a)
        self.dev.run.reset_mock()
        with self.assertRaisesRegex(RuntimeError,'未找到可用苹果'):ap.replenish(self.dev,a)
        self.assertFalse(any('tap' in c.args for c in self.dev.run.call_args_list))

    def test_preferred_below_fold_beats_visible_fallback(self):
        self.dev.guard.return_value={'allowOtherApple':1}
        self.settings.return_value={'apple_type':'copper'}
        self.dev.refill_apple='copper'
        a=self.a.copy()
        icon(a,441,'copper')
        self.frames(self.a,a,a,self.b,self.b)
        self.assertEqual(ap.replenish(self.dev,self.a).apple,'copper')

    def test_unavailable_primary_does_not_override_disabled_fallback_during_confirm(self):
        a=self.a.copy()
        a[237:368]//=3
        self.frames(a,a,a,self.b,self.b)
        self.dev.guard.side_effect=[{'allowOtherApple':1}]*6+[{'allowOtherApple':0}]
        with self.assertRaisesRegex(RuntimeError,'已禁用其他苹果'):ap.replenish(self.dev,a)
        self.assertNotIn(call('shell','input','tap',840,564),self.dev.run.call_args_list)

    def test_map_after_refill_reenters_quest_once(self):
        q=np.zeros_like(self.a)
        support=q.copy()
        self.frames(q,self.a,self.a,self.b,self.b,q,q,support)
        with patch.object(nav,'targets'),patch.object(nav,'select_support') as assist, \
             patch.object(nav,'_action',return_value=('上次执行的关卡',(810,211))), \
             patch.object(nav,'assist_page',side_effect=lambda a:a is support), \
             patch.object(nav,'checked_card',return_value=(q,(810,211))) as checked:
            nav.back_to_team(self.dev,{},{},{},verified_list=True)
            self.assertEqual(checked.call_count,2)
            assist.assert_called_once()
        self.assertEqual(self.dev.run.call_args_list,[
            call('shell','input','tap',810,211),call('shell','input','tap',610,322),
            call('shell','input','tap',840,564),call('shell','input','tap',810,211)])

    def test_unchanged_popup_times_out_without_double_tap(self):
        q=np.zeros_like(self.a)
        self.frames(q,self.a,self.a,self.b,self.b,self.b,self.b,self.b,self.b,self.b)
        with patch.object(nav,'targets'),patch.object(nav,'assist_page',return_value=False), \
             patch.object(nav,'_action',return_value=('上次执行的关卡',(810,211))), \
             patch.object(nav,'checked_card',return_value=(q,(810,211))), \
             patch.object(nav.time,'monotonic',side_effect=[0,0,0,0,0,0,0,0,0,1,1,2,2,22,22]), \
             self.assertRaisesRegex(RuntimeError,'不重复点击'):
            nav.back_to_team(self.dev,{'ap':40},{},{},verified_list=True)
        self.assertEqual(self.dev.run.call_args_list,[
            call('shell','input','tap',810,211),call('shell','input','tap',610,322),
            call('shell','input','tap',840,564)])

    def test_cancel_or_bbc_changed_before_confirmation(self):
        self.frames(self.a,self.b,self.b)
        self.settings.side_effect=[{'apple_type':'gold'}]*3+[{'apple_type':'silver'}]
        with self.assertRaisesRegex(RuntimeError,'设置发生变化'):ap.replenish(self.dev,self.a)
        self.dev.run.assert_called_once_with('shell','input','tap',610,322)
        self.dev.cancelled.return_value=True
        self.dev.run.reset_mock()
        with self.assertRaisesRegex(RuntimeError,'暂停'):ap.replenish(self.dev,self.a)
        self.dev.run.assert_not_called()

    def test_short_bbc_refill_does_not_stop_or_credit_a_run(self):
        active=dict(device_running=True,battle_settings=dict(battle_type_index=0,run_times=1))
        done=dict(device_running=False)
        commit=Mock()
        frames=[dict(kind=k,proof=k=='loot',evidence=k) for k in ('ap','battle','loot')]
        with patch.object(bridge,'start_batch',side_effect=lambda n,c,send,**kw:send()), \
             patch.object(bridge,'state',side_effect=[active,active,done]),patch.object(watch,'stop_owned') as stop, \
             patch.object(watch.rv,'detect_frame',side_effect=frames):
            self.assertEqual(watch.launch(self.dev,1,Mock(),commit,lambda:False).won,1)
        stop.assert_not_called()
        commit.assert_called_once_with(1,'loot')
        self.dev.run.assert_not_called()

    def test_long_waits_never_stop_or_credit_without_battle(self):
        state=dict(device_running=True,battle_settings=dict(battle_type_index=0,run_times=1))
        commit=Mock()
        log=Mock()
        frames=[dict(kind=k,proof=k=='loot',evidence=k) for k in ('ap','ap','unknown','unknown','battle','loot','loot','loot')]
        with patch.object(bridge,'start_batch',side_effect=lambda n,c,send,**kw:send()), \
             patch.object(bridge,'state',side_effect=[state]*7+[dict(device_running=False)]), \
             patch.object(watch,'stop_owned') as stop,patch.object(watch.rv,'detect_frame',side_effect=frames), \
             patch.object(watch.time,'monotonic',side_effect=[0,1,28,150,500,580,620,710,740]):
            self.assertEqual(watch.launch(self.dev,1,log,commit,lambda:False).won,1)
        self.assertIn('25 秒',str(log.call_args_list))
        self.assertIn('145 秒',str(log.call_args_list))
        self.assertIn('8 分钟',str(log.call_args_list))
        stop.assert_not_called()
        commit.assert_called_once_with(1,'loot')
        self.dev.run.assert_not_called()

    def test_all_four_kinds_scroll_and_reject_stone_without_ocr(self):
        import cv2
        def image(types):
            a=screen('list')
            for y,kind in zip([147,294,441],types):
                t=nav.REF['fruit_'+kind]
                b=cv2.resize(t,None,fx=3,fy=3,interpolation=cv2.INTER_LINEAR)
                a[y-25:y-25+len(b),318:318+len(b[0])]=b
            return a
        top=image(['stone','gold','silver'])
        bottom=image(['silver','blue','copper'])
        self.assertEqual(ap._icon(top,147),'stone')
        for kind,y in [('gold',294),('silver',441),('blue',294),('copper',441)]:
            with self.subTest(kind=kind):
                self.dev.refill_apple=kind
                self.settings.return_value={'apple_type':kind}
                self.dev.run.reset_mock()
                actions=[]
                if kind in ('blue','copper'):
                    self.frames(top,bottom,bottom,self.b,self.b)
                    actions.append(call('shell','input','swipe',725,503,725,153,520))
                else:
                    self.frames(top,self.b,self.b)
                result=ap.replenish(self.dev,top)
                self.assertEqual(result.apple,kind)
                actions.extend([call('shell','input','tap',610,y+28),call('shell','input','tap',840,564)])
                self.assertEqual(self.dev.run.call_args_list,actions)
        self.read.assert_not_called()
        self.dev.run.reset_mock()
        self.frames(top,top)
        with self.assertRaisesRegex(RuntimeError,'未找到 BBC 指定的赤铜果实'):
            ap.replenish(self.dev,top)
        self.dev.run.assert_called_once_with('shell','input','swipe',725,503,725,153,520)

    def test_duplicate_icon_never_picks(self):
        with patch.object(ap,'_icon',return_value='silver'),self.assertRaisesRegex(RuntimeError,'重复'):
            ap._find(self.a,'silver')
        self.dev.run.assert_not_called()

    def test_quantity_dialog(self):
        import cv2
        def popup(k):
            a=np.zeros_like(self.a)
            for key,x,y in [('apAmountHeader',499,48),('apAmountCancel',379,557),
                            ('apAmountDecide',778,557),('apOne',739,354),('apMin_copper',402,280)]:
                t=nav.REF[key]
                a[y:y+len(t),x:x+len(t[0])]=t
            t=cv2.resize(nav.REF['fruit_'+k],None,fx=3,fy=3)
            a[112:112+len(t),318:318+len(t[0])]=t
            return a
        for k in ('blue','silver','copper'):
            self.dev.refill_apple=k
            self.settings.return_value={'apple_type':k}
            good=popup(k)
            self.assertEqual(nav.rv.detect_frame(good)['kind'],'ap')
            moved=good.copy()
            moved[275:325,400:445]=0
            changed=good.copy()
            changed[350:390,735:795]=0
            with patch.object(ap,'choices',return_value={k:294}):
                for first,last in [(popup('stone'),good),(good,popup('gold'))]:
                    self.dev.run.reset_mock()
                    self.frames(self.a,first,*([last]*15) if first is good else [first]*15)
                    with self.assertRaises(RuntimeError):ap.replenish(self.dev,self.a)
                    self.dev.run.assert_called_once_with('shell','input','tap',610,322)
                for last in (moved,changed,good):
                    self.dev.run.reset_mock()
                    self.frames(self.a,good,last)
                    self.assertEqual(ap.replenish(self.dev,self.a).count,1)
                    self.assertEqual(self.dev.run.call_args_list,[
                        call('shell','input','tap',610,322),call('shell','input','tap',840,582)])
