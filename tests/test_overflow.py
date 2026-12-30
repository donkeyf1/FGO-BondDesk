"""Inventory detection and safe handoff. No device, server, assets or ADB required."""
from contextlib import ExitStack
from unittest import TestCase
from unittest.mock import Mock, patch
import numpy as np

import bridge
import overflow as inv
import watch


def modal():
    a=np.full((720,1280,3),(170,104,53),np.uint8)
    for x in range(450,800,30):
        a[294:319,x:x+20]=248
    for x in (440,840):
        a[535:593,x-125:x+125]=238
        for w in (-27,5):
            a[550:579,x+w:x+w+20]=15
    return a


def dark_modal(bg=(62,45,43)):
    frame=np.full((720,1280,3),bg,np.uint8)
    for y in (154,198,242,328,372):
        for x in range(510,760,28):
            frame[y:y+25,x:x+19]=238
    for x,y in ((346,476),(640,476),(934,476),(640,563)):
        frame[y-29:y+29,x-128:x+128]=240
        for w in (-27,6):
            frame[y-14:y+14,x+w:x+w+20]=19
    return frame


class Inventory(TestCase):
    @patch('lantern.read')
    def test_capacity_panel_is_independent_of_background(self,ocr):
        body=['从者数已超上限。','请至少留1个以上从者空位，','否则无法执行任务出击。','当前持有数','1005/1000']
        for bg in ((68,51,32),(46,45,45),(134,144,135),(167,99,47),(19,14,11)):
            a=dark_modal(bg)
            with self.subTest(bg=bg):
                ocr.return_value=[(t,.99) for t in body+['变还','强化','关闭','灵基保管室']]
                self.assertTrue(inv._capacity_layout(inv._buttons(a)))
                self.assertEqual(inv._inspect(a),(True,(640,563)))
                for bad in ('概念礼装的持有数已满','保管室的从者持有数已满','友情点数','从者数即将超过上限'):
                    ocr.return_value[0]=(bad,.99)
                    self.assertFalse(inv.detect(a))

    @patch('lantern.read')
    def test_ds_must_not_close_capacity_as_a_generic_dialog(self,ocr):
        import ds_recovery as ds
        frame=dark_modal()
        ocr.return_value=[(s,.99) for s in ('从者数已超上限。','请至少留1个以上从者空位，','否则无法执行任务出击。',
                            '当前持有数','1005/1000','变还','强化','关闭','灵基保管室')]
        dev=Mock(bbc_active=False)
        dev.cancelled.return_value=False
        dev.snap.return_value=(None,frame,None)
        with patch.object(ds,'enabled',return_value=True),patch('apguard.panel',return_value=''), \
                patch.object(ds,'quest_info',return_value=False),self.assertRaises(inv.Full):
            ds.apply_hint(dev,frame,'结算回关',dict(action='close',x=640,y=562))
        dev.run.assert_not_called()

    def test_positive_only_for_held_servants(self):
        for text in ('从者数已超上限。','从者持有数超过上限。','持有的从者数量已达到上限。','从者的持有数已满！'):
            self.assertTrue(inv._notice([(text,.99)]))
            self.assertFalse(inv._notice([(text,.73)]))
        self.assertTrue(inv._notice([('从者持有数',.99),('已达到上限',.95)]))
        for text in ('从者持有数即将超过上限','从者持有上限1000','保管室的从者持有数超过上限',
                     '概念礼装的持有数已满','礼物盒已满','该支援角色不存在','是否连续进行同一关卡？',
                     '如果继续从者持有数超过上限','从者的羁绊等级已达到上限'):
            self.assertFalse(inv._notice([(text,.99)]))

    @patch('lantern.read')
    def test_verified_safe_button(self,ocr):
        a=modal()
        ocr.return_value=[('从者持有数超过上限',.99),('关闭',.99),('灵基变还',.99)]
        self.assertEqual(inv._inspect(a),(True,(440,564)))
        for btn in [('取消',.51),('确定',1),('商店',1),('退出',1),('出售',1)]:
            ocr.return_value[1]=btn
            self.assertEqual(inv._inspect(a),(True,None))
        ocr.return_value[1:]=[('关闭',1),('取消',1)]
        self.assertEqual(inv._inspect(a),(True,None))
        ocr.side_effect=RuntimeError('missing OCR')
        self.assertFalse(inv.detect(a))
        ocr.reset_mock()
        for frame in (None,np.zeros_like(a),a[:600],np.full_like(a,240)):
            self.assertFalse(inv.detect(frame))
        ocr.assert_not_called()

    @patch('time.sleep')
    @patch('lantern.read')
    def test_only_close_once_on_stable_text(self,ocr,sleep):
        a=modal()
        dev=Mock()
        dev.cancelled.return_value=False
        page=(None,a,None)
        done=(None,np.zeros_like(a),None)
        dev.snap.side_effect=[page,page,done]
        dev.peek.return_value=page
        ocr.return_value=[('从者持有数超过上限',.99),('关闭',.99),('商店',.99)]
        self.assertIs(inv.dismiss(dev),done)
        dev.run.assert_called_once_with('shell','input','tap',440,564)
        dev.run.reset_mock()
        dev.snap.side_effect=[page,page]
        dev.peek.return_value=done
        with self.assertRaises(RuntimeError):inv.dismiss(dev)
        dev.run.assert_not_called()


