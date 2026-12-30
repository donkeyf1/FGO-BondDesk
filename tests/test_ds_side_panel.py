from unittest import TestCase
from unittest.mock import patch, Mock
import numpy as np
import ds_recovery as ds


class SidePanel(TestCase):
    def test_limit_view(self):
        frame=np.full((720,1280,3),205,np.uint8)
        shot=ds._limit_dialog_view(frame)
        for x,y in [(612,171),(450,510),(445,589),(833,589)]:
            self.assertEqual(int(shot[y,x,0]),205)
        for x,y in [(800,379),(830,685),(112,350),(1122,642)]:
            self.assertEqual(int(shot[y,x,0]),0)
        self.assertTrue(np.all(frame==205))

    def setUp(self):
        self.frame = np.zeros((720,1280,3),np.uint8)
        self.frame[648:682,227:409] = 249

    def test_match_angle_brackets_without_swapping_classes(self):
        name='【2027年新年】每日替换 搜集种火〈剑·骑篇〉极级'
        read='【2027年新年】每日替换 搜集种火<剑·骑篇> 极级'
        self.assertEqual(ds.norm(name), ds.norm(read))
        self.assertNotEqual(ds.norm(name), ds.norm(read.replace('剑','术')))
        self.assertNotEqual(ds.norm(name), ds.norm(read.replace('极级','超级')))

    def test_need_title_and_button(self):
        with patch('lantern.read',return_value=[['关卡情报',1],['关闭',.99]]) as ocr:
            self.assertTrue(ds.quest_info(self.frame))
            ocr.return_value=[['其他情报',1],['关闭',.99]]
            self.assertFalse(ds.quest_info(self.frame))
            ocr.return_value=[['关卡情报',1],['决定',.99]]
            self.assertFalse(ds.quest_info(self.frame))
            ocr.return_value=[['关卡情报',.70],['关闭',1]]
            self.assertFalse(ds.quest_info(self.frame))

    def test_recheck_lower_panel_only(self):
        d=Mock(bbc_active=False,ds_quest={'name':'关卡'})
        d.cancelled.return_value=False
        d.snap.return_value=(None,self.frame,None)
        with patch.object(ds,'enabled',return_value=True),patch.object(ds,'_checked_tap',return_value=True) as send, \
                patch.object(ds,'quest_info',return_value=True) as valid:
            self.assertTrue(ds.apply_hint(d,self.frame,'结算回关',dict(action='close',x=320,y=665)))
            self.assertEqual(send.call_args.args[3:5],(322,667))
            valid.return_value=False
            self.assertFalse(ds.apply_hint(d,self.frame,'结算回关',dict(action='close',x=320,y=665)))
            self.assertFalse(ds.apply_hint(d,self.frame,'结算回关',dict(action='close',x=82,y=40)))
            self.assertEqual(send.call_count,1)
