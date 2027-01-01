"""补给和素材实机测试的离线用例。"""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np
import live_resources as r


class Services(TestCase):
    def setUp(self):
        self.a=np.zeros((720,1280,3),np.uint8)
        self.dev=Mock()
        self.dev.cancelled.return_value=False
        self.frame=(None,self.a,'confirm')
        self.dev.snap.return_value=self.frame
        self.dev.peek.return_value=self.frame
        self.log=[]
        self.show=Mock()
        self.authorize=Mock()
        for name in ['bridge._request','lantern.spend','lantern.spend_selected','training.one','embers.sell_batch',
                     'embers.archive_batch','apguard.replenish','teapot.set_tea','ds_recovery.advise','subprocess.Popen']:
            self.enterContext(patch(name,side_effect=AssertionError(name)))

    def go(self,key):
        request=SimpleNamespace(mode=key,target='800100')
        r.run(self.dev,dict(allowOtherApple=1),self.frame,request,self.log.append,self.show,self.authorize)
        if not r.ACTIONS[key][2]:
            self.dev.run.assert_not_called()
            self.authorize.assert_not_called()

    def test_manifest(self):
        self.assertEqual(set(r.ACTIONS),{k for _,keys in r.GROUPS for k in keys})
        for read,write in r.PAIRS.items():
            self.assertFalse(r.ACTIONS[read][2])
            self.assertTrue(r.ACTIONS[write][2])
            self.assertEqual(read in r.SERVANT,write in r.SERVANT)
        self.assertEqual(r.PAIRS['tea_view'],'tea_toggle')
        self.assertNotIn('stone_view',r.PAIRS)
        for key,(_,_,active) in r.ACTIONS.items():
            if active:
                with self.subTest(key=key),patch('teapot.SCAN_SECONDS',0),patch('bridge.settings',return_value={'apple_type':'gold'}),self.assertRaises(RuntimeError):
                    self.go(key)
                self.authorize.assert_not_called()
                self.dev.run.assert_not_called()

    def test_apple(self):
        with patch('bridge.settings',return_value={'apple_type':'gold'}),patch('apguard.panel',return_value='list'), \
                patch('apguard.choices',return_value={'silver':120,'gold':270}):
            self.go('ap_view')
            self.show.assert_called_once_with(self.frame,(610,298))
            self.dev.guard.return_value={'allowOtherApple':1}
            self.go('ap_locate')
            self.authorize.assert_called_once()
            self.dev.run.assert_not_called()

    def test_apple_fallback_never_taps(self):
        with patch('bridge.settings',return_value={'apple_type':'gold'}),patch('apguard.panel',return_value='list'), \
                patch('apguard.choices',return_value={'silver':120}),patch('time.sleep'):
            self.dev.guard.return_value={'allowOtherApple':1}
            self.go('ap_locate')
            self.assertIn('备用 · 白银果实',' '.join(self.log))
            self.assertEqual([c.args[2] for c in self.dev.run.call_args_list],['swipe'])

    def test_tea_and_stone(self):
        with patch('teapot.tea_state',return_value=True),patch('teapot.stock',return_value=4),patch('launch_check.empty_item',return_value=False):
            self.go('tea_view')
            self.assertIn('4 个',' '.join(self.log))
        with patch('apguard.panel',return_value='confirm'),patch('supply.proof',return_value=102):
            self.go('stone_view')
            self.assertIn('102',' '.join(self.log))

    def test_capacity(self):
        with patch('overflow._buttons',return_value=[((200,300),[1])]),patch('overflow._lines',return_value=[[2]]), \
                patch('lantern.read',return_value=[('从者持有数已满',.99),('关闭',.98)]):
            self.go('full_view')
            self.show.assert_called_once_with(self.frame,(200,300))

    def _full_dialog(self):
        self.enterContext(patch('overflow._buttons',side_effect=lambda a:[((440,564),[1])] if a is self.a else []))
        self.enterContext(patch('overflow._lines',return_value=[[2]]))
        self.enterContext(patch('lantern.read',return_value=[('从者持有数已满',.99),('关闭',.98)]))
        self.dev.peek.return_value=self.frame

    def test_manage_rechecks_and_stops_at_store(self):
        self._full_dialog()
        other=np.ones_like(self.a)
        self.dev.snap.side_effect=lambda:self.frame if not self.dev.run.called else (None,other,None)
        with patch('time.sleep'),patch('lantern.ispage',side_effect=lambda a,*keys:
                keys==(('main',) if self.dev.run.call_count==1 else ('menu','menuClose'))), \
                patch('embers.near',return_value=True),patch('embers.store',return_value=True), \
                patch('embers.clean_list',side_effect=AssertionError('不处理卡片')):
            self.go('full_manage')
        self.authorize.assert_called_once()
        self.assertEqual([c.args[3:] for c in self.dev.run.call_args_list],
                         [(440,564),(1188,650),(308,598),(930,612)])
        self.assertIn('未选卡',' '.join(self.log))

    def test_manage_stops_on_different_page(self):
        self._full_dialog()
        with patch('overflow.dismiss',return_value=self.frame),patch('embers.branch') as branch:
            self.go('full_manage')
        branch.assert_not_called()
        self.dev.run.assert_not_called()

    def test_manage_stale_dialog(self):
        self._full_dialog()
        self.dev.snap.return_value=(None,np.ones_like(self.a),None)
        with self.assertRaisesRegex(RuntimeError,'变化'):
            self.go('full_manage')
        self.dev.run.assert_not_called()

    def test_ember_filter(self):
        with patch('embers.store',return_value=True),patch('embers.empty',return_value=True),patch('embers.grid',return_value=7), \
                patch('embers.cards',return_value=[5,5,4]),patch('embers.capacity',return_value=1),patch('ember_filter.apply') as apply:
            self.go('ember_view')
            self.assertIn('可处理 1 张',' '.join(self.log))
            self.go('ember_filter')
            self.authorize.assert_called_once()
            self.assertEqual(apply.call_args.args[1:3],('store',[4,5]))
            self.dev.run.assert_not_called()

    def test_storage_zero_uses_both_counts_before_reporting_full(self):
        with patch('embers.store',return_value=True),patch('embers.empty',return_value=True),patch('embers.grid',return_value=7), \
                patch('embers.cards',return_value=[]),patch('lantern.read',side_effect=[
                    [('0/0',.695),('0/300',.999)],
                    [('0/0',q) for q in (.675,.934,.883,.879)]+[('0/300',.999)]*4]):
            self.go('ember_view')
            self.assertIn('保管室已满',' '.join(self.log))
            self.dev.run.assert_not_called()

    def test_storage_zero_requires_consistent_narrow_top_reading(self):
        with patch('embers.store',return_value=True),patch('embers.empty',return_value=True),patch('embers.grid',return_value=7), \
                patch('embers.cards') as cards,patch('lantern.read',side_effect=[
                    [('0/0',.51),('0/300',.999)],
                    [('0/0',.79)]*4+[('0/300',.999)]*4,
                    [('0/0',.962),('0/0',.982),('0/0',.895)]]):
            self.go('ember_view')
            self.assertIn('保管室已满',' '.join(self.log))
            cards.assert_not_called()
            self.dev.run.assert_not_called()

    def test_cancel_before_layout(self):
        with patch('embers.sell',return_value=True),patch('embers.empty',return_value=True),patch('embers.grid',return_value=5), \
                patch('embers.layout') as layout, self.assertRaisesRegex(RuntimeError,'取消'):
            self.authorize.side_effect=RuntimeError('取消')
            self.go('ember_layout')
        layout.assert_not_called()

    def _sale_list(self):
        self.frame=(None,self.a,None)
        self.dev.snap.return_value=self.frame
        self.dev.peek.return_value=self.frame
        self.sell=self.enterContext(patch('embers.sell',return_value=True))
        self.store=self.enterContext(patch('embers.store',return_value=False))
        self.empty=self.enterContext(patch('embers.empty',return_value=True))
        self.enterContext(patch('embers.grid',return_value=5))
        self.branch=self.enterContext(patch('embers.branch',return_value=self.sell))
        self.preview=self.enterContext(patch('bbc_embers.run',return_value=dict(state='preview')))
        self.enterContext(patch('embers.near',return_value=True))
        for name in ('embers.sell_receipt','embers.clean_list','embers.handle','embers.leave'):
            self.enterContext(patch(name,side_effect=AssertionError(name)))

    def test_sale_preview_read_only_and_single_consent_then_stop(self):
        self._sale_list()
        self.go('ember_preview_view')
        self.preview.assert_not_called()
        self.go('ember_preview')
        self.authorize.assert_called_once()
        for text in ('BBC 搓丸子','一至五星','批量拖选','不提交变还','不消耗'):
            self.assertIn(text,self.authorize.call_args.args[0])
        self.preview.assert_called_once_with(self.dev,'sell',[4,5],preview=True)
        self.branch.assert_not_called()
        self.show.assert_called_once_with(self.frame)
        self.assertIn('BBC 已停在变还确认页',' '.join(self.log))
        self.dev.run.assert_not_called()

    def test_sale_preview_never_operates_before_consent_or_after_page_change(self):
        self._sale_list()
        self.store.return_value=True
        with self.assertRaisesRegex(RuntimeError,'从者列表'):self.go('ember_preview')
        self.store.return_value=False
        self.empty.return_value=False
        with self.assertRaisesRegex(RuntimeError,'清空选择'):self.go('ember_preview')
        self.authorize.assert_not_called()
        self.empty.return_value=True
        self.authorize.side_effect=RuntimeError('取消')
        with self.assertRaisesRegex(RuntimeError,'取消'):self.go('ember_preview')
        self.authorize.side_effect=None
        self.empty.side_effect=[True,False]
        with self.assertRaisesRegex(RuntimeError,'发生变化'):self.go('ember_preview')
        self.branch.assert_not_called()
        self.preview.assert_not_called()
        self.dev.run.assert_not_called()

    def test_sale_preview_from_map_uses_verified_empty_sell_list(self):
        self._sale_list()
        listing=np.ones_like(self.a)
        self.sell.side_effect=lambda a:a is listing
        self.dev.snap.side_effect=[self.frame,(None,listing,None),(None,listing,None)]
        with patch('lantern.ispage',side_effect=lambda a,*keys:a is self.a and keys==('main',)):
            self.go('ember_preview_view')
            self.branch.assert_not_called()
            self.go('ember_preview')
        self.authorize.assert_called_once()
        self.branch.assert_not_called()
        self.preview.assert_called_once_with(self.dev,'sell',[4,5],preview=True)
        self.dev.run.assert_not_called()

    def test_sale_preview_cancelled_on_map_or_changed_map_does_not_enter_shop(self):
        self._sale_list()
        self.sell.return_value=False
        self.authorize.side_effect=RuntimeError('取消')
        with patch('lantern.ispage',side_effect=[True, True, False]):
            with self.assertRaisesRegex(RuntimeError,'取消'):self.go('ember_preview')
            self.authorize.side_effect=None
            with self.assertRaisesRegex(RuntimeError,'发生变化'):self.go('ember_preview')
        self.branch.assert_not_called()
        self.preview.assert_not_called()
        self.dev.run.assert_not_called()

    def test_sale_preview_no_retry_on_uncertain_response(self):
        self._sale_list()
        self.preview.side_effect=RuntimeError('确认页未核验')
        with self.assertRaisesRegex(RuntimeError,'确认页未核验'):self.go('ember_preview')
        self.preview.assert_called_once_with(self.dev,'sell',[4,5],preview=True)
        self.dev.run.assert_not_called()

    def test_sale_preview_empty_result_does_not_claim_confirmation(self):
        self._sale_list()
        self.preview.return_value=dict(state='done')
        self.go('ember_preview')
        self.assertIn('没有可试选',' '.join(self.log))
        self.assertNotIn('已停在变还确认页',' '.join(self.log))
        self.preview.assert_called_once_with(self.dev,'sell',[4,5],preview=True)
        self.dev.run.assert_not_called()

    def test_training(self):
        with patch('training.chosen',return_value=True),patch('training.materials',return_value=[4,5]), \
                patch('training.plan',return_value=([4,5],66,67,1000)):
            self.go('training_view')
            self.assertIn('Lv.66 → Lv.67',' '.join(self.log))

    def _training_list(self):
        self.detail=np.ones_like(self.a)
        self.dev.snap.side_effect=lambda:(None,self.detail,None) if self.dev.run.called else self.frame
        self.enterContext(patch('time.sleep'))
        self.enterContext(patch('training.picker',side_effect=lambda a:a is self.a))
        self.enterContext(patch('training.chosen',side_effect=lambda a:a is self.detail))
        self.enterContext(patch('training.find',return_value=(210,350)))
        self.enterContext(patch('embers.grid',return_value=7))
        self.enterContext(patch('lantern.read',return_value=[('玛修·基列莱特',.99),('玛修·基列莱特',.99),('80/90',.99)]))

    def test_select_training_target_only(self):
        self._training_list()
        self.go('training_detail')
        self.authorize.assert_called_once()
        self.dev.run.assert_called_once_with('shell','input','tap',210,350)
        self.assertIn('Lv.80/90',' '.join(self.log))
        self.assertIn('未提交强化',' '.join(self.log))

    def test_training_cancel_and_page_changed(self):
        self._training_list()
        self.authorize.side_effect=RuntimeError('已取消')
        with self.assertRaisesRegex(RuntimeError,'已取消'):self.go('training_detail')
        self.authorize.side_effect=None
        self.dev.snap.side_effect=lambda:(None,self.detail,None)
        with self.assertRaisesRegex(RuntimeError,'已离开'):self.go('training_detail')
        self.dev.run.assert_not_called()

    def test_training_name_not_verified(self):
        self._training_list()
        with patch('lantern.verified_name',return_value=False),self.assertRaisesRegex(RuntimeError,'姓名'):
            self.go('training_detail')
        self.dev.run.assert_called_once_with('shell','input','tap',210,350)

    def test_training_second_crop_reads_two_digit_level(self):
        self._training_list()
        with patch('lantern.read',return_value=[('玛修·基列莱特',.99),('玛修·基列莱特',.99),('60/ 70',.674),('60/70',.994)]):
            self.go('training_detail')
        self.assertIn('Lv.60/70',' '.join(self.log))

    def test_lantern_detail_only(self):
        with patch('live_resources._people',return_value=True),patch('embers.grid',return_value=7), \
                patch('lantern._people',return_value=True),patch('lantern.target',return_value=(110,240)), \
                patch('lantern_picker.select',side_effect=lambda dev,a,sid:dev.run('shell','input','tap',110,240)) as pick, \
                patch('lantern.ispage',return_value=True),patch('lantern.detail_values',return_value=[('14/14',.96),('14/15',.97)]), \
                patch('lantern.open_enabled',return_value=True),patch('time.sleep'):
            self.go('lantern_view')
            self.go('lantern_detail')
            self.authorize.assert_called_once()
            self.dev.run.assert_called_once_with('shell','input','tap',110,240)
            pick.assert_called_once()
            self.assertIn('Lv.14 → Lv.15',' '.join(self.log))
