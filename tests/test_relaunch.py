from unittest import TestCase
from unittest.mock import Mock,patch
import relaunch as game, ds_recovery as ds
import numpy as np, navigation as nav

class Cold(TestCase):
 def test_only_resume_same_checkpoint(self):
    info=dict(next=30,state='paused',pending=False,reason='游戏退出，准备恢复。')
    self.assertTrue(game.can_resume(info,30))
    self.assertFalse(game.can_resume(info,29))
    self.assertFalse(game.can_resume(dict(info,pending=True),30))
    self.assertFalse(game.can_resume(dict(info,reason='识别超时'),30))
 def test_continue_button_must_match_both_labels_and_ds(self):
    a=np.zeros((720,1280,3),np.uint8)
    for part,x,y in [('Text',395,285),('Yes',756,522),('No',353,522)]:
        t=nav.REF['reboot_continue'+part];a[y:y+len(t),x:x+t.shape[1]]=t
    self.assertTrue(game.battle_prompt(a))
    d=Mock(ds_quest={},bbc_active=False)
    d.snap.return_value=(None,a,None)
    d.cancelled.return_value=False
    with patch('time.sleep'),patch('time.monotonic',side_effect=range(100)),patch.object(ds,'enabled',return_value=True),patch.object(ds,'advise') as advice:
        for action,x in [('resume',430),('buy',840),('stop',840)]:
            advice.return_value=dict(action=action,x=x,y=550)
            with self.assertRaisesRegex(RuntimeError,'入口'):game.enter_battle(d)
        d.run.assert_not_called()
        advice.return_value=dict(action='resume',x=840,y=550)
        with patch.object(game,'focus',return_value=game.PKG),patch('resultvision.detect_frame',return_value={'kind':'battle'}):
            game.enter_battle(d)
        d.run.assert_called_once_with('shell','input','tap',840,550)
    a[519:589,750:929]=0
    self.assertFalse(game.battle_prompt(a))
 def test_launcher_and_process_gone(self):
    dev=Mock()
    dev.run.side_effect=[b'mCurrentFocus=Window{a u0 app.lawnchair/a}',b'app.lawnchair/.Home',b'PID CMD\n1 a\n2 b\n3 c\n4 d']
    self.assertTrue(game.on_launcher(dev))
    dev.run.side_effect=[b'mCurrentFocus=Window{a u0 app.lawnchair/a}',b'app.lawnchair/.Home',b'PID CMD\n1 a\n2 b\n3 c\n4 com.bilibili.fatego']
    self.assertFalse(game.on_launcher(dev))
    dev.run.side_effect=[b'mCurrentFocus=Window{a u0 com.browser/.Web}',b'app.lawnchair/.Home']
    self.assertFalse(game.on_launcher(dev))
 def test_disabled_and_cancelled(self):
    d=Mock()
    with patch.object(ds,'enabled',return_value=False):self.assertFalse(game.missing(d))
    d.run.assert_not_called()
    d.cancelled.return_value=True
    with patch.object(ds,'enabled',return_value=True),self.assertRaises(RuntimeError):game.open_game(d)
    d.run.assert_not_called()
 def test_require_repeated_and_specific_evidence(self):
    d=Mock();d.cancelled.return_value=False
    with patch.object(ds,'enabled',return_value=True),patch.object(game,'on_launcher',side_effect=[True,False]),patch('time.sleep'):
        self.assertFalse(game.missing(d))
    a=np.zeros((720,1280,3),np.uint8)
    self.assertIsNone(game.known(a,{}))
    for name,x,y in [('home',1173,6),('arc',758,312)]:
        t=nav.REF['reboot_'+name];a[y:y+len(t),x:x+t.shape[1]]=t
    self.assertIsNone(game.known(a,{'name':'其他关卡'}))
    self.assertEqual(game.known(a,{'name':'Ｍ·光谱 追忆战α'})[1],(865,345))
 def test_no_login_action_from_bad_dimensions(self):
    self.assertIsNone(game.known(np.zeros((1080,1920,3),np.uint8),{}))

 def test_login_overlay_does_not_click(self):
    dev=Mock()
    dev.guard.side_effect=[RuntimeError('模拟器前台不是国服 FGO。'),RuntimeError('已请求暂停。')]
    with patch.object(game,'known',return_value=('标题页',(640,542))),patch('time.sleep'):
        self.assertTrue(game.click_known(dev,{},Mock()))
        dev.run.assert_not_called()
        with self.assertRaisesRegex(RuntimeError,'暂停'):game.stable(dev)
 def test_relaunch_stage(self):
    d=Mock()
    with patch.object(game,'open_game'),patch.object(game,'lobby'),patch.object(ds,'recover') as recover:
        game.resume(d,{'name':'测试'})
        recover.assert_called_once_with(d,{'name':'测试'},stage='闪退重登回关')
 def test_stone_preview_only(self):
    import supply,apguard
    dev=Mock()
    dev.snap.side_effect=[(None,i) for i in range(3)]
    with patch.object(apguard,'_scroll',return_value='list'),patch.object(apguard,'_check'),patch.object(apguard,'panel',side_effect=['list','confirm','confirm']),patch.object(apguard,'_icon',return_value='stone'),patch.object(supply,'proof',return_value=140),patch('time.sleep'):
        self.assertEqual(supply.stone_preview(dev,None,'gold'),140)
        dev.run.assert_called_once_with('shell','input','tap',610,160)
    with patch.object(supply,'stone_preview') as preview,self.assertRaisesRegex(RuntimeError,'上限'):
        supply.stone(dev,None,'gold',supply.Meter(None,None,40),None)
    preview.assert_not_called()
