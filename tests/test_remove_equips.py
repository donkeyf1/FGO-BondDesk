"""In-memory checks for conflict removal. No device connections."""
from unittest import TestCase
from unittest.mock import patch, Mock
import cv2
import numpy as np
import cevision as ce
import runner as r


def page(buttons=()):
    a=np.zeros((720,1280,3),np.uint8)
    for x in (1056,1187):
        a[280:325,x:x+21]=(210,164,39)
    for x,y in buttons:
        a[y-13:y+14,x-50:x+50]=220
        a[y-11:y+12,x-22:x+22][ce._REMOVE_TEXT!=0]=30
    return cv2.imencode('.png',a)[1].tobytes(),a,'ce'


class RemoveTests(TestCase):
    def test_every_warning_first_including_same_target_and_flashing_duplicate(self):
        a,b,c,d,e=(4,'ce'),(5,'grand'),(5,'ce'),(6,'grand'),(6,'ce')
        old={a:'A',b:r.Conflict('A'),c:r.Conflict('B'),d:'B',e:r.REMOVE}
        new={a:'A',b:'C',c:'D',d:'E',e:''}
        seq=r.sequence(old,new)
        self.assertEqual([k for k,x,y in seq[:5]],list(old))
        self.assertTrue(all(y=='' for k,x,y in seq[:5]))
        self.assertTrue(all(isinstance(x,r.Conflict) for k,x,y in seq[:4]))
        for k,x,y in seq:
            self.assertEqual(x,old[k])
            old[k]=y
        self.assertEqual(old,new)
        r.require_clear(old)

    def test_unknown_or_not_maxed_is_never_an_empty_or_target_card(self):
        for info in [dict(recognized=False),dict(recognized=True,empty=False,name='A',mlb=None)]:
            self.assertIs(r.owned_value(info),r.REMOVE)
            self.assertIsNone(r.read_card(info))
        self.assertEqual(r.owned_value(dict(recognized=True,empty=True)),'')
        with self.assertRaises(RuntimeError):r.require_clear({(4,'ce'):r.REMOVE})
        with self.assertRaises(RuntimeError):r.sequence({(4,'ce'):''},{(4,'ce'):r.REMOVE})
        self.assertEqual(r.sequence({(4,'ce'):r.REMOVE},{(4,'ce'):'A'}),
                         [((4,'ce'),r.REMOVE,''),((4,'ce'),'','A')])

    def test_only_unique_white_remove_button(self):
        self.assertIsNone(ce.remove_button(page()[1]))
        self.assertIsNone(ce.remove_button(page([(158,642),(438,642)])[1]))
        data,a,_=page([(438,642)])
        self.assertEqual(ce.first_choice(data,'','remove')['x'],438)
        a[280:325]=0
        self.assertIsNone(ce.remove_button(a))

    def test_requires_empty_preview_and_button_disappearance(self):
        p=page([(158,642)])
        dev=Mock()
        with self.assertRaises(RuntimeError):r.remove_original(dev,page(),True)
        dev.act.assert_not_called()
        for after,empty in [(p,True),(page(),False)]:
            dev.reset_mock()
            dev.act.return_value=after
            with patch.object(ce,'preview_ce',return_value=dict(recognized=True,empty=empty)):
                with self.assertRaisesRegex(RuntimeError,'预览为空'):r.remove_original(dev,p,True)
            self.assertEqual(dev.act.call_count,1)
        dev.reset_mock()
        dev.act.side_effect=[page(),'dialog']
        with patch.object(ce,'preview_ce',return_value=dict(recognized=True,empty=True)):
            self.assertEqual(r.choose_card(dev,p,r.REMOVE,'',True),'dialog')
        self.assertEqual([s.args[1] for s in dev.act.call_args_list],[(158,642),(1129,302)])
        self.assertEqual(dev.act.call_args_list[0].kwargs['card'],('','remove'))

    def test_never_changes_support_bond_or_missing_grand_slot(self):
        dev=Mock(support=1)
        for key in [(1,'ce'),(1,'grand'),(2,'bond'),(3,'grand'),(7,'ce')]:
            with self.assertRaises(RuntimeError):r.change_card(dev,None,key,r.REMOVE,'',[],{1,2})
        dev.act.assert_not_called()

    def test_first_slot_gets_card_back_even_if_second_warning_disappears(self):
        first,second=(1,'ce'),(2,'ce')
        a,b='A'+r.MLB,'B'+r.MLB
        initial={first:r.Conflict(a),second:r.Conflict(a)}
        target={first:a,second:b}
        actions=r.sequence(initial,target)
        self.assertEqual([key for key,old,new in actions[:2]],[first,second])
        self.assertEqual([new for key,old,new in actions[:2]],['',''])
        self.assertEqual(actions[2:],[(first,'',a),(second,'',b)])
        # Only slot 1 still had a visible warning when we took the initial snapshot.
        self.assertEqual(r.sequence({first:r.Conflict(a),second:a},target),actions)
        ids=['1','2','@support','4','5','6']
        state=[initial[first],initial[second]]
        dev=Mock(support=3,own_only=True)
        home=(None,None,'edit')
        selected=[]
        def act(frame,point,expect,**kw):
            selected.append(r.CENTERS.index(point[0]))
            return None,None,'ce'
        dev.act.side_effect=act
        def choose(device,page,old,new,crowned):
            n=selected[-1]
            if len(selected)==2:
                self.assertEqual(n,1)
                self.assertIs(type(state[n]),str)
                self.assertIsInstance(old,r.Conflict)
            state[n]=new
            if len(selected)==1:state[1]=a
            return home
        def card(_,n,**kw):return state[n-1]
        def inspect(_,n):
            value=state[n-1]
            return dict(recognized=True,empty=not value,mlb=True,name=value.removesuffix(r.MLB))
        with patch.object(r,'roster',return_value=ids),patch.object(r,'_crowns',return_value=set()), \
             patch.object(r,'_card',side_effect=card),patch.object(r,'choose_card',side_effect=choose), \
             patch.object(ce,'inspect_ce',side_effect=inspect):
            for key,old,new in actions:
                r.change_card(dev,home,key,old,new,ids,set())
            self.assertEqual(state,[a,b])
            self.assertEqual(selected,[0,1,0,1])
            # If the game emptied slot 2 by itself, do not open the list or remove anything else.
            state[1]=''
            r.change_card(dev,home,second,r.Conflict(a),'',ids,set())
            self.assertEqual(selected,[0,1,0,1])
