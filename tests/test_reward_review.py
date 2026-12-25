"""Synthetic confirmation-page slots and transfer OCR. No live game access."""
import unittest
from unittest.mock import patch
import cv2
import numpy as np
import cevision as ce
import runner
import transfer


class RewardSlot(unittest.TestCase):
    def setUp(self):
        base=cv2.resize(ce._grand_blank_ref(),(188,85))
        self.card=cv2.convertScaleAbs(base,alpha=1.65,beta=3)
        self.image=np.zeros((720,1280,3),np.uint8)
        for x in ce._SLOTS:
            self.image[435:520,x:x+188]=self.card

    def test_only_recognize_in_reward_phase(self):
        self.assertTrue(ce.reward_placeholder(self.card))
        with patch.object(ce,'_banner',return_value=None):
            for n in range(1,7):
                self.assertEqual(runner._card(self.image,n,own=True,reward=True),'')
                self.assertEqual(runner._card(self.image,n,reward=True),'')
                self.assertIs(runner._card(self.image,n,own=True),runner.REMOVE)

    def test_empty_target_is_filled_directly(self):
        key=(4,'grand')
        current={key:runner._card(self.image,4,own=True,reward=True)}
        runner.require_clear(current)
        target='测试卡'+runner.MLB
        self.assertEqual(runner.sequence(current,{key:target}),[(key,'',target)])

    def test_not_gray_or_partial_or_dim(self):
        card=self.card
        self.assertFalse(ce.reward_placeholder(None))
        self.assertFalse(ce.reward_placeholder(card[:-1]))
        self.assertFalse(ce.reward_placeholder(np.full_like(card,95)))
        self.assertFalse(ce.reward_placeholder(card//2))
        for roi in (np.s_[28:58,26:92],np.s_[28:58,94:160],np.s_[7:30,68:120],np.s_[54:82,68:120]):
            broken=card.copy()
            broken[roi]=80
            self.assertFalse(ce.reward_placeholder(broken))

    def test_conflict_and_star_veto(self):
        for name in ('_warning','_star'):
            with patch.object(ce,name,return_value=True):
                self.assertFalse(ce.reward_placeholder(self.card))


class TransferNames(unittest.TestCase):
    def setUp(self):
        self.frame=np.full((720,1280,3),255,dtype=np.uint8)
        self.name='甲〔乙Ⅱ世]'
        self.expected=('甲〔乙Ⅱ世〕','丙')
        self.line=[['装备概念礼装的变更',.99],['现在装备中的从者',.99],[self.name,.64],
                   ['变更后装备的从者',.99],['丙',1.0],['是否进行所装备的概念礼装的变更？',.99]]
        self.scores=[.99,.73,.99,.91,1.,.64]
        self.events=[]
        guard=patch.object(ce,'transfer_dialog',return_value=True)
        guard.start()
        self.addCleanup(guard.stop)

    def matches(self,alt=None):
        details=[[self.name,self.scores],alt or [self.name,self.scores]]
        with patch('lantern.read',side_effect=[self.line,details]) as read:
            result=transfer.matches(self.frame,self.expected,self.events.append)
            if result:
                self.assertEqual(read.call_count,2)
                self.assertTrue(read.call_args.kwargs['details'])
                x,y=read.call_args.args[1]
                self.assertNotEqual(x,y)
            return result

    def test_repeat_verifies_both_names(self):
        self.assertTrue(self.matches())
        self.assertIn('原从者姓名',self.events[-1])
        self.assertNotIn(self.name,self.events[-1])
        self.expected=self.expected[::-1]
        self.line[2],self.line[4]=self.line[4],self.line[2]
        self.assertTrue(self.matches())
        self.assertIn('目标从者姓名',self.events[-1])

    def test_wrong_direction_or_qualifier(self):
        for wrong in [('丙','甲〔乙Ⅱ世〕'),('甲','丙'),('甲〔乙Ⅲ世〕','丙')]:
            self.expected=wrong
            self.assertFalse(self.matches())

    def test_nonbracket_character_low_confidence(self):
        for n in (0,2,3,4):
            scores=self.scores.copy()
            scores[n]=.85
            self.assertFalse(self.matches([self.name,scores]))

    def test_inconsistent_recheck(self):
        self.assertFalse(self.matches(['甲〔乙Ⅲ世〕',self.scores]))
        self.assertFalse(self.matches([self.name,self.scores[:-1]]))
        self.assertFalse(self.matches([self.name,self.scores[:-1]+[.12]]))
        self.line[3][1]=.66
        self.assertFalse(self.matches())

    def test_ambiguous_canonical_name(self):
        self.assertIsNone(transfer.parties({'甲〔乙〕':'1','甲[乙]':'2','丙':'3'},
            ['1','3','2'],(1,'ce'),(2,'grand'),3))
