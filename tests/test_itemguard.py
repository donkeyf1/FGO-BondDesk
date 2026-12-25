"""离线出击检查。使用人工帧和虚拟时钟，不打开游戏或 BBC。"""
from unittest import TestCase
from unittest.mock import patch

import numpy as np

import engine
import navigation


def screen(icon, state, zero=None):
    image = np.zeros((720,1280,3), np.uint8)
    image[650:676,760:796] = icon
    if state == 'off':
        image[657:701,862:906] = navigation.REF['off']
    elif state == 'on':
        image[657:701,862:906] = (0,115,230)
    if zero is not None:
        x,y,bits = engine._ZERO_MARKS[zero]
        glyph = np.unpackbits(np.frombuffer(bytes.fromhex(bits), np.uint8))[:18*33].reshape(18,33)
        image[y:y+18,x:x+33] = 255*glyph[:,:,None]
    return image


class Sequence:
    def __init__(self, frames, capture=.16):
        self.frames=frames
        self.capture=capture
        self.count=0
        self.clock=0.
        self.guarded=False
        self.logs=[]

    def monotonic(self):
        return self.clock

    def sleep(self, dt):
        self.clock+=dt

    def log(self, message):
        self.logs.append(message)

    def snap(self):
        self.clock+=self.capture
        frame=self.frames[min(self.count,len(self.frames)-1)]
        self.count+=1
        return None,frame,'confirm' if frame is not None else 'unexpected'

    def guard(self):
        self.guarded=True


class ItemGuard(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.zero=screen(30,'on',0)
        cls.other_zero=screen(210,'on',1)
        cls.off=screen(210,'off')
        cls.active=screen(210,'on')
        cls.fade=screen(100,'unknown')

    def verify(self, frames, *, allow=False, capture=.16, error='', mismatch=False):
        dev=Sequence(frames,capture)
        team=dict(allow_items=allow, support=2, target_ids=['expected'])
        with patch.object(engine,'time',dev), patch.object(engine.device,'roster',
                return_value=['changed' if mismatch else 'expected']):
            if error:
                with self.assertRaisesRegex(RuntimeError,error):
                    engine.verify_launch(dev,team)
                self.assertFalse(dev.guarded)
            else:
                engine.verify_launch(dev,team)
                self.assertTrue(dev.guarded)
        return dev

    def test_zero_guard(self):
        for image in (self.zero, self.other_zero):
            self.assertTrue(engine.empty_item(image))
            leading=image.copy()
            leading[682:692,814:816]=255
            self.assertFalse(engine.empty_item(leading))
            self.verify([leading],error='未核实为零')
        self.verify([self.active],error='未核实为零')

    def test_stable_single_observation(self):
        for image in (self.zero, self.off):
            for latency in (.005,.16,.52):
                dev=self.verify([image],capture=latency)
                self.assertGreaterEqual(dev.clock-latency,5)
                self.assertLessEqual(dev.clock-latency,5.75)

    def test_two_stable_items(self):
        for other in (self.other_zero,self.off):
            dev=self.verify([self.zero]*3+[self.fade,other,other])
            self.assertEqual(dev.count,6)
            self.assertLess(dev.clock,5)

    def test_transitional_frame_must_not_count(self):
        for frames in ([self.zero,self.off,self.active],
                       [self.zero]*4+[self.fade,self.off,self.active],
                       [self.zero]*14+[self.fade]*4+[self.active],
                       [self.fade]*14+[self.zero,self.zero,self.active]):
            self.verify(frames,error='未核实为零')
        self.verify([self.fade],error='未能稳定核实')
        self.verify([self.zero,self.off]*24,error='未能稳定核实')

    def test_slow_or_incomplete_samples(self):
        self.verify([self.zero,self.zero,self.active],capture=2.6,error='未核实为零')
        self.verify([self.zero],capture=2.6,error='未能稳定核实')

    def test_opt_in_still_checks_page_and_roster(self):
        self.assertEqual(self.verify([self.active],allow=True).count,1)
        self.verify([self.active],allow=1,error='未核实为零')
        self.verify([self.active],allow=True,mismatch=True,error='队伍发生变化')
        self.verify([None],allow=True,error='已离开队伍确认页')
