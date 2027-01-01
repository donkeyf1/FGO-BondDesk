"""Offline checks for battle counting and the per-batch BBC option."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, Mock

import bbc_assist
import bridge
import watch


def frame(name, proof=True):
    return dict(kind=name, proof=proof, evidence=name)


def rows(a, b, extra=None):
    return [[100, a] if a else None, None, [150, b] if b else None, extra, None]


class Accounting(TestCase):
    def replay(self, current, loot=200, repeat=201, prior=None, limit=3, confirmed=True):
        history = prior if prior is not None else {-1: rows(900, None), 0: rows(None, 800)}
        e = watch.Evidence(limit, history)
        seen = []

        def commit(won, why, scores=None):
            seen.append((won, scores))

        for at, kind in [(0, 'battle'), (1, 'victory'), (2, 'victory'), (loot, 'loot'),
                         (repeat, 'repeat'), (245, 'battle'), (345, 'victory'), (346, 'victory')]:
            if e.accept(frame(kind, confirmed or kind != 'loot'), at):
                e.account(current if at == 346 else None, commit)
        return seen

    def test_missing_battle_requires_next_victory_and_two_columns(self):
        current = rows(500, 350)
        self.assertEqual(self.replay(current), [(1, None), (2, None), (3, current)])

    def test_no_extra_credits_from_ordinary_pages(self):
        for kwargs in [dict(loot=4, repeat=6), dict(loot=155), dict(confirmed=False),
                       dict(limit=2), dict(prior={})]:
            self.assertEqual(len(self.replay(rows(500, 350), **kwargs)), 2)

    def test_no_match_on_missing_or_conflicting_scores(self):
        for current in [None, rows(500, None), rows(600, 500), rows(600, 350),
                        rows(500, 3500), rows(0, 350)]:
            self.assertEqual(len(self.replay(current)), 2)
        prior = {0: rows(800, 800, [100, 600])}
        self.assertEqual(len(self.replay(rows(500, 350, [100, 400]), prior=prior)), 2)

    def test_loss_and_support_errors_still_stop(self):
        for kind in ('defeat', 'disconnect', 'support_lost'):
            with self.assertRaises(RuntimeError):
                watch.Evidence(3).accept(frame(kind))


class ContinueBond(TestCase):
    def setUp(self):
        self.page = SimpleNamespace(SS={'fullFriendshipStop': 1, 'apple_type': 'unchanged'},
                                    device=SimpleNamespace(running=False, available=True), stopping=False)
        self.start = Mock(return_value={'success': True})
        self.handlers = {'start_battle': self.start}
        self.scope = dict(CommandDispatcher=SimpleNamespace(HANDLERS=self.handlers),
                          get_bb_page=lambda: self.page,
                          popup_event_queue=SimpleNamespace(empty=lambda: True))
        exec(bbc_assist.EXTENSION, self.scope)
        self.thread = patch('threading.Thread')
        self.thread.start()
        self.addCleanup(self.thread.stop)

    def test_scoped_success_and_no_double_start(self):
        self.assertTrue(self.handlers['bond_continue_start']()['success'])
        self.assertEqual(self.page.SS['fullFriendshipStop'], 0)
        self.assertFalse(self.handlers['start_battle']()['success'])
        self.page.device.running = True
        self.assertFalse(self.handlers['bond_continue_finish']()['success'])
        self.page.device.running = False
        self.assertTrue(self.handlers['bond_continue_finish']()['success'])
        self.assertEqual(self.page.SS, {'fullFriendshipStop': 1, 'apple_type': 'unchanged'})
        self.start.assert_called_once()

    def test_original_start_and_failure_restore(self):
        self.handlers['start_battle']()
        self.assertEqual(self.page.SS['fullFriendshipStop'], 1)
        self.start.return_value = {'success': False}
        self.assertFalse(self.handlers['bond_continue_start']()['success'])
        self.assertEqual(self.page.SS['fullFriendshipStop'], 1)
        self.start.side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            self.handlers['bond_continue_start']()
        self.assertEqual(self.page.SS['fullFriendshipStop'], 1)

    def test_watcher_restores_when_planner_exits(self):
        self.handlers['bond_continue_start']()
        page = self.page
        running = iter((True, True, False))

        def advance(delay):
            page.device.running = next(running)

        with patch('time.sleep', side_effect=advance):
            self.scope['_bd_watch'](self.scope['_bd_session'])
        self.assertEqual(page.SS['fullFriendshipStop'], 1)

    @patch('bridge._request')
    def test_normal_start_respects_bbc_stop_settings(self, request):
        for value in (0,1):
            cfg=dict(fullFriendshipStop=value,servant_0_name='A',servant_1_name='B',servant_2_name='C')
            request.reset_mock()
            request.return_value=dict(battle_type_index=0,run_times=3)
            with patch.object(bridge,'bbc_idle',return_value=cfg):
                bridge.start_batch(3,cfg)
            self.assertEqual([c.args[0] for c in request.call_args_list],['get_settings','start_battle'])
            self.assertEqual(cfg['fullFriendshipStop'],value)


class PassiveBBC(TestCase):
    def setUp(self):
        self.dev=Mock(expected={})
        self.dev.cancelled.return_value=False
        self.dev.snap.return_value=(None,None,None)
        self.enterContext(patch('time.sleep'))
        self.sent=self.enterContext(patch.object(bridge,'start_batch',side_effect=lambda n,c,send,**kw:send()))
        self.stop=self.enterContext(patch.object(bridge,'stop'))
        self.state=self.enterContext(patch.object(bridge,'state'))
        self.active=dict(device_running=True,battle_settings=dict(battle_type_index=0,run_times=2))

    def test_ocr_error_does_not_interrupt_active_bbc(self):
        self.state.return_value=self.active
        self.dev.snap.side_effect=RuntimeError('截图失败')
        with self.assertRaisesRegex(RuntimeError,'截图失败'):
            watch.launch(self.dev,2,Mock(),Mock(),lambda:False)
        self.stop.assert_not_called()
        self.assertTrue(self.dev.bbc_active)

    def test_transient_io_and_late_counter(self):
        import frameio
        down=frameio.CaptureError([frameio.Attempt("RAW",0,"返回为空")])
        one=dict(self.active,battle_settings=dict(battle_type_index=0,run_times=1))
        self.state.side_effect=[bridge.ReadInterrupted("timeout"),self.active,one,one,one,one,
                                dict(one,device_running=False)]
        self.dev.snap.side_effect=[down]+[(None,None,None)]*6
        commit=Mock()
        with patch.object(watch.rv,"detect_frame",side_effect=[frame(k) for k in
                ("battle","unknown","unknown","loot","battle","loot")]),patch.object(
                watch.time,"monotonic",side_effect=[0,1,4,18,19,32,42]):
            tracker=watch.launch(self.dev,2,Mock(),commit,lambda:False)
        self.assertEqual(tracker.won,2)
        self.assertEqual(commit.call_count,2)
        self.sent.assert_called_once()
        self.stop.assert_not_called()

    def test_missing_result_needs_battle_counter_and_followup(self):
        for saw_battle in (False,True):
            track=watch.Evidence(3)
            update=watch.Handoff()
            settings=dict(battle_type_index=0,run_times=3)
            if saw_battle:track.accept(frame("battle"))
            self.assertFalse(update.sample(track,settings,frame("unknown"),0))
            settings.update(run_times=2)
            self.assertFalse(update.sample(track,settings,frame("unknown"),5))
            self.assertFalse(update.sample(track,settings,frame("unknown"),35))
            self.assertEqual(update.sample(track,settings,frame("friend"),36),saw_battle)
            self.assertFalse(update.sample(track,settings,frame("friend"),37))
            self.assertEqual(track.won,int(saw_battle))

    def test_user_pause_is_honored(self):
        self.state.return_value=dict(device_running=False)
        with self.assertRaisesRegex(RuntimeError,'已请求暂停'):
            watch.launch(self.dev,2,Mock(),Mock(),Mock(side_effect=[False,False,True,True]))
        self.stop.assert_called_once()
        self.assertFalse(self.dev.bbc_active)

    def test_no_close_or_setting_changes_while_busy(self):
        self.state.side_effect=[self.active,dict(self.active,device_running=False)]
        with patch.object(bridge,'slots_ready'),patch.object(bridge,'_request') as req,patch.object(bridge,'bbc_idle',side_effect=[{},dict(servant_2_name='A')]):
            with self.assertRaisesRegex(RuntimeError,'通道断开'):
                with bridge.temporary_team(self.dev,{},dict(servant_2_name='A')):
                    self.dev.bbc_active=True
                    raise RuntimeError('通道断开')
            self.assertNotIn('bond_slots_release',[x.args[0] for x in req.call_args_list])
        self.stop.assert_not_called()

    def test_retry_before_assist_selection_only(self):
        import navigation
        self.dev.guard.return_value={}
        self.dev.snap.return_value=self.dev.peek.return_value=(None,None,'confirm')
        self.state.return_value=dict(device_running=False)
        with patch.object(bridge,'assist_ready'),patch.object(navigation,'assist_page',return_value=True),patch.object(navigation,'_check_capacity'),patch.object(navigation.rv,'detect_frame',return_value=frame('unknown')),patch.object(bridge,'_request') as send:
            miss=dict(state='failed',detail='screen / RuntimeError')
            send.side_effect=[{},miss,{},dict(state='done')]
            self.assertEqual(navigation._select_support(self.dev,{},{})[2],'confirm')
            for failure,attempts in [(miss,4),(dict(state='failed',detail='support / RuntimeError'),1)]:
                send.reset_mock()
                send.side_effect=[{},failure]*attempts
                with self.assertRaisesRegex(RuntimeError,'未完成'):
                    navigation._select_support(self.dev,{},{})
                self.assertEqual(send.call_count,attempts*2)
        self.stop.assert_not_called()

    def test_assist_retries_bbc_auto_added_front_slot_only(self):
        import navigation
        import ds_recovery as ds
        cfg=dict(usedServant=[0,1],assistIdx=2)
        after=dict(cfg,usedServant=[0,1,2])
        self.dev.expected=cfg
        self.dev.ds_quest={'name':'测试本'}
        self.dev.snap.return_value=self.dev.peek.return_value=(None,None,'confirm')
        self.state.return_value=dict(device_running=False)
        with patch.object(bridge,'assist_ready'),patch.object(navigation,'assist_page',return_value=True), \
                patch.object(navigation,'_check_capacity'),patch.object(navigation.rv,'detect_frame',return_value=frame('unknown')), \
                patch.object(bridge,'_request') as send,patch.object(ds,'enabled',return_value=True),patch.object(ds,'fallback',return_value=True) as recover:
            for detail in ('screen / RuntimeError','support / RuntimeError'):
                with self.subTest(detail=detail):
                    send.reset_mock()
                    recover.reset_mock()
                    self.dev.guard.side_effect=[cfg,after,after]
                    send.side_effect=[{},dict(state='failed',detail=detail),{},dict(state='done')]
                    self.assertEqual(navigation._select_support(self.dev,{},cfg)[2],'confirm')
                    self.assertEqual(recover.call_count,int(detail.startswith('support')))
                    self.assertEqual([x.args[0] for x in send.call_args_list].count('bond_assist_select'),2)
            for change in (dict(after,assistIdx=1),dict(cfg,usedServant=[0,2,1]),dict(after,onlyFriendAssist=1)):
                send.reset_mock()
                self.dev.guard.side_effect=[cfg,change]
                send.side_effect=[{},dict(state='failed',detail='screen / RuntimeError')]
                with self.assertRaisesRegex(RuntimeError,'配置已变化'):
                    navigation._select_support(self.dev,{},cfg)
                self.assertEqual(send.call_count,2)
        self.stop.assert_not_called()

    def test_adb_reconnect_reuses_only_verified_local_endpoints(self):
        addr='127.0.0.1:7555'
        current=dict(usedServant=[0,1,2],assistIdx=2)
        before=dict(usedServant=[0,1],assistIdx=2)
        self.dev.bbc_active=False
        self.dev.guard.return_value=current
        endpoint=dict(kind='Android',serial=addr)
        eps=dict(snapshot=endpoint,operate=endpoint)
        failed=dict(state='failed',detail='prepare / AdbShellError')
        with patch.object(bridge,'_request') as req:
            req.side_effect=[failed,eps,dict(success=True),eps]
            self.assertTrue(bridge.reconnect_assist(self.dev,before))
            self.assertEqual(req.call_args_list[2].args,('connect_adb',addr))
            for wrong in [dict(eps,operate=dict(endpoint,serial='127.0.0.1:16384')),
                          dict.fromkeys(eps,dict(endpoint,serial='emulator-5554')),
                          dict.fromkeys(eps,dict(endpoint,serial='192.168.0.1:7555')),
                          dict.fromkeys(eps,dict(kind='Mumudevice',index=0))]:
                req.side_effect=[failed,wrong]
                self.assertFalse(bridge.reconnect_assist(self.dev,before))
            for phase in ('screen / RuntimeError','class / AdbShellError','support / AdbShellError'):
                req.side_effect=[dict(failed,detail=phase)]
                self.assertFalse(bridge.reconnect_assist(self.dev,before))
            req.side_effect=[failed,eps,dict(success=True),dict(snapshot=endpoint)]
            with self.assertRaisesRegex(RuntimeError,'重连后设备'):
                bridge.reconnect_assist(self.dev,before)
            self.dev.bbc_active=True
            req.reset_mock()
            self.assertFalse(bridge.reconnect_assist(self.dev,before))
            req.assert_not_called()
        for wrong in ('127.0.0.1:0',addr+' ',addr+' & echo','localhost:7555','192.168.1.4:5555',dict(ip=addr)):
            with self.assertRaises(ValueError):bridge._exchange('connect_adb',wrong)

    def test_assist_preflight_adb_session_reconnected_once(self):
        import navigation
        self.dev.guard.return_value={}
        self.dev.snap.return_value=self.dev.peek.return_value=(None,None,'confirm')
        self.state.return_value=dict(device_running=False)
        miss=dict(state='failed',detail='prepare / AdbShellError')
        with patch.object(bridge,'assist_ready'),patch.object(navigation,'assist_page',return_value=True), \
                patch.object(navigation,'_check_capacity'),patch.object(navigation.rv,'detect_frame',return_value=frame('unknown')), \
                patch.object(bridge,'_request') as send,patch.object(bridge,'reconnect_assist',return_value=True) as reconnect:
            send.side_effect=[{},miss,{},dict(state='done')]
            self.assertEqual(navigation._select_support(self.dev,{},{})[2],'confirm')
            reconnect.assert_called_once()
            reconnect.reset_mock()
            send.side_effect=[{},miss,{},miss]
            with self.assertRaisesRegex(RuntimeError,'AdbShellError'):
                navigation._select_support(self.dev,{},{})
            reconnect.assert_called_once()
            send.side_effect=[{},dict(state='failed',detail='screen / RuntimeError')]*4
            self.dev.guard.return_value={'screenRotation':90}
            with self.assertRaisesRegex(RuntimeError,'90°.*测试连接状况'):
                navigation._select_support(self.dev,{},self.dev.guard.return_value)
        self.stop.assert_not_called()

    def test_support_only_waits_for_bbc(self):
        import navigation
        self.dev.guard.return_value={}
        self.dev.snap.return_value=(None,None,'confirm')
        self.dev.peek.return_value=(None,None,'confirm')
        self.state.return_value=dict(device_running=False)
        with patch.object(bridge,'assist_ready'), patch.object(navigation,'assist_page',return_value=True), \
             patch.object(navigation,'_check_capacity'),patch.object(navigation.rv,'detect_frame',return_value=frame('unknown')), \
             patch.object(bridge,'_request',side_effect=[{},dict(state='working'),dict(state='done')]) as send:
            self.assertEqual(navigation._select_support(self.dev,{},{})[2],'confirm')
            self.assertEqual([x.args[0] for x in send.call_args_list],['bond_assist_select','bond_assist_status','bond_assist_status'])
        pick=bbc_assist.EXTENSION.split('def _bd_pick():',1)[1].split('def _bd_abort():',1)[0]
        self.assertNotIn('_bd_thread.Timer(',pick)
        self.assertNotIn('_bd_thread.Timer(',bbc_assist.EXTENSION.split('def _bd_ember_drag(',1)[0])
        self.assertFalse(self.dev.bbc_active)


class GrandEntry(TestCase):
    def setUp(self):
        import navigation as nav
        import numpy as np
        self.nav=nav
        self.quest=dict(name='冠位钻研战〔Berserker〕 Ⅰ',ap=40)
        self.target='冠位钻研战〔狂战士〕i'
        self.point=nav.questguard.NamedPoint((932,191))
        self.a=np.zeros((720,1280,3),np.uint8)
        self.a[550:579,345:932]=222
        self.a[104:132,818:821]=240
        self.dev=Mock()
        self.dev.cancelled.return_value=False
        self.dev.snap.return_value=(None,self.a.copy(),None)
        self.labels=['冠位钻研战〔狂战士〕｜','是否挑战该关卡？','取消','任务开始','AP消耗：40']
        def read(*args,**kwargs):
            output=[(s,[.99]*len(s)) for s in self.labels]
            output[0][1][-1]=.34
            return output
        self.ocr=self.enterContext(patch('lantern.read',side_effect=read))
        self.enterContext(patch.object(nav.apguard,'panel',return_value=None))
        self.enterContext(patch('time.sleep'))

    def test_card_origin_and_map_marker_must_agree(self):
        target=self.nav.duel_entry_target
        self.assertEqual(target(self.a,self.point,self.quest),self.target)
        for other in ({'name':'其他关卡'},dict(self.quest,ap=90),{},None):
            self.assertFalse(target(self.a,self.point,other))
        with patch.object(self.nav.questguard,'scan',return_value=[(self.target,932,191,True)]):
            self.assertEqual(target(self.a,(879,164),self.quest),self.target)
            self.assertFalse(target(self.a,(879,352),self.quest))

    def test_caster_vii_ap_prompt_is_not_a_purchase_or_another_level(self):
        import cv2
        nav=self.nav
        self.a[104:132,818:821]=0
        for x in (807,823):
            cv2.line(self.a,(x,105),(815,130),(240,240,240),2)
        self.a[104:132,827:830]=240
        self.a[104:132,832:834]=240
        self.dev.snap.return_value=(None,self.a.copy(),None)
        self.labels=['冠位钻研战〔魔术师〕V','是否挑战该关卡？','取消','回复AP',
                     '当前AP不足，无法开始该关卡。','40']
        target=nav.questguard.grand_dialog_title('冠位钻研战〔Caster〕 Ⅶ')
        self.assertEqual(target,('魔术师','vii'))
        for other in (None,('魔术师','vi'),('魔术师','v'),('狂战士','vii')):
            self.assertFalse(nav.grand_prompt(self.dev,self.a,other))
        for index,s in [(3,'确定'),(4,'圣晶石消耗：1'),(4,'当前风暴罐不足')]:
            old=self.labels[index]
            self.labels[index]=s
            self.assertFalse(nav.grand_prompt(self.dev,self.a,target))
            self.labels[index]=old
        self.dev.run.assert_not_called()
        self.assertEqual(nav.grand_prompt(self.dev,self.a,target),'回复AP')
        self.dev.run.assert_called_once_with('shell','input','tap',837,563)
        self.labels[3],self.labels[4]='任务开始',''
        self.assertEqual(nav.grand_prompt(self.dev,self.a,target),'任务开始')
        self.labels[5]='50'
        self.assertFalse(nav.grand_prompt(self.dev,self.a,target))

    def test_labels_difficulty_cost_and_stale_frame(self):
        check=self.nav.confirm_duel_entry
        self.assertFalse(check(self.dev,self.a,self.target+'i'))
        self.ocr.assert_not_called()
        for i,wrong in enumerate(['冠位钻研战〔狂战士〕Ⅱ','是否恢复行动力？','返回','开始任务','AP消耗：50']):
            old=self.labels[i]
            self.labels[i]=wrong
            self.assertFalse(check(self.dev,self.a,self.target))
            self.labels[i]=old
        changed=self.a.copy()
        changed[274:290,700:780]=255
        self.dev.snap.return_value=(None,changed,None)
        self.assertFalse(check(self.dev,self.a,self.target))
        self.dev.snap.return_value=(None,self.a,'confirm')
        self.assertFalse(check(self.dev,self.a,self.target))
        self.dev.snap.return_value=(None,self.a,None)
        self.dev.cancelled.return_value=True
        with self.assertRaisesRegex(RuntimeError,'暂停'):
            check(self.dev,self.a,self.target)
        self.dev.run.assert_not_called()

    def test_no_admission_item_ocr_or_pixel_compare(self):
        for boxes in (self.nav._DUEL_TEXT,self.nav._GRAND_TEXT):
            self.assertTrue(all(bottom<=338 or top>=424 for _,top,_,bottom in boxes))
        fresh=self.a.copy()
        fresh[338:424,490:945]=255
        self.dev.snap.return_value=(None,fresh,None)
        self.assertTrue(self.nav.confirm_duel_entry(self.dev,self.a,self.target))
        self.labels[4:]=['撤退或败北之时，将只消耗AP。','40']
        target=('狂战士','i')
        self.assertEqual(self.nav.grand_prompt(self.dev,self.a,target),'任务开始')
        self.labels[4]='当前风暴罐不足，无法开始该关卡。'
        self.assertFalse(self.nav.grand_prompt(self.dev,self.a,target))
        self.assertEqual(self.dev.run.call_count,2)

    def test_single_stroke_recognized_as_corner_quote_in_live_popup(self):
        self.labels[0]='冠位钻研战〔狂战士〕「'
        check=self.nav.confirm_duel_entry
        self.assertFalse(check(self.dev,self.a,self.target+'i'))
        self.assertFalse(check(self.dev,self.a,self.target.replace('狂战士','剑士')))
        self.dev.run.assert_not_called()
        self.assertTrue(check(self.dev,self.a,self.target))
        self.dev.run.assert_called_once_with('shell','input','tap',837,563)

    def test_only_once_after_verified_click_and_never_on_stop_at_list(self):
        nav=self.nav
        card,support=object(),object()
        self.enterContext(patch.object(nav,'targets'))
        self.enterContext(patch.object(nav,'_check_capacity'))
        self.enterContext(patch.object(nav,'assist_page',side_effect=lambda a:a is support))
        self.enterContext(patch.object(nav,'_action',side_effect=lambda a,*args,**kw:
            ('上次执行的关卡',self.point) if a is card else None))
        self.enterContext(patch.object(nav,'checked_card',return_value=(card,self.point)))
        self.enterContext(patch.object(nav,'scroll_list',return_value=False))
        self.enterContext(patch.object(nav.rv,'detect_frame',return_value={'kind':'unknown'}))
        pick=self.enterContext(patch.object(nav,'select_support'))
        self.dev.snap.side_effect=[(None,im,None) for im in (self.a,card)]
        nav.back_to_team(self.dev,self.quest,{},{},stop_at_list=True,verified_list=True)
        self.dev.run.assert_not_called()
        self.ocr.assert_not_called()
        self.dev.snap.side_effect=[(None,im,None) for im in (card,self.a,self.a,self.a,support)]
        nav.back_to_team(self.dev,self.quest,{},{},verified_list=True)
        self.assertEqual([op.args for op in self.dev.run.call_args_list],
                         [('shell','input','tap',932,191),('shell','input','tap',837,563)])
        self.ocr.assert_called_once()
        pick.assert_called_once()
