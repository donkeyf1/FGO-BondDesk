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


class LoginRoutes(TestCase):
 def setUp(self):
    self.frame=np.full((720,1280,3),72,np.uint8)
    for x in (58,1101):
        self.frame[552:555,x:x+120]=220
        self.frame[603:606,x:x+120]=220
    self.ids=[('清除缓存',.92),('区服选择',.99),('',.13)]

 def test_title_buttons_survive_blink_and_background(self):
    alternate=self.frame.copy()
    alternate[:510]=245
    with patch('lantern.read',return_value=self.ids):
        self.assertTrue(game.title_layout(self.frame))
        for frame in (self.frame,alternate):
            self.assertEqual(game.known(frame,{}),('标题页',(640,542)))
    with patch('lantern.read',return_value=[('清除缓存',.98),('区服不同',.99),('点击屏幕',.99)]):
        self.assertTrue(game.title_identity(self.frame))
    with patch('lantern.read',return_value=[('删除',.98),('区服选择',.99),('',.99)]):
        self.assertFalse(game.title_identity(self.frame,assisted=True))
    with patch('lantern.read',return_value=self.ids) as reader:
        for f in (np.full_like(self.frame,255),np.zeros_like(self.frame),self.frame[:550]):
            self.assertFalse(game.title_identity(f))
        reader.assert_not_called()

 def test_only_login_can_suggest_center_and_only_buttons_are_sent(self):
    import ds_steps,ds_privacy
    self.assertTrue(ds_steps.allowed('闪退重登回关','title'))
    self.assertIn('title=',ds_steps.prompt('闪退重登回关','原关卡'))
    for stage in ('中断战斗','结算回关','支援失效回关','梦火目标恢复'):
        self.assertFalse(ds_steps.allowed(stage,'title'))
    masked=ds_privacy.view(self.frame,self.frame,'闪退重登回关')
    self.assertFalse(masked[:505].any())
    self.assertFalse(masked[610:].any())
    self.assertTrue(masked[575,118].any())
    with patch('lantern.read',return_value=self.ids),patch.object(nav,'assist_page',return_value=False),patch('resultvision.detect_frame',return_value={'kind':'unknown'}):
        for x in (120,1150):
            with self.assertRaises(RuntimeError):
                ds.local_point(self.frame,dict(action='title',x=x,y=565),{})
        self.assertEqual(ds.local_point(self.frame,dict(action='title',x=611,y=554),{}),(640,542))

 def test_first_run_login_is_scoped_and_not_a_normal_pause(self):
    info=dict(next=1,last=2,state='paused',pending=False,plan='known',reason='DeepSeek 回关超时，已保留进度。')
    self.assertTrue(game.can_resume(info,1,2))
    self.assertFalse(game.can_resume(info,1,3))
    for delta in (dict(resumeLogin=False),dict(next=2),dict(state='uncertain'),dict(pending=True),dict(plan=''),dict(reason='手动暂停')):
        self.assertFalse(game.can_resume(dict(info,**delta),1,2))
    self.assertTrue(game.can_resume(dict(info,resumeLogin=True,reason='断网'),1,2))

 def test_dark_load_and_spinner_do_not_spend_model_budget(self):
    black=np.zeros_like(self.frame)
    self.frame[:240]=184
    dim=black.copy()
    dim[705]=202
    self.assertTrue(game.loading(dim))
    self.assertFalse(game.loading(black))
    dev=Mock(bbc_active=False)
    dev.cancelled.return_value=False
    for route in (game.lobby,ds.recover):
        dev.snap.side_effect=[(None,dim)]*13+[(None,self.frame)]
        with patch.object(ds,'enabled',return_value=True),patch.object(game,'focus',return_value=game.PKG),patch.object(game,'battle_prompt',side_effect=lambda a:a is self.frame),patch('time.sleep'),patch('time.monotonic',side_effect=range(80)),patch.object(ds,'advise') as ask:
            result=route(dev,{}) if route is game.lobby else route(dev,{},stage='闪退重登回关')
            self.assertEqual(result,'battle')
            ask.assert_not_called()
    dev.run.assert_not_called()

 def test_avoid_duplicate_tap_while_title_connects(self):
    a=self.frame
    a[704:708]=248
    a[678:689,935:1003]=245
    a[634:671,1167:1200]=245
    with patch('lantern.read',return_value=self.ids):
        self.assertTrue(game.title_identity(a))
        self.assertTrue(game.loading(a))
        self.assertIsNone(game.known(a,{}))
        dev=Mock()
        self.assertFalse(game.click_known(dev,{},a))
        dev.run.assert_not_called()

 def test_health_notice_is_wait_only(self):
    a=np.full_like(self.frame,255)
    a[150:175,550:685]=128
    for y in (249,310,371,433):a[y:y+18,474:770]=140
    self.assertTrue(game.loading(a))
    self.assertIsNone(game.known(a,{}))
    a[418:485]=255
    self.assertFalse(game.loading(a))

 def test_gate_and_daily_label_are_scoped_to_daily_quests(self):
    a=self.frame
    q={'name':'【2027年新年】每日替换 搜集种火〈剑·骑篇〉极级'}
    with patch.object(nav,'image',return_value=np.zeros((32,80,3),np.uint8)),patch.object(nav,'title_position',return_value=(878,200)),patch.object(nav,'title_hit',return_value=True) as home:
        self.assertIsNone(game.daily_entry(a,{'name':'其他活动'}))
        self.assertEqual(game.daily_entry(a,q),('迦勒底之门',(918,216)))
        home.return_value=False
        with patch('lantern.read',return_value=[('每日任务',1)]):
            self.assertIsNone(game.daily_entry(a,q))
        with patch('lantern.read',return_value=[('迦勒底之门',.93)]):
            self.assertEqual(game.daily_entry(a,q),('每日任务',(918,216)))
