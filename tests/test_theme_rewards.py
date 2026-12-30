"""主题背景回归。只用已有的字形模板，不带入玩家截图。"""
import unittest
import cv2
import numpy as np
import navigation
import resultvision as rv
import gear


def repaint(t, color, bg):
    if color=='red':
        ink=t[:,:,2].astype(int)-t[:,:,0]>70
    else:
        ink=t.min(2)>=165
    if color=='blue_rim':ink|=(t[:,:,0].astype(int)-t[:,:,2]>50)
    rim=cv2.dilate(ink.astype(np.uint8),np.ones((5,5),np.uint8))>0
    return np.where(rim[:,:,None],t,np.array(bg,np.uint8))


def place(a,x,y,t):
    h,w=t.shape[:2]
    a[y:y+h,x:x+w]=t


class ThemeRewards(unittest.TestCase):
    def test_battle_title_requires_white_strokes_and_blue_outline(self):
        t=navigation.REF['resultTitle']
        for bg in ([19,81,169],[21,12,5],[142,126,82]):
            r=repaint(t,'blue_rim',bg)
            self.assertTrue(rv._letter_score(r,t,'blue_rim'))
            self.assertFalse(rv._letter_score(np.flip(r,1),t,'blue_rim'))
            self.assertFalse(rv._letter_score((r*.6).astype('uint8'),t,'blue_rim'))
            self.assertFalse(rv._letter_score(cv2.cvtColor(cv2.cvtColor(r,cv2.COLOR_BGR2GRAY),
                                                        cv2.COLOR_GRAY2BGR),t,'blue_rim'))

    def test_friend_limit_never_uses_apply_when_button_disabled(self):
        a=np.zeros((720,1280,3),np.uint8)
        ref=navigation.REF
        place(a,289,589,ref['friendEnd'])
        place(a,447,167,repaint(ref['friendTitle'],'white',[30,115,216]))
        place(a,445,279,repaint(ref['friendLimit'],'red',[215,180,26]))
        self.assertIsNone(rv.friend_prompt(a))
        place(a,815,591,ref['friendDisabled'])
        result=rv.friend_prompt(a)
        self.assertTrue(result['limit_reached'])
        self.assertNotIn('apply_center',result)
        a[166:246]=0
        self.assertIsNone(rv.friend_prompt(a))

    def test_equipment_pages_still_need_their_buttons(self):
        for text,x,y,btn,bx,by,check in (
                ('header',1044,3,'close',78,18,gear.selector),
                ('title',485,102,'done',575,540,gear.panel)):
            a=np.zeros((720,1280,3),np.uint8)
            place(a,x,y,repaint(gear.REF[text],'white',[62,33,90]))
            place(a,562,324,gear.REF['skill'])
            self.assertFalse(check(a))
            place(a,bx,by,gear.REF[btn])
            self.assertTrue(check(a))
            self.assertFalse(check((a*.52).astype(np.uint8)))
