"""Offline CE list replay. No live input."""
from unittest import TestCase
from unittest.mock import Mock,patch
from types import SimpleNamespace as NS
import numpy as np
import runner,filters,cevision as ce,cardlayout


def page(i,thumb=None,kind='ce'):
    a=np.zeros((720,1280,3),np.uint8)
    for x in (1056,1187):a[280:325,x:x+21]=(210,164,39)
    a[389:697,100:1200]=i*58
    a[180:310,1236:1243]=220
    if thumb:a[thumb:thumb+110,1235:1245]=235
    return i,a,kind


class Paging(TestCase):
    def setUp(self):
        self.dev=NS(log=Mock(),act=Mock(),cancelled=lambda:False,ce_session={'bond':{'ce':True,'reward':True}})
        self.enterContext(patch.object(filters,'button',return_value=True))
        self.enterContext(patch.object(cardlayout,'size',return_value='中'))
        self.enterContext(patch.object(runner,'check_preview'))
        self.choice=self.enterContext(patch.object(ce,'first_choice',side_effect=lambda a,n,m:dict(x=165,y=426) if a[500,175,0]==174 else None))

    def test_third_row_without_thumb_and_same_thumb(self):
        for thumb in (None,370):
            for kind in ('reward','ce'):
                for transfer in (False,True):
                    self.dev.act.reset_mock()
                    self.dev.act.side_effect=[page(i,thumb,kind) for i in (1,2,3)]
                    final,found=runner.find_card(self.dev,page(1,thumb,kind),'','目标',moving=transfer)
                    self.assertEqual(final[0],3)
                    self.assertEqual(found['x'],165)
                    self.assertEqual(self.dev.act.call_count,3)
                    self.assertTrue(all(c.args[1]==(598,588) and c.kwargs['drag'] for c in self.dev.act.call_args_list))
                    self.assertEqual(self.choice.call_args.args[2],'transfer' if transfer else 'available')

    def test_backwards_and_bottom(self):
        self.assertEqual(runner._ce_thumb(page(1,582)[1]),(582,691))
        self.dev.act.side_effect=[page(3,420)]
        final,found=runner.find_card(self.dev,page(1,582),'目标','')
        self.assertEqual(self.dev.act.call_args.args[1],(598,433))
        self.assertTrue(found)
        self.assertEqual(self.choice.call_args.args[2],'current')

    def test_unrecognized_remove_button_on_next_page(self):
        after=page(4,490)
        self.dev.act.side_effect=[page(3,490),after,'home']
        def hit(a):return dict(x=165,y=424,remove_y=499) if a[500,175,0]==174 else None
        with patch.object(ce,'remove_button',side_effect=hit),patch.object(ce,'preview_ce',return_value=dict(recognized=True,empty=True)):
            self.assertEqual(runner.remove_original(self.dev,page(1,370),False),'home')
        self.assertEqual([c.args[1] for c in self.dev.act.call_args_list],[(598,588),(165,499),(1129,302)])

    def test_stationary_both_directions_and_no_wrong_click(self):
        self.dev.act.return_value=page(1)
        with self.assertRaisesRegex(RuntimeError,'翻页后未找到'):
            runner.find_card(self.dev,page(1),'','目标')
        self.assertEqual(self.dev.act.call_count,4)
        self.assertIn('未命中，扫描 5 次',self.dev.log.call_args.args[0])
        self.assertTrue(all(c.kwargs['drag'] for c in self.dev.act.call_args_list))

    def test_page_changed(self):
        self.dev.act.return_value=page(3,kind='sv')
        with self.assertRaisesRegex(RuntimeError,'界面发生变化'):
            runner.find_card(self.dev,page(1),'','目标')


class FilterOnce(TestCase):
    def test_enabled_unchecked_and_session_lifetime(self):
        for already in (True,False):
            state={}
            dev=NS(ce_session=state,log=Mock())
            menu=Mock(active=True,a='top')
            menu.scroll.side_effect=lambda v:setattr(menu,'a','on' if already else 'off')
            menu.tap.side_effect=lambda pt:setattr(menu,'a','on')
            menu.apply.side_effect=lambda flag,test: 'result' if flag and test(menu.a) else self.fail()
            with patch.object(filters,'Menu',return_value=menu) as create, \
                 patch.object(filters,'_bond_bottom',side_effect=lambda a:a!='top'), \
                 patch.object(filters,'bond_box',side_effect=lambda a:((248,216),a=='on')):
                reward,normal=page(1,kind='reward'),page(1)
                self.assertEqual(filters.equips(dev,reward),'result')
                with patch.object(filters,'button',return_value=True):
                    self.assertIs(filters.equips(NS(ce_session=state),reward),reward)
                create.assert_called_once()
                menu.scroll.assert_called_once_with(False)
                if already:menu.tap.assert_not_called()
                else:menu.tap.assert_called_once_with((248,216))
                with patch.object(filters,'button',return_value=True):
                    self.assertIs(filters.equips(dev,normal),normal)
                    self.assertIs(filters.equips(dev,reward),reward)
                    create.assert_called_once()
                with patch.object(filters,'button',return_value=False):
                    menu.a='off'
                    self.assertEqual(filters.equips(dev,normal),'result')
                    self.assertEqual(create.call_count,2)
                filters.forget_equips(dev)
                filters.equips(dev,normal)
                self.assertEqual(create.call_count,3)
                filters.equips(NS(ce_session={},log=Mock()),normal)
                self.assertEqual(create.call_count,4)

    def test_normal_then_reward_skips_filter_unless_missing_after_scan(self):
        for found in (True,False):
            state={'bond':{'ce':True}}
            dev=NS(ce_session=state,log=Mock(),cancelled=lambda:False)
            reward=page(1,kind='reward')
            menu=Mock(active=True,a='on')
            menu.apply.return_value=reward
            hit={'x':200,'y':430}
            with patch.object(filters,'Menu',return_value=menu) as create, \
                 patch.object(filters,'button',return_value=True), \
                 patch.object(filters,'_bond_bottom',return_value=True), \
                 patch.object(filters,'bond_box',return_value=((248,216),True)), \
                 patch.object(runner,'_scan_cards',side_effect=[(reward,hit if found else None),(reward,hit)]) as scan:
                self.assertEqual(runner.find_card(dev,reward,'','目标')[1],hit)
                self.assertEqual(scan.call_count,1 if found else 2)
                self.assertEqual(create.call_count,0 if found else 1)
                self.assertEqual(filters.equips(dev,page(2))[2],'ce')
                self.assertEqual(create.call_count,0 if found else 1)
                if not found:self.assertIsNone(filters.recheck_inherited(dev,reward))

    def test_never_cache_unconfirmed_selection(self):
        dev=NS(ce_session={},log=Mock())
        menu=Mock(active=False)
        with patch.object(filters,'Menu',return_value=menu),patch.object(filters,'_bond_bottom',return_value=True), \
             patch.object(filters,'bond_box',return_value=((248,216),False)),self.assertRaises(RuntimeError):
            filters.equips(dev,page(1))
        self.assertEqual(dev.ce_session,{})
        menu.tap.assert_called_once()
        menu.apply.assert_not_called()
