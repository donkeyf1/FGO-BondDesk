import unittest
from unittest.mock import Mock, patch
import numpy as np
import embers as e
import navigation as nav
import resultvision as rv


def screen(ref, items):
    frame = np.zeros((720,1280,3),np.uint8)
    for key,x,y in items:
        t = ref[key]
        h,w = t.shape[:2]
        frame[y:y+h,x:x+w] = t
    return frame


class Feedback(unittest.TestCase):
    def test_request_full(self):
        items = [('friendEnd',289,589),('friendTitle',447,167),
                 ('friendLimit',445,279),('friendDisabled',815,591)]
        for i in range(len(items)):
            self.assertIsNone(rv.friend_prompt(screen(nav.REF,items[:i]+items[i+1:])))
        for enabled in (True,False):
            a = screen(nav.REF,items)
            self.assertEqual(nav.friend_action(rv.detect_frame(a),enabled)[1],(330,616))

    def test_post_store_read_only(self):
        for results in ([RuntimeError('OCR'),70],[88]*2,[RuntimeError('OCR')]*2):
            dev = Mock()
            with patch.object(e,'wait'),patch.object(e.time,'sleep'),patch.object(e,'capacity',side_effect=results) as read:
                self.assertEqual(e.stored_space(dev,70),results[-1]==70)
                if results[-1]!=70:dev.log.assert_called_once()
                self.assertEqual(read.call_count,len(results))
                dev.run.assert_not_called()

    def test_low_score_capacity(self):
        import lantern
        dev=Mock()
        with patch.object(lantern,'read',side_effect=[
                [('0/70',.957),('70/300',.999)],
                [('0/70',.957)]*4+[('70/300',.999)]*4]):
            self.assertEqual(e.read_space(dev,None),70)
        dev.run.assert_not_called()

    def test_drag(self):
        pts=[e.point(i) for i in range(21)]
        for mode,n in [('all',21),('all',18),('partial',13),('extra',4),('all',1)]:
            dev=Mock()
            dev.cancelled.return_value=False
            marked=set()
            dev.snap.side_effect=lambda:(None,marked.copy(),None)
            def move(shell,cmd,kind,*args):
                if kind=='tap':
                    i=pts.index(args)
                    self.assertNotIn(i,marked)
                    marked.add(i)
                elif args[0]=='UP':
                    last=pts.index(args[1:])
                    marked.update(range(0,last+1,2 if mode=='partial' else 1))
                    if mode=='extra':marked.add(6)
            dev.run.side_effect=move
            with patch.object(e,'red_frame',side_effect=[False,True]),patch.object(e,'grid',return_value=7),patch.object(e,'empty',side_effect=lambda a:not a),patch.object(e,'selected',lambda a,x,y:pts.index((x,y)) in a),patch.object(e,'rarity',return_value=5),patch.object(e.time,'sleep'):
                if mode=='extra':
                    with self.assertRaises(RuntimeError):e.select_batch(dev,lambda a:True,[5]*n)
                    self.assertEqual(dev.run.call_count,3)
                else:
                    self.assertEqual(e.select_batch(dev,lambda a:True,[5]*n),set(range(n)))
                    if mode=='all':self.assertEqual(dev.run.call_count,3 if n>1 else 1)

    def test_sale(self):
        top = ('prompt',565,29)
        items = [top,('qpCap',486,176),('qpLoss',482,252),('receipt',300,538),
                 ('qpEnhance',558,539),('qpYes',879,537)]
        for i in range(len(items)):
            self.assertFalse(e.qp_limit(screen(e.T,items[:i]+items[i+1:])))
        cap = screen(e.T,items)
        for high in (True,False):
            sold = screen(e.T,[top,('receipt',587,606),
                               ('soldHigh',524,160) if high else ('sold',526,216)])
            end = np.zeros_like(sold)
            dev = Mock()
            dev.cancelled.return_value = False
            frames = [cap]*3+[sold]*2 if high else [sold]*3
            dev.snap.side_effect = [(None,a,None) for a in frames+[end]]
            with patch.object(e.time,'sleep'),patch.object(e,'sell',lambda a:a is end),patch.object(e,'empty',return_value=True):
                self.assertIs(e.sell_receipt(dev),end)
            self.assertEqual([c.args[-2:] for c in dev.run.call_args_list],
                             ([(925,559)] if high else [])+[(640,629)])
