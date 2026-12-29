"""合成截图和模拟设备，不连接游戏或 AI。"""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import numpy as np

import live_recovery as lr


class Recovery(TestCase):
    def setUp(self):
        self.img = np.zeros((720,1280,3),np.uint8)
        self.frame = (None,self.img,None)
        self.cfg = dict(assistIdx=2,addFriend=1,fullFriendshipStop=1,ignoreFriendship='24')
        self.dev = Mock()
        self.dev.cancelled.return_value=False
        self.dev.snap.return_value=self.frame
        self.show,self.confirm=Mock(),Mock()
        self.log=[]
        for name in ('bridge._request','lantern.read','ds_recovery.secret','ds_recovery.request',
                     'ds_recovery.decide','subprocess.Popen'):
            self.enterContext(patch(name,side_effect=AssertionError(name)))
        self.enterContext(patch.object(lr.rv,'_templates',return_value={'exit':[],'lost':[],'retry':[]}))
        self.enterContext(patch.object(lr.nav,'assist_page',return_value=False))

    def paste(self,k,x,y):
        t=lr.nav.REF[k]
        self.img[y:y+t.shape[0],x:x+t.shape[1]]=t

    def check(self,mode,quest=''):
        self.log.clear()
        lr.run(self.dev,self.cfg,self.frame,SimpleNamespace(mode=mode,quest=quest),self.log.append,self.show,self.confirm)
        return '\n'.join(self.log)

    def test_read_and_action_pairs(self):
        self.assertEqual(set(lr.ACTIONS),{mode for _,modes in lr.GROUPS for mode in modes})
        self.assertEqual({k for k,v in lr.ACTIONS.items() if v[2]},set(lr.PAIRS.values()))
        self.assertTrue(all(not lr.ACTIONS[k][2] for k in lr.PAIRS))

    def test_battle_advances_only_safe_result(self):
        with patch.object(lr.nav,'_action',return_value=('战利品下一步',(1042,652))) as action, patch.object(lr.time,'sleep'):
            self.check('battle_step')
            self.dev.run.assert_called_once_with('shell','input','tap',1042,652)
            self.dev.run.reset_mock()
            action.return_value=('关闭连续出击提示',(842,565))
            with self.assertRaisesRegex(RuntimeError,'左侧'):self.check('battle_step')
            action.return_value=('上次执行的关卡',(632,219))
            with self.assertRaisesRegex(RuntimeError,'结算页'):self.check('battle_step')
            self.dev.run.assert_not_called()

    def test_support_requires_two_matches_and_recheck(self):
        with patch.object(lr.time,'sleep'),patch.object(lr.rv,'_match',side_effect=[.98,.98,0]*2):
            self.check('support_exit')
            self.dev.run.assert_called_once_with('shell','input','tap',640,561)
        self.dev.run.reset_mock()
        with patch.object(lr.rv,'_match',side_effect=[.98,.98,0,.97,0,0]):
            with self.assertRaisesRegex(RuntimeError,'失效支援'):self.check('support_exit')
        self.dev.run.assert_not_called()

    def test_name_plan_needs_same_card_twice(self):
        with patch.object(lr.questguard,'scan',return_value=(('试炼β',920,470,True),)) as scan,patch.object(lr.time,'sleep'):
            self.check('quest_route','试炼β')
            self.dev.run.assert_not_called()
            self.check('quest_step','试炼β')
            self.dev.run.assert_called_once_with('shell','input','tap',920,470)
            self.dev.run.reset_mock()
            scan.side_effect=[(('试炼β',920,470,True),),(('试炼α',920,470,True),)]
            with self.assertRaises(RuntimeError):self.check('quest_step','试炼β')
            self.dev.run.assert_not_called()

    def test_quest_only_taps_verified_card(self):
        self.img[200:223,100:161]=255
        with patch.object(lr.nav,'_action',return_value=('上次执行的关卡',(354,243))),patch.object(lr.time,'sleep'):
            self.check('quest_step')
            self.dev.run.assert_called_once_with('shell','input','tap',354,243)
            self.dev.run.reset_mock()
            self.dev.snap.return_value=(None,np.zeros_like(self.img),None)
            with self.assertRaisesRegex(RuntimeError,'亮度'):self.check('quest_step')
            self.dev.run.assert_not_called()

    def test_relaunch_only_known_steps(self):
        with patch.object(lr.relaunch,'known',return_value=('标题页',(640,542))),patch.object(lr.time,'sleep'):
            self.check('relaunch_step')
            self.dev.run.assert_called_once_with('shell','input','tap',640,542)
            self.dev.run.reset_mock()
            with patch.object(lr.relaunch,'battle_prompt',return_value=True):
                with self.assertRaisesRegex(RuntimeError,'续战'):self.check('relaunch_step')
            self.dev.run.assert_not_called()

    def test_friend_no_request_when_disabled(self):
        self.paste('friendTitle',447,167)
        self.paste('friendEnd',289,589)
        self.paste('friendApply',811,590)
        self.cfg['addFriend']=0
        with patch.object(lr.time,'sleep'):self.check('friend_step')
        self.dev.run.assert_called_once_with('shell','input','tap',330,616)
        self.assertIn('不发送',self.confirm.call_args.args[0])

    def test_friend_confirms_real_send_and_rechecks_person(self):
        self.paste('friendTitle',447,167)
        self.paste('friendEnd',289,589)
        self.paste('friendApply',811,590)
        changed=self.img.copy()
        changed[348:402,407:787]=200
        self.dev.snap.return_value=(None,changed,None)
        with patch.object(lr.time,'sleep'),patch.object(lr.lantern,'read',return_value=[('梅林',.95)]):
            with self.assertRaisesRegex(RuntimeError,'对象发生变化'):self.check('friend_step')
            self.assertIn('梅林',self.confirm.call_args.args[0])
            self.assertIn('真实好友申请',self.confirm.call_args.args[0])
            self.dev.run.assert_not_called()
            self.dev.snap.return_value=self.frame
            self.check('friend_step')
            self.dev.run.assert_called_once_with('shell','input','tap',949,616)

    def test_ai_confirmation_before_upload_and_separate_before_tap(self):
        with patch.object(lr.ds,'enabled',return_value=True),patch.object(lr.ds,'decide',return_value={'action':'exit'}) as query, \
             patch.object(lr,'_interruption',return_value={'kind':'support_lost'}),patch.object(lr.time,'sleep'):
            self.confirm.side_effect=RuntimeError('拒绝发送')
            with self.assertRaisesRegex(RuntimeError,'拒绝发送'):self.check('ai_step')
            query.assert_not_called()
            self.confirm.side_effect=[None,RuntimeError('拒绝点击')]
            with self.assertRaisesRegex(RuntimeError,'拒绝点击'):self.check('ai_step')
            self.dev.run.assert_not_called()
            query.assert_called_once()
            self.confirm.reset_mock(side_effect=True)
            self.check('ai_step')
            self.assertEqual(self.confirm.call_count,2)
            self.assertIn('发送给 DeepSeek',self.confirm.call_args_list[0].args[0])
            self.assertIn('退出支援失效',self.confirm.call_args_list[1].args[0])
            self.dev.run.assert_called_once_with('shell','input','tap',640,561)

    def test_bbc_started_during_approval_blocks_both_ai_paths(self):
        with patch.object(lr.ds,'enabled',return_value=True),patch.object(lr.ds,'decide') as decide, \
             patch.object(lr.ds,'confirm_card') as card,patch.object(lr.questguard,'scan',return_value=[]):
            for point in [None, (880,250)]:
                self.dev.bbc_active=False
                self.confirm.side_effect=lambda *_:setattr(self.dev,'bbc_active',True)
                with patch.object(lr.questguard,'named',return_value=point):
                    with self.assertRaisesRegex(RuntimeError,'BBC 正在执行'):
                        self.check('ai_step','测试关卡')
            decide.assert_not_called()
            card.assert_not_called()
            self.dev.run.assert_not_called()

    def test_ai_unknown_or_dangerous_answer_does_not_leak_or_act(self):
        with patch.object(lr.ds,'enabled',return_value=True),patch.object(lr.ds,'decide',return_value={'action':'buy do-not-print'}) as query:
            with self.assertRaisesRegex(RuntimeError,'AI 动作'):self.check('ai_step')
            query.return_value={'action':'wait','debug':'do-not-print'}
            self.assertNotIn('do-not-print',self.check('ai_step'))
            query.side_effect=RuntimeError('do-not-print')
            with self.assertRaisesRegex(RuntimeError,'请求失败') as e:self.check('ai_step')
            self.assertNotIn('do-not-print',str(e.exception))
            self.assertNotIn('do-not-print',' '.join(self.log))
        self.dev.run.assert_not_called()

    def test_ai_stale_suggestion_stays_idle(self):
        with patch.object(lr.ds,'enabled',return_value=True),patch.object(lr.ds,'decide',return_value={'action':'exit'}), \
             patch.object(lr,'_interruption',side_effect=[{'kind':'support_lost'},None]):
            with self.assertRaisesRegex(RuntimeError,'通过当前页面'):self.check('ai_step')
        self.confirm.assert_called_once()
        self.dev.run.assert_not_called()

    def test_reward_preview_then_step(self):
        self.paste('ceTouch',505,672)
        self.paste('ceType',595,597)
        self.assertIn('礼装展示',self.check('bond_rewards'))
        self.dev.run.assert_not_called()
        self.confirm.assert_not_called()
        with patch.object(lr.nav.time,'sleep'):
            self.assertIn('不连点',self.check('reward_step'))
        self.dev.run.assert_called_once_with('shell','input','tap',640,688)
        self.confirm.assert_called_once()

    def test_approval_changed_or_obscured_never_taps(self):
        self.paste('ceTouch',505,672)
        self.paste('ceType',595,597)
        self.dev.snap.return_value=(None,np.zeros_like(self.img),None)
        with self.assertRaisesRegex(RuntimeError,'变化'):
            self.check('reward_step')
        with patch.object(lr.rv,'_match',side_effect=[.96,0,0]):
            with self.assertRaisesRegex(RuntimeError,'弹窗'):
                self.check('reward_step')
        self.dev.run.assert_not_called()

    def test_friend_settings_and_limit(self):
        self.paste('friendTitle',447,167)
        self.paste('friendEnd',289,589)
        self.paste('friendApply',811,590)
        self.assertIn('按 BBC 设置申请好友',self.check('friends'))
        self.cfg['addFriend']=0
        self.assertIn('结束好友申请',self.check('friends'))
        self.cfg['addFriend']=1
        self.paste('friendLimit',445,279)
        self.paste('friendDisabled',815,591)
        self.assertIn('申请已满，结束',self.check('friends'))
        self.dev.run.assert_not_called()

    def test_max_columns_skip_support(self):
        with patch.object(lr.rv,'bond_summary',return_value=True),patch.object(lr.stagegoals,'templates'), \
             patch.object(lr.stagegoals,'matches',side_effect=[False,False,True,False,False]):
            result=self.check('bond_caps')
        self.assertIn('第 3 列 · 游戏第 4 位 · BBC 监测 · 命中 MAX',result)
        self.assertIn('第 2 列 · 游戏第 2 位 · BBC 忽略',result)
        self.assertIn('连续两帧',result)

    def test_battle_and_loot_not_committed(self):
        report=dict(lr.rv._reply('loot','完整战利品',.97,True),next_center=(1055,615))
        with patch.object(lr.rv,'detect_frame',return_value=report):
            self.assertIn('本次不记账',self.check('battle_frame'))
        self.show.assert_called_once_with(self.frame,(1055,615))
        self.dev.run.assert_not_called()

    def test_interruption_requires_both(self):
        with patch.object(lr.rv,'_match',side_effect=[.98,0,0,.98,.9,0]):
            self.assertIn('普通退出',self.check('support_lost'))
            self.show.assert_not_called()
            self.assertIn('重新选择助战',self.check('support_lost'))
        self.show.assert_called_once_with(self.frame,(640,561))
        self.dev.run.assert_not_called()

    def test_quest_and_ambiguity(self):
        with patch.object(lr.nav,'last_quest',return_value=(719,231)), patch.object(lr.nav,'last_map') as map_test:
            self.assertIn('上次执行',self.check('quest_route'))
            map_test.assert_not_called()
        with patch.object(lr.nav,'last_quest',side_effect=lr.nav.MultipleMarkers('多个')):
            with self.assertRaisesRegex(RuntimeError,'多个'):
                self.check('quest_route')
        self.dev.run.assert_not_called()

    def test_ai_preview_never_prints_or_uses_secrets(self):
        with patch.object(lr.ds,'settings',return_value={'enabled':True,'sealed':'do-not-print'}), \
             patch.object(lr.relaunch,'battle_prompt',return_value=True):
            result=self.check('ai_preview')
            self.assertNotIn('do-not-print',result)
            self.assertIn('已启用',result)
            self.assertIn('原战续接',result)
            self.assertIn('续接',self.check('relaunch_state'))
        self.dev.run.assert_not_called()
        self.confirm.assert_not_called()

    def test_missing_data_cannot_act(self):
        self.frame=(None,self.img[:360],None)
        with self.assertRaisesRegex(RuntimeError,'1280'):
            self.check('reward_step')
        self.confirm.assert_not_called()
        self.dev.run.assert_not_called()
