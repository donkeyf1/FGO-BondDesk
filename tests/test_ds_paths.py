"""异常恢复回放。只使用内存中的模拟设备、模拟模型和合成画面。"""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, Mock
import numpy as np

import ds_recovery as ds
import ds_steps
import navigation as nav
import relaunch
import run_entry


class RecoveryPaths(TestCase):
    def setUp(self):
        self.a=np.zeros((720,1280,3),np.uint8)
        self.a[:40]=180
        self.images=[self.a,self.a+30,self.a+60]
        self.dev=Mock(ds_quest={'name':'测试关卡'},bbc_active=False,expected={'addFriend':1})
        self.dev.cancelled.return_value=False
        self.index=0
        self.dev.snap.side_effect=lambda:(None,self.images[self.index],None)
        self.enterContext(patch('time.sleep'))
        self.enterContext(patch.object(ds,'enabled',return_value=True))
        self.incident=self.enterContext(patch.object(ds,'incident'))
        self.original=ds.decide
        self.decide=self.enterContext(patch.object(ds,'decide'))
        self.request=self.enterContext(patch.object(ds,'request',side_effect=AssertionError('offline')))

    def advance(self,*_):
        self.index+=1

    def test_only_retry_after_special_actions(self):
        for stage in ('好友申请后返回','续战等待','补给列表关闭后'):
            for verb in ('retry','done','stop','wait'):
                self.assertTrue(ds_steps.allowed(stage,verb))
            for verb in ('close','exit','quest','next','resume','open_limit','reselect'):
                self.assertFalse(ds_steps.allowed(stage,verb))
                self.assertFalse(ds.apply_hint(self.dev,self.a,stage,dict(action=verb,x=619,y=560)))
        self.dev.run.assert_not_called()

    def test_bbc_takes_over_during_guard(self):
        self.dev.guard.side_effect=lambda:setattr(self.dev,'bbc_active',True)
        with self.assertRaisesRegex(RuntimeError,'BBC'):
            ds.advise(self.dev,self.a,'编队页面',self.dev.ds_quest)
        self.decide.assert_not_called()
        self.dev.run.assert_not_called()

    def test_bbc_starts_during_preparation_no_upload(self):
        self.decide.side_effect=self.original
        def changed(frame):
            self.dev.bbc_active=True
            return frame.copy()
        with patch.object(ds,'sanitized',side_effect=changed),self.assertRaisesRegex(RuntimeError,'已停止'):
            ds.advise(self.dev,self.a,'礼装预览',self.dev.ds_quest)
        self.request.assert_not_called()
        self.dev.run.assert_not_called()

    def test_retry_requires_a_network_screen(self):
        self.decide.return_value=dict(action='retry',x=653,y=510)
        with patch.object(nav.rv,'detect_frame',return_value=dict(kind='ap')),patch('lantern.read',return_value=[('重试',1)]):
            self.assertFalse(ds.fallback(self.dev,self.a,'补给列表关闭后'))
        self.dev.run.assert_not_called()

    def test_frozen_screen_and_coordinate_jitter(self):
        self.assertTrue(ds._checked_tap(self.dev,'网络重连','retry',623,571,self.a))
        self.assertFalse(ds._checked_tap(self.dev,'网络重连','retry',625,575,self.a))
        self.assertEqual(self.dev.run.call_count,1)
        self.assertIn('未变化',self.incident.call_args.args[-1])

    def support(self):
        self.enterContext(patch.object(relaunch,'click_known',return_value=False))
        self.enterContext(patch.object(nav,'assist_page',return_value=False))
        self.enterContext(patch.object(nav,'last_quest',return_value=(840,254)))
        self.enterContext(patch.object(nav.rv,'detect_frame',side_effect=lambda a:
            dict(kind='support_lost' if a is self.a else 'unknown')))
        self.decide.side_effect=[dict(action='exit',x=642,y=561),
                                 dict(action='quest',x=838,y=256,name='测试关卡')]

    def test_support_relogin_relocates_each_step(self):
        self.support()
        self.images=[self.a]+[self.a+n for n in range(10,70,10)]
        pages=[None,('加载完成',(640,670)),('标题页',(640,542)),('取消日历提醒订阅提示',(440,563)),
               ('迦勒底之门',(842,312)),('每日任务',(993,223)),None]
        self.dev.run.side_effect=self.advance
        self.decide.side_effect=[dict(action='close',x=642,y=561),dict(action='lobby',x=640,y=667),
            dict(action='title',x=640,y=551),dict(action='close',x=439,y=562),
            dict(action='entry',x=870,y=320),dict(action='entry',x=921,y=220),
            dict(action='quest',x=838,y=256,name='测试关卡')]
        with patch.object(ds,'_support_login_known',side_effect=lambda *_:pages[self.index]), \
                patch.object(relaunch,'loading',return_value=False),patch.object(relaunch,'battle_prompt',return_value=False):
            self.assertTrue(ds.recover(self.dev,dict(self.dev.ds_quest,_pending_run=21)))
        self.assertEqual([c.args[-2:] for c in self.dev.run.call_args_list],
                         [(640,561),(640,670),(640,542),(440,563),(842,312),(993,223)])
        relaunch.click_known.assert_not_called()
        self.assertFalse(ds_steps.allowed('支援重登回关','exit'))

    def test_slow_exit_is_sent_once_then_login_not_lost(self):
        self.support()
        self.images.extend([self.a+20,self.a+30])
        self.dev.run.side_effect=self.advance
        self.decide.side_effect=[dict(action='exit',x=640,y=562),dict(action='title',x=640,y=540),
                                 dict(action='quest',x=838,y=256,name='测试关卡')]
        def known(a,*_):
            if a is self.images[1]:return ('标题页',(640,542))
        with patch.object(ds,'_support_login_known',side_effect=known),patch.object(relaunch,'loading',return_value=False), \
                patch.object(relaunch,'battle_prompt',return_value=False),patch.object(ds,'_checked_tap',side_effect=lambda *_:self.advance() or True):
            self.assertTrue(ds.recover(self.dev,self.dev.ds_quest))
            self.assertEqual(self.index,2)

    def test_other_quests_use_ds_position_and_visible_label(self):
        self.enterContext(patch('lantern.ispage',return_value=True))
        self.enterContext(patch.object(nav,'assist_page',return_value=False))
        self.enterContext(patch('apguard.panel',return_value=''))
        self.enterContext(patch('questguard.locations',return_value=[]))
        title=self.enterContext(patch.object(nav,'title_hit',return_value=True))
        read=self.enterContext(patch('lantern.read',return_value=[('冠位戴冠战',.99)]))
        goal={'name':'冠位钻研战〔Caster〕Ⅶ'}
        for x,y in ((834,155),(917,325),(944,519)):
            answer=dict(action='entry',name='冠位戴冠战',x=x,y=y)
            self.assertEqual(ds._menu_label(self.a,answer,goal),(x,y))
            for bad in ('购买圣晶石','迦勒底之门','确定',''):
                self.assertIsNone(ds._menu_label(self.a,dict(answer,name=bad),goal))
        title.return_value=False
        read.return_value=[('火山口',.98)]
        self.assertEqual(ds._menu_label(self.a,dict(action='node',x=290,y=367,name='火山口'),{'name':'火山口 极级'}),(290,367))
        self.assertIsNone(ds._menu_label(self.a,dict(action='node',x=290,y=630,name='火山口'),goal))

    def test_calendar_only_allows_cancel_and_never_subscribes(self):
        a=self.a.copy()
        a[538:590,329:951]=255
        with patch('lantern.read',return_value=[('日历提醒订阅功能已实装',.98),('取消',.99),('开启',.99)]):
            self.assertEqual(ds._support_point(a,dict(action='lobby',x=430,y=562),{}),(440,563))
            with self.assertRaises(RuntimeError):
                ds._support_point(a,dict(action='lobby',x=844,y=562),{})

    def test_unknown_exit_never_treated_as_lost_without_full_prompt(self):
        for text,score,expected in [('该支援角色不存在。',.99,'support_lost'),
                                    ('该支援角色不存在',.73,'disconnect'),('关卡已关闭。',.99,'disconnect'),
                                    ('支援角色不存在',.99,'disconnect'),('账号登录异常',.99,'disconnect')]:
            with self.subTest(text=text,score=score),patch('lantern.read',return_value=[(text,score),('退出',.99)]):
                self.assertEqual(nav.rv.exit_dialog(self.a,.99,0)['kind'],expected)

    def test_text_matched_over_bright_changed_background(self):
        template=np.full((24,128,3),27,np.uint8)
        for i in range(0,128,8):
            template[3:22,i+1:i+3]=255
            template[4:7,i:i+6]=255
        frame=self.a.copy()
        frame[310:334,490:618]=np.maximum(template,133)
        variants=[(template,None,(462,300,661,349),None,None)]
        self.assertGreater(nav.rv.lost_strokes(frame,variants),.9)
        frame[310:334,586:618]=133
        self.assertEqual(nav.rv.lost_strokes(frame,variants),0)

    def test_uncertain_map_requires_same_round_and_same_quest(self):
        import questguard
        run=SimpleNamespace(ack=True,first=21,last=100,in_battle=False,initial_assist=False,meter=None,
            info=dict(state='uncertain',pending=True,next=21,last=100),quest=self.dev.ds_quest)
        with patch.object(nav.rv,'detect_frame',return_value={'kind':'unknown'}), \
                patch.object(questguard,'scan',return_value=[('测试关卡',932,232,True)]) as scan, \
                patch.object(nav,'last_quest',return_value=(881,211)) as marker:
            self.assertTrue(run_entry._acknowledged_map(run,self.a,False))
            for item in ('unsettledBattle','battlePaused','resumeLogin'):
                with patch.dict(run.info,{item:True}):
                    self.assertFalse(run_entry._acknowledged_map(run,self.a,False))
            self.assertFalse(run_entry._acknowledged_map(run,self.a,True))
            marker.return_value=(881,419)
            self.assertFalse(run_entry._acknowledged_map(run,self.a,False))
            marker.return_value=(881,211)
            scan.return_value=[('另一个关卡',932,232,True)]
            self.assertFalse(run_entry._acknowledged_map(run,self.a,False))
            run.ack=False
            self.assertFalse(run_entry._acknowledged_map(run,self.a,False))

    def test_route_saves_after_and_rechecks_card(self):
        self.support()
        self.dev.run.side_effect=self.advance
        self.assertTrue(ds.recover(self.dev,self.dev.ds_quest))
        self.dev.run.assert_called_once_with('shell','input','tap',640,561)
        self.assertEqual(self.decide.call_args.kwargs['history'],(('exit',640,561),))
        self.assertTrue(any(c.args[1] is self.images[1] and '操作后' in c.args[2]
                            for c in self.incident.call_args_list))

    def test_route_discards_model_response_after_bbc_restart(self):
        self.support()
        def busy(*args,**kwargs):
            self.dev.bbc_active=True
            return dict(action='exit',x=642,y=561)
        self.decide.side_effect=busy
        with self.assertRaisesRegex(RuntimeError,'BBC'):
            ds.recover(self.dev,self.dev.ds_quest)
        self.dev.run.assert_not_called()

    def test_friend_timeout_does_not_resend(self):
        self.decide.return_value=dict(action='wait')
        with patch.object(nav.rv,'detect_frame',return_value=dict(kind='friend',
                close_center=(312,600),apply_center=(841,611))),self.assertRaisesRegex(RuntimeError,'未重复提交'):
            nav.finish_friend(self.dev,self.a)
        self.assertEqual(self.decide.call_args.args[2],'好友申请后返回')
        self.dev.run.assert_called_once_with('shell','input','tap',841,611)

    def test_reconnect_during_resume_no_second_resume(self):
        self.dev.run.side_effect=self.advance
        self.decide.side_effect=[dict(action='resume',x=839,y=554),dict(action='retry',x=654,y=511)]
        with patch('time.monotonic',side_effect=range(300)),patch.object(relaunch,'battle_prompt',return_value=True), \
             patch.object(relaunch,'focus',return_value=relaunch.PKG),patch('lantern.read',return_value=[('重试',1)]), \
             patch.object(nav.rv,'detect_frame',side_effect=lambda a:dict(kind='battle' if a is self.images[2] else 'disconnect')):
            relaunch.enter_battle(self.dev)
        self.assertEqual([c.args[2] for c in self.decide.call_args_list],['中断战斗','续战等待'])
        self.assertEqual([c.args[-2:] for c in self.dev.run.call_args_list],[(839,554),(654,511)])

    def test_ap_window_never_closed_by_ds(self):
        self.decide.return_value=dict(action='close',x=640,y=616)
        with patch.object(nav.apguard,'panel',return_value='list'),patch('lantern.read',return_value=[('关闭',1)]):
            self.assertFalse(ds.fallback(self.dev,self.a,'补给后返回'))
        self.dev.run.assert_not_called()

    def test_ap_list_recovery_uses_old_checkpoint_no_refill(self):
        run=SimpleNamespace(dev=self.dev,cancelled=self.dev.cancelled,meter=None,quest=self.dev.ds_quest,log=self.dev.log)
        self.dev.run.side_effect=self.advance
        self.decide.return_value=dict(action='retry',x=663,y=510)
        with patch.object(run_entry.bridge,'state',return_value=dict(device_running=False)), \
                patch.object(nav.apguard,'panel',side_effect=lambda a:'list' if a is self.a else ''), \
                patch.object(nav,'assist_page',side_effect=lambda a:a is self.images[2]), \
                patch.object(nav.rv,'detect_frame',return_value=dict(kind='disconnect')), \
                patch('lantern.read',return_value=[('重试',1)]),patch.object(nav.apguard,'replenish') as refill:
            self.assertIs(run_entry._close_paused_ap_list(run),self.images[2])
        self.assertEqual(self.decide.call_args.args[2],'补给列表关闭后')
        self.assertEqual([c.args[-2:] for c in self.dev.run.call_args_list],[(640,616),(663,510)])
        refill.assert_not_called()
