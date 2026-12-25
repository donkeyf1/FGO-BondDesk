import unittest
from unittest.mock import patch
from types import SimpleNamespace

import numpy as np
import runner as r


class BondEmblemTests(unittest.TestCase):
    def scene(self,kind='',slot=1,bg=90):
        a=np.full((720,1280,3),bg,np.uint8)
        x=r.ce._SLOTS[slot-1]
        if kind=='blue':
            a[441:465,x+7:x+29]=r.filters.REF['emblem']
        if kind=='sword':
            sword=r.filters.REF['emblem_sword']
            m=sword.any(axis=2)
            a[440:469,x+4:x+34][m]=sword[m]
        return a

    def test_both_badges_over_light_and_dark_cards(self):
        for bg in (5,245):
            for kind in ('blue','sword'):
                for slot in range(1,7):
                    a=self.scene(kind,slot,bg)
                    self.assertTrue(r._bond_phase(a,{slot}))
                    self.assertFalse(r._bond_phase(a,set(range(1,7))-{slot}))

    def test_color_alone_and_partial_badge_rejected(self):
        a=self.scene('sword')
        a[440:460,44:74]=[5,110,230]
        self.assertFalse(r._bond_phase(a,{1}))
        a[:]=[10,123,235]
        self.assertFalse(r._bond_phase(a,{1}))

    def test_phase_order_and_single_flash(self):
        for kind in ('blue','sword'):
            ce,marker,grand=[(None,self.scene(k),'confirm') for k in ('',kind,'')]
            frames=[(t,f,r._bond_phase(f[1],{1})) for t,f in
                    [(0,ce),(.5,ce),(2,marker),(2.5,marker),(4,grand),(4.5,grand)]]
            groups=r._phase_groups(frames,{1})
            self.assertIs(groups['ce'][1],ce)
            self.assertIs(groups['grand'][1],grand)
            self.assertFalse(r._phase_groups(frames[:3]+frames[4:],{1}))

    def test_missing_badge_reports_counts_without_guessing(self):
        frame=(None,self.scene('sword',2),'confirm')
        logs=[]
        dev=SimpleNamespace(support=2,own_only=True,peek=lambda:frame,
                            cancelled=lambda:False,log=logs.append)
        clock=SimpleNamespace(monotonic=iter([0,1,26]).__next__,sleep=lambda _:None)
        with patch.object(r,'time',clock),patch.object(r,'_crowns',return_value={1,2}), \
                patch.object(r.vision,'_support',return_value=2):
            with self.assertRaisesRegex(RuntimeError,'未识别到冠位牵绊徽章'):
                r.read_cards(dev,frame,[],[{}]*6)
        self.assertIn('采样 2 帧，牵绊徽章 0 帧',logs[-1])