class Interrupt(TestCase):
    def setup_frames(self,frames,left,stopped=True,second=True):
        ctx=ExitStack()
        self.addCleanup(ctx.close)
        stub=lambda *a,**kw:ctx.enter_context(patch.object(*a,**kw))
        active=dict(device_running=True,battle_settings=dict(battle_type_index=0,run_times=left))
        idle=dict(device_running=not stopped,battle_settings=active['battle_settings'])
        self.commit=Mock()
        self.dev=Mock(expected={})
        self.dev.snap.return_value=(None,modal(),None)
        self.stop=stub(bridge,'stop')
        stub(bridge,'start_batch',side_effect=lambda n,c,send,**kw:send())
        stub(bridge,'state',side_effect=[active]*max(1,len(frames)-1)+[idle]*20)
        stub(watch.rv,'detect_frame',side_effect=[
            dict(kind=k,proof=k in ('victory','loot'),evidence=k) for k in (frames if len(frames)>1 else ['unknown']+frames)])
        self.tested=stub(inv,'detect',side_effect=[True,second])
        ctx.enter_context(patch('time.sleep'))

    def launch(self,n):
        return watch.launch(self.dev,n,Mock(),self.commit,lambda:False)

    def test_before_first_run(self):
        self.setup_frames(['unknown'],3)
        with self.assertRaises(inv.Full) as exc:self.launch(3)
        self.assertEqual(exc.exception.won,0)
        self.stop.assert_not_called()
        self.commit.assert_not_called()

    def test_committed_credit_survives_full(self):
        self.setup_frames(['battle','loot','unknown'],2)
        with self.assertRaises(inv.Full) as exc:self.launch(3)
        self.assertEqual(exc.exception.won,1)
        self.stop.assert_not_called()
        self.commit.assert_called_once_with(1,'loot')
        self.assertEqual(self.tested.call_count,2)

    def test_no_extra_credits_when_complete(self):
        self.setup_frames(['battle','loot','unknown'],0)
        self.assertEqual(self.launch(1).won,1)
        self.commit.assert_called_once_with(1,'loot')
        self.stop.assert_not_called()

    def test_no_handoff_during_unverified_battle(self):
        self.setup_frames(['battle','unknown'],3)
        with self.assertRaisesRegex(RuntimeError,'无法核实'):self.launch(3)
        self.commit.assert_not_called()
        self.stop.assert_not_called()

    def test_untrusted_counter(self):
        self.setup_frames(['unknown'],2)
        with self.assertRaisesRegex(RuntimeError,'无法核实'):self.launch(3)
        self.commit.assert_not_called()

    def test_approved_full_stops_owned_batch_after_repeated_proof(self):
        self.setup_frames(['battle','loot','unknown'],2,stopped=False)
        active=dict(device_running=True,battle_settings=dict(battle_type_index=0,run_times=2))
        self.dev.peek.return_value=self.dev.snap.return_value
        self.tested.side_effect=None
        self.tested.return_value=True
        bridge.state.side_effect=[active]*4+[dict(active,device_running=False)]*10
        with self.assertRaises(inv.Full) as caught:
            watch.launch(self.dev,3,Mock(),self.commit,lambda:False,manage_full=True)
        self.assertEqual(caught.exception.won,1)
        self.stop.assert_called_once()
        self.commit.assert_called_once()
        self.assertFalse(self.dev.bbc_active)

    def test_approved_full_changed_frame_does_not_stop(self):
        self.setup_frames(['battle','loot','unknown'],2,stopped=False,second=False)
        self.dev.snap.side_effect=[self.dev.snap.return_value]*4+[RuntimeError('读取停止')]
        with self.assertRaisesRegex(RuntimeError,'读取停止'):
            watch.launch(self.dev,3,Mock(),self.commit,lambda:False,manage_full=True)
        self.stop.assert_not_called()

    def test_stop_not_confirmed(self):
        self.setup_frames(['unknown'],3,stopped=False)
        self.dev.snap.side_effect=[self.dev.snap.return_value,RuntimeError('画面不可读')]
        with self.assertRaisesRegex(RuntimeError,'画面不可读'):self.launch(3)
        self.tested.assert_not_called()
        self.commit.assert_not_called()
        self.stop.assert_not_called()

    def test_dialog_changed_before_stop(self):
        self.setup_frames(['unknown'],3,second=False)
        with self.assertRaisesRegex(RuntimeError,'提示已变化'):self.launch(3)
        self.commit.assert_not_called()
