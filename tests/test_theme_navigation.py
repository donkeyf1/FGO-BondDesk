"""剧情切换后的文字定位；动作按钮、资源及身份仍需单独命中。"""
from unittest import TestCase
from unittest.mock import patch

import cv2
import numpy as np

import apguard
import navigation as nav
import relaunch


def themed(template):
    a=template.copy()
    gray=cv2.cvtColor(a,cv2.COLOR_BGR2GRAY)
    y,x=np.indices(gray.shape)
    mask=(gray<132)&(gray>20)
    a[mask]=np.dstack((75+x%35,103+y%48,166+(x+y)%46))[mask]
    return a


class ThemeNavigation(TestCase):
    def setUp(self):
        self.a=np.zeros((720,1280,3),np.uint8)

    def paste(self,key,x,y,change=True):
        t=nav.REF[key]
        self.a[y:y+t.shape[0],x:x+t.shape[1]]=themed(t) if change else t

    def test_labels_reject_reversed_and_find_colored_background(self):
        for key in ('recoverHeader','apAmountHeader','bondMessage','resultTitle','expHeading',
                    'xpBattle','ceTouch','ceType','ceLabel','ceInfo','ceSkill','takeRewards',
                    'reboot_home','reboot_world','reboot_friend','reboot_notice','reboot_help'):
            with self.subTest(key=key):
                t=nav.REF[key]
                h,w=t.shape[:2]
                rect=(0,0,w+10,h+8)
                self.a.fill(0)
                self.paste(key,6,3)
                self.assertLess(nav.search(self.a,rect,t)[0],.88)
                self.assertEqual(nav.title_position(self.a,rect,t,.88),(6,3))
                self.a[3:h+3,6:w+6]=np.fliplr(themed(t))
                self.assertFalse(nav.title_hit(self.a,rect,t,.88))

    def test_apple_panel_needs_matching_controls(self):
        self.paste('recoverHeader',535,37)
        self.assertEqual(apguard.panel(self.a),'header')
        self.paste('apCancel',380,537,False)
        self.assertEqual(apguard.panel(self.a),'header')
        self.paste('apDecide',780,537,False)
        self.assertEqual(apguard.panel(self.a),'confirm')
        self.a[537:589,780:902]//=2
        self.assertEqual(apguard.panel(self.a),'header')

    def test_assist_title_and_reward_pair(self):
        with patch.object(nav,'image',return_value=nav.REF['resultTitle']):
            self.paste('resultTitle',1031,18)
            self.assertTrue(nav.assist_page(self.a))
            self.a.fill(0)
            self.assertFalse(nav.assist_page(self.a))
        self.paste('bondMessage',698,324)
        self.assertFalse(nav.rv.bond_reward(self.a))
        self.paste('resultTitle',526,32)
        self.assertTrue(nav.rv.bond_reward(self.a))

    def test_relaunch_heading_cannot_click_without_button(self):
        self.paste('reboot_friend',543,12)
        self.assertIsNone(relaunch.known(self.a,{}))
        self.paste('reboot_friendClose',217,591,False)
        self.assertEqual(relaunch.known(self.a,{}),('友情点数',(272,619)))
