from unittest import TestCase
from unittest.mock import patch
import cv2,numpy as np
import filters as f,engine,runner,navigation

class Cards(TestCase):
    def test_boxes(self):
        a=np.zeros((720,1280,3),np.uint8)
        for x,y in f.CELLS:cv2.rectangle(a,(x-87,y-36),(x+93,y+28),(210,110,40),-1)
        with patch.object(f,'sv_dialog',return_value=True):
            dx,dy=f._button_grid(a)
            self.assertLessEqual(abs(dx-3)+abs(dy+4),2)
            a[150:250]=0
            self.assertIsNone(f._button_grid(a))

    def test_banner(self):
        goal='英灵肖像：阿尔托莉雅·潘德拉贡'
        with patch.object(runner.ce,'_list_page',return_value=True),patch('lantern.read') as read:
            read.return_value=[('英灵肖像: 阿尔托莉雅・潘德拉贡',.99)]*2
            self.assertTrue(runner._preview_title(None,goal))
            self.assertFalse(runner._preview_title(None,'英灵肖像：贞德'))
            self.assertFalse(runner._preview_title(None,'英灵肖像'))
            read.return_value=[('英灵极点：阿尔托莉雅·潘德拉贡',.99)]*2
            self.assertFalse(runner._preview_title(None,goal))

    def test_switch(self):
        a=np.zeros((720,1280,3),np.uint8)
        self.assertFalse(engine._off_nearby(a))
        a[661:705,870:914]=navigation.REF['off']
        self.assertTrue(engine._off_nearby(a))
