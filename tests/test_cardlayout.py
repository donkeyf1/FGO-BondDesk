from unittest import TestCase
from unittest.mock import Mock, patch
import cv2
import numpy as np
import cardlayout as grid
import cevision as ce
import device
import navigation as nav


def frame(kind, size):
    a = np.zeros((720,1280,3),np.uint8)
    if size:
        a[650:698,6:54] = grid.icons()[size]
    return None,a,kind


class Layout(TestCase):
    def setUp(self):
        self.enterContext(patch('time.sleep'))
        self.dev = Mock()
        self.dev.cancelled.return_value = False

    def test_all_sizes_and_idempotence(self):
        for kind,want in [('sv','小'),('ce','中'),('reward','中')]:
            for initial in grid.NEXT:
                with self.subTest(kind=kind,initial=initial):
                    dev = self.dev
                    dev.reset_mock()
                    state = [initial]
                    def tap(*args):
                        self.assertEqual(args,('shell','input','tap',30,671))
                        state[0]=grid.NEXT[state[0]]
                    dev.run.side_effect=tap
                    dev.peek.side_effect=dev.snap.side_effect=lambda:frame(kind,state[0])
                    result=device.Device.wait(dev,(kind,))
                    self.assertEqual(grid.size(result[1]),want)
                    self.assertIs(grid.prepare(dev,result),result)
                    self.assertEqual(dev.run.call_count,0 if initial==want else 1 if grid.NEXT[initial]==want else 2)

    def test_obscured_changed_and_busy(self):
        for other in [frame('sv',None),frame('sv','中'),frame('ce','大')]:
            self.dev.peek.return_value=other
            with self.assertRaises(RuntimeError):grid.prepare(self.dev,frame('sv','大'))
        self.dev.guard.side_effect=RuntimeError("BBC 正在运行")
        with self.assertRaises(RuntimeError):grid.prepare(self.dev,frame('sv','大'))
        self.dev.run.assert_not_called()

    def test_no_repeat_when_switch_ignored(self):
        f=frame('ce','小')
        self.dev.peek.return_value=self.dev.snap.return_value=f
        with self.assertRaises(RuntimeError):grid.prepare(self.dev,f)
        self.dev.run.assert_called_once()

    def test_medium_remove_uses_native_buttons(self):
        a=frame("reward","中")[1]
        for x in (1056,1187):
            a[280:325,x:x+21]=(210,164,39)
        for x,w in [(486,51),(647,50)]:
            a[655:693,x-60:x+60]=220
            mask=cv2.resize(ce._REMOVE_TEXT.astype(np.float32),(w,27))
            a[661:688,x-25:x-25+w][mask>.5]=20
            hit=ce.remove_button(a)
            if x==486:
                self.assertEqual((hit["x"],ce.click_y(hit,True)),(486,674))
            else:
                self.assertIsNone(hit)

    def test_medium_points(self):
        hits=ce._to_screen([dict(x=577,y=576),dict(x=1136,y=427)],True)
        self.assertEqual(len(hits),1)
        self.assertEqual((hits[0]['x'],ce.click_y(hits[0]),ce.click_y(hits[0],True)),(647,599,673))


class Friend(TestCase):
    def setUp(self):
        self.enterContext(patch('time.sleep'))
        self.a=frame(None,None)[1]
        for key,x,y in [('friendEnd',289,589),('friendTitle',447,167),('friendApply',811,590)]:
            t=nav.REF[key]
            self.a[y:y+t.shape[0],x:x+t.shape[1]]=t
        self.dev=Mock()
        self.dev.cancelled.return_value=False
        self.dev.snap.return_value=(None,self.a,None)

    def test_one_tap_only_by_setting(self):
        d=nav.rv.detect_frame(self.a)
        self.assertEqual(d['kind'],'friend')
        self.assertFalse(d['proof'])
        for flag,x in [(True,949),(False,330)]:
            used=set()
            self.dev.run.reset_mock()
            for _ in range(2):self.assertTrue(nav.handle_friend(self.dev,self.a,flag,used))
            self.dev.run.assert_called_once_with('shell','input','tap',x,616)
        self.assertEqual(nav.friend_action(dict(d,already_sent=True),True)[1],(330,616))

    def test_player_changed_or_active(self):
        b=self.a.copy()
        b[348:402,407:787]=255
        self.dev.snap.return_value=(None,b,None)
        with self.assertRaisesRegex(RuntimeError,'对象'):nav.handle_friend(self.dev,self.a,True,set())
        self.dev.guard.side_effect=RuntimeError('BBC 正在运行')
        with self.assertRaisesRegex(RuntimeError,'BBC'):nav.handle_friend(self.dev,self.a,True,set())
        self.dev.run.assert_not_called()

    def test_back_to_team(self):
        self.dev.snap.side_effect=[(None,self.a,None)]*2+[(None,self.a,'confirm')]
        with patch.object(nav,'targets'),patch.object(nav,'assist_page',return_value=False):
            nav.back_to_team(self.dev,{}, {}, {'addFriend':1})
        self.dev.run.assert_called_once_with('shell','input','tap',949,616)
