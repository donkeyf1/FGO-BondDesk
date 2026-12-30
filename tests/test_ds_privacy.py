"""截获本机编码后的模型请求，确保遮挡生效且不改变原帧。"""
import base64
from unittest import TestCase
from unittest.mock import patch
import cv2
import numpy as np
import ds_recovery as ds


class PayloadPrivacy(TestCase):
    def setUp(self):
        self.a=np.full((720,1280,3),203,np.uint8)
        self.request=self.enterContext(patch.object(ds,'request',return_value={'action':'stop'}))
        self.options=self.enterContext(patch.object(ds,'settings',return_value={}))
        self.enterContext(patch.object(ds,'secret',return_value='offline'))
        self.info=self.enterContext(patch.object(ds,'quest_info',return_value=False))
        self.support=self.enterContext(patch('navigation.assist_page',return_value=False))
        self.card=self.enterContext(patch('navigation.last_quest',return_value=None))
        self.friend=self.enterContext(patch('resultvision.friend_prompt',return_value=None))
        self.ap=self.enterContext(patch('apguard.panel',return_value=''))

    def shot(self,stage,**kwargs):
        prev=self.a.copy()
        self.request.reset_mock()
        ds.decide(self.a,'示例关卡',stage,**kwargs)
        self.request.assert_called_once()
        blob=self.request.call_args.args[1][1]['image_url']['url'].split(',')[1]
        image=cv2.imdecode(np.frombuffer(base64.b64decode(blob),np.uint8),1)
        self.assertTrue(np.array_equal(self.a,prev))
        return image

    def test_full_game_requires_informed_choice_including_legacy(self):
        self.enterContext(patch('resultvision.detect_frame',return_value={'kind':'unknown'}))
        self.enterContext(patch.object(ds,'_support_login_known',return_value=None))
        for opts in ({},{'enabled':True},{'enabled':True,'maskGame':False},
                     {'enabled':True,'screenNotice':'game-v1','maskGame':True},
                     {'enabled':False,'screenNotice':'game-v1','maskGame':False}):
            self.options.return_value=opts
            self.assertFalse(self.shot('网络重连')[100,100].any())
        self.options.return_value={'enabled':True,'maskGame':False,'screenNotice':'game-v1'}
        for stage in ('网络重连','梦火确认框','支援重登回关','助战选择','结算回关'):
            self.assertGreater(self.shot(stage).min(),195)
        self.assertNotIn('黑色区域是本地隐私遮挡',self.request.call_args.args[1][0]['text'])
        self.card.return_value=(881,211)
        self.assertLess(self.shot('支援重登回关').shape[0],720)

    def test_changed_mask_drops_old_whole_frame(self):
        self.options.return_value={'enabled':True,'maskGame':False,'screenNotice':'game-v1'}
        with self.assertRaisesRegex(RuntimeError,'未发送完整'):
            ds.decide(self.a,'测试关卡','网络重连',before_send=lambda:self.options.return_value.update(maskGame=True))
        self.request.assert_not_called()

    def test_scrollable_support_and_changed_stage(self):
        for stage in ('助战选择','结算回关','闪退重登回关','梦火目标恢复'):
            self.support.return_value=stage!='助战选择'
            self.card.return_value=(881,211)
            pic=self.shot(stage)
            self.assertFalse(pic[188:690,211:1200].any())
            self.assertGreater(pic[17,1120,0],193)
            self.assertGreater(pic[125,935,0],193)
        self.card.assert_not_called()

    def test_friend_and_ap_suppress_details(self):
        self.friend.return_value={'kind':'friend'}
        shot=self.shot('网络重连')
        self.assertFalse(shot[335:515].any())
        self.assertFalse(shot[:118].any())
        self.assertGreater(shot[620,895,0],195)
        self.ap.return_value='amount'
        shot=self.shot('结算回关')
        self.assertFalse(shot[133:512,201:1118].any())
        self.assertFalse(shot[620:690,:465].any())
        self.assertGreater(shot[62,612,0],195)

    def test_friend_header_without_buttons_and_friend_points(self):
        import navigation
        def paste(key,x,y):
            ref=navigation.REF[key]
            h,w=ref.shape[:2]
            self.a[y:y+h,x:x+w]=ref
        paste('friendTitle',447,167)
        shot=self.shot('结算回关')
        self.assertFalse(shot[341:500].any())
        self.a.fill(203)
        paste('reboot_friend',543,12)
        paste('reboot_friendClose',217,591)
        shot=self.shot('闪退重登回关')
        self.assertFalse(shot[112:550].any())
        self.assertGreater(shot[590:623,239:280].mean(),10)

    def test_last_moment_cancellation_for_each_image_path(self):
        def cancel():raise RuntimeError('已取消')
        for point in (None,(881,211)):
            self.card.return_value=point
            with self.assertRaisesRegex(RuntimeError,'已取消'):
                ds.decide(self.a,'测试','结算回关',before_send=cancel)
        with patch.object(ds,'enabled',return_value=True):
            with self.assertRaisesRegex(RuntimeError,'已取消'):
                ds.confirm_card(self.a[220:357,201:803],before_send=cancel)
        self.request.assert_not_called()

    def test_bracket_variants_still_require_the_same_difficulty(self):
        q='【每日替换】搜集种火〈剑·骑篇〉极级'
        self.assertEqual(ds.norm(q),ds.norm('〔每日替换】 搜集种火<剑·骑篇>极级'))
        self.assertNotEqual(ds.norm(q),ds.norm(q.replace('极级','超级')))

    def test_limit_click_does_not_send_cost_or_identity_box(self):
        for stage,button in [('梦火确认框',None),('梦火目标恢复','confirm_limit')]:
            shot=self.shot(stage,lantern_context=dict(name='从者',level=12,button=button))
            self.assertFalse(shot[243:441].any())
            self.assertFalse(shot[659:].any())
            self.assertGreater(shot[586,856,0],193)
        shot=self.shot('梦火目标恢复',lantern_context=dict(button='open_limit',name='从者',level=11))
        self.assertFalse(shot[410:596].any())
        self.assertGreater(shot[670,1161,0],193)
        self.assertGreater(shot[264,497,0],193)

    def test_preserve_only_visible_side_panel_controls(self):
        self.info.return_value=True
        shot=self.shot('支援失效回关')
        self.assertGreater(shot[663,323,0],195)
        self.assertFalse(shot[180:620].any())
        self.assertFalse(shot[:,605:].any())

    def test_card_only_and_no_fallback_to_full_screen(self):
        self.card.return_value=(881,211)
        self.assertEqual(self.shot('支援失效回关').shape,(152,1240,3))
        self.support.side_effect=OSError('no layout')
        shot=self.shot('编队页面')
        self.assertFalse(shot[210:].any())
        self.a=self.a[:480].copy()
        with self.assertRaisesRegex(ValueError,'遮挡'):self.shot('助战选择')
        self.request.assert_not_called()

    def test_controlled_screens_mask_account_bar_and_stock(self):
        for stage in ('结算回关','闪退重登回关','从者筛选','种火页面','梦火页面','补给后返回',
                      '卡片列表','未知','礼装预览','网络重连','中断战斗'):
            with self.subTest(stage=stage):
                shot=self.shot(stage)
                self.assertFalse(shot[564:592,165:328].any())
                self.assertFalse(shot[678:700,160:330].any())
