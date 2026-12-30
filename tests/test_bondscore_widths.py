"""使用合成金色字形测试羁绊加点，不依赖账号或实机截图。"""
from unittest import TestCase

import cv2
import numpy as np

import bondscore as bs


def render(word,wide=False,connect=False,square=False):
    img=np.zeros((40,220,3),dtype=np.uint8)
    x=4
    for c in word:
        glyph=np.zeros((40,8),np.uint8)
        if c=='+':
            glyph=np.zeros((40,18 if wide else 15),np.uint8)
            glyph[12:29,7:10]=1
            glyph[19:22,:]=1
            if square:
                glyph[12:29,:]=1
        elif c==',':
            glyph=np.ones((40,4),np.uint8)
            glyph[:27]=0
            glyph[36:]=0
        elif c in '()':
            cv2.ellipse(glyph,(7 if c=='(' else 0,20),(6,14),0,90 if c=='(' else -90,270 if c=='(' else 90,1,2)
            if c=='(' and connect:
                # 模拟末位数字和左括号之间的暗金色抗锯齿像素。
                img[20,x-2:x+2]=(12,122,184)
        else:
            width=23 if c=='X' and wide else 14
            glyph=np.zeros((40,width),np.uint8)
            glyph[8:31]=cv2.resize(bs._REF[bs._CHARS.index(c)],(width,23),interpolation=cv2.INTER_NEAREST)
        img[:,x:x+glyph.shape[1]][glyph>0]=(0,165,230)
        x+=glyph.shape[1]+2
    return img


class BondScoreWidths(TestCase):
    def test_short_base_stuck_to_parenthesis_and_wide_operators(self):
        for label in ('+715(+614)', '+715(+250)', '+915(+345)'):
            with self.subTest(label=label):
                row=render(label,wide=True,connect=True)
                self.assertEqual(bs.read_line(row,False),label)
                # 字形一直粘连时不能凭基础值补字。
                row[row[:,:,2]==184]=(0,165,230)
                self.assertEqual(bs.read_line(row,False),'')

    def test_only_literal_next_prefix_can_be_wide(self):
        self.assertEqual(bs.read_line(render('NEXT4,561',wide=True),True),'NEXT4,561')
        self.assertEqual(bs.read_line(render('NEXT4,56X',wide=True),True),'')
        self.assertEqual(bs.read_line(render('NEXT4561',wide=True),True),'')
        self.assertEqual(bs.read_line(render('NETX4,561',wide=True),True),'')

    def test_bad_operator_is_not_a_wide_plus(self):
        self.assertEqual(bs.read_line(render('+715(+614)',wide=True,square=True),False),'')
        self.assertEqual(bs.read_line(render('+715(614)',wide=True),False),'')

    def test_three_digit_base_checks_all_columns_and_keeps_single_reader(self):
        image=np.zeros((720,1280,3),np.uint8)
        rows=[]
        for i in range(5):
            x=85+int(222.6*i)
            image[484:524,x:x+220]=render('+715(+614)',wide=True,connect=True)
            image[523:563,x:x+220]=render(f'NEXT{4561+i:,}',wide=True)
            rows.append([1329,4561+i])
        self.assertEqual(bs.scan(image,715),rows)
        self.assertIsNone(bs.scan(image,815))
        image[:,306:]=0
        self.assertEqual(bs.scan(image,715),[rows[0],None,None,None,None])
        image[:]=0
        self.assertIsNone(bs.scan(image,715))

    def test_regular_thousands_unaffected(self):
        self.assertEqual(bs.read_line(render('+1,630(+1,238)'),False),'+1,630(+1,238)')
        self.assertEqual(bs.read_line(render('NEXT1,040,812'),True),'NEXT1,040,812')
