"""Inventory decisions, screen gates and shared per-trigger limits. No device I/O."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from contextlib import ExitStack
import numpy as np
import embers as e
import bbc_embers as native
import ember_filter
import bridge
import lantern
import navigation
import overflow


def options(**kw):
    return dict(dict(mode='sell',stars=[5],limit=63,authorized=True),**kw)


class Inventory(unittest.TestCase):
    def test_all_sizes_for_inventory_and_lantern(self):
        import cardlayout
        for first in ('大','中','小'):
            for single in [True,False]:
                def frame(size):
                    a=np.zeros((720,1280,3),np.uint8)
                    tpl=cardlayout.icons()[size]
                    h,w=tpl.shape[:2]
                    a[650:650+h,6:6+w]=tpl
                    return a
                dev=Mock()
                dev.cancelled.return_value=False
                state=[first]
                dev.snap.side_effect=lambda:(None,frame(state[0]),None)
                def tap(*args):
                    self.assertEqual(args[-2:],(30,670))
                    state[0]=cardlayout.NEXT[state[0]]
                dev.run.side_effect=tap
                with patch.object(e,'empty',return_value=not single),patch('time.sleep'):
                    e.layout(dev,lambda a:True,lantern_list=single)
                self.assertEqual(state[0],'小')
                self.assertEqual(dev.run.call_count,{'大':2,'中':1,'小':0}[first])

    def test_after_inventory_loading_can_land_directly_on_quest_list(self):
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.side_effect=[(None,'loading',None),(None,'list',None),(None,'list',None)]
        with patch.object(navigation,'targets'),patch.object(navigation.apguard,'panel',return_value=None),patch.object(navigation,'_check_capacity'),patch.object(navigation,'assist_page',return_value=False),patch.object(navigation,'_action',side_effect=[None,('上次执行的关卡',(444,215)),('上次执行的关卡',(444,215))]),patch.object(navigation,'checked_card',return_value=(None,(444,215))) as check,patch('time.sleep'):
            navigation.back_to_team(dev,{}, {}, {},stop_at_list=True)
            check.assert_called_once()
            with self.assertRaisesRegex(RuntimeError,'缺少从本段'):
                navigation.back_to_team(dev,{}, {}, {})
            dev.run.assert_not_called()

    def test_policy(self):
        self.assertEqual(e.policy(None)['mode'],'stop')
        self.assertFalse(e.policy(None)['authorized'])
        for x in [dict(stars=[]),dict(stars=[3]),dict(stars=[4,4]),dict(stars=[True]),dict(stars=['4']),
                  dict(stars=[4,5,5]),dict(mode='auto'),dict(mode='both',authorized=False),
                  dict(authorized=False),dict(authorized=1),dict(limit=1),dict(limit=False),dict(extra=1)]:
            with self.subTest(x=x),self.assertRaises(RuntimeError):
                e.policy(options(**x))
        self.assertEqual(e.policy(options(mode='both',limit=0,stars=[4,5]))['limit'],0)
        self.assertEqual(e.policy(options(mode='store',authorized=False,limit=105))['limit'],105)

    def test_wrong_star_or_unapproved_cannot_select(self):
        dev=Mock()
        for opts,expected in [(options(stars=[4]),[5]),(options(),[4]),(options(authorized=False),[5]),
                               (options(mode='store'),[5]),(options(),[]),(options(),[5]*22)]:
            with self.assertRaises(RuntimeError):e.sell_batch(dev,opts,expected)
        self.assertFalse(dev.mock_calls)

    def test_nonempty_rare_prism_aborts(self):
        dev=Mock()
        with patch.object(e,'select_batch'),patch.object(e,'near',return_value=False),self.assertRaises(RuntimeError):
            e.sell_batch(dev,options(),[5])
        dev.run.assert_not_called()

    def test_preview_checks_every_thumbnail_and_remaining_grid(self):
        frame=np.zeros((720,1280,3),np.uint8)
        with patch.object(e,'near',return_value=True),patch.object(e,'rarity',return_value=5):
            self.assertTrue(e.preview(frame,[5]*12))
            self.assertFalse(e.preview(frame,[5,4]))
            self.assertFalse(e.preview(frame,[]))
            frame[341:382,1006:1053]=255
            self.assertFalse(e.preview(frame,[5]*12))
        self.assertFalse(e.preview(frame,[5]))

    def test_confirm_grid_bright_experience_stars(self):
        a=np.zeros((720,1280,3),np.uint8)
        for y,star,rank in [(137,'tinyExpFive',5),(244,'tinyExpFiveRow',5),(137,'tinyFourExp',4)]:
            a.fill(0)
            x=231
            for key,u,v in [('tinyGold',x-13,y+37),(star,x if rank==4 else x-6,y+23)]:
                t=e.T[key]
                a[v:v+len(t),u:u+len(t[0])]=t
            with patch.object(e,'portrait',return_value=rank):
                self.assertEqual(e.rarity(a,x,y,True),rank)
            with patch.object(e,'portrait',return_value=9-rank):
                self.assertEqual(e.rarity(a,x,y,True),0)
            a[y+37:]=0
            with patch.object(e,'portrait',return_value=rank):
                self.assertEqual(e.rarity(a,x,y,True),0)

    def test_rechecks_and_stops_if_page_changes(self):
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.side_effect=[(None,True,None),(None,False,None)]
        with self.assertRaises(RuntimeError):e.click(dev,bool,7,8,'preview')
        dev.run.assert_not_called()

    def test_capacities_checked(self):
        for pair in [[(0,3),(3,300)],[(1,3),(3,300)],[(0,3),(1,300)],[(0,300),(300,200)]]:
            with patch.object(e,'ratios',return_value=pair):
                if pair[0]==(0,3) and pair[1]==(3,300):self.assertEqual(e.capacity(None),3)
                else:
                    with self.assertRaises(RuntimeError):e.capacity(None)

    def test_joint_filter_preserves_card_order_and_combined_limit(self):
        for kind in ('sell','store'):
            with ExitStack() as stack:
                def mock(obj,name,value):return stack.enter_context(patch.object(obj,name,return_value=value))
                mock(e,'layout',7)
                mock(e,'capacity',21)
                mock(e,'wait',object())
                mock(e,'near',False)
                choose=mock(ember_filter,'apply',None)
                mock(ember_filter,'reset',None)
                mock(e,'cards',[5,4,5,4,5])
                mock(e,'sell_receipt',None)
                sell=mock(e,'sell_batch',None)
                archive=mock(e,'archive_batch',None)
                self.assertEqual(e.clean_list(Mock(),kind,options(mode=kind,stars=[5,4]),4),(4,False))
                self.assertEqual(choose.call_count,1)
                self.assertEqual(choose.call_args.args[2],[4,5])
                self.assertEqual(sell.call_args.args[2] if kind=='sell' else archive.call_args.args[1],[5,4,5,4])

    def test_success_receipt_unreadable_space_ends_cleanup_without_sale(self):
        with ExitStack() as stack:
            def mock(obj,name,value):return stack.enter_context(patch.object(obj,name,return_value=value))
            mock(e,'layout',7)
            mock(e,'wait',object())
            mock(e,'capacity',18)
            mock(e,'near',False)
            mock(e,'cards',[5]*18)
            mock(ember_filter,'apply',None)
            reset=mock(ember_filter,'reset',None)
            archive=mock(e,'archive_batch',False)
            self.assertEqual(e.clean_list(Mock(),'store',options(mode='both',stars=[5,4]),105),(18,False))
            archive.assert_called_once()
            reset.assert_called_once()

    def test_empty_four_never_promotes_itself_to_five(self):
        with ExitStack() as stack:
            def mock(obj,name,value):return stack.enter_context(patch.object(obj,name,return_value=value))
            mock(e,'layout',7)
            mock(e,'wait',object())
            mock(e,'near',True)
            choose=mock(ember_filter,'apply',None)
            mock(ember_filter,'reset',None)
            sell=mock(e,'sell_batch',None)
            self.assertEqual(e.clean_list(Mock(),'sell',options(stars=[4]),63),(0,False))
            self.assertEqual(choose.call_args.args[2],[4])
            sell.assert_not_called()

    def test_storage_then_sale_share_limit_only_when_full(self):
        for full,limits in [(True,[63,23]),(False,[63])]:
            dev=Mock()
            dev.cancelled.return_value=False
            dev.snap.return_value=(None,None,None)
            with ExitStack() as stack:
                def mock(obj,name,**kw):return stack.enter_context(patch.object(obj,name,**kw))
                mock(bridge,'state',return_value={'device_running':False})
                mock(overflow,'dismiss')
                mock(lantern,'to_list')
                mock(lantern,'ispage',return_value=True)
                mock(navigation,'last_quest',return_value=(300,200))
                verify=mock(navigation,'checked_card')
                mock(e.time,'sleep')
                mock(e,'branch')
                mock(e,'leave')
                clean=mock(e,'clean_list',side_effect=[(40,full),(23,False)])
                e.handle(dev,dict(quest={},_embers=options(mode='both')),{}, {})
                self.assertEqual([c.args[-1] for c in clean.call_args_list],limits)
                self.assertEqual(verify.call_count,len(limits)+1)


    def test_training_result_tap_and_page_transition(self):
        import training as t
        frame=np.zeros((720,1280,3),np.uint8)
        flash=frame.copy()
        flash[635:709]=255
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.return_value=(None,flash)
        with patch.object(t,'popup',return_value=False) as popup, patch.object(t,'chosen',return_value=False), patch.object(lantern,'read') as read:
            read.return_value=[('请点击游戏界面',.99),('强化结果',.99)]
            self.assertTrue(t.dismiss_result(dev,frame))
            dev.run.assert_called_once_with('shell','input','tap',642,663)
            dev.run.reset_mock()
            flash[416:530]=255
            self.assertFalse(t.dismiss_result(dev,frame))
            dev.snap.return_value=(None,frame)
            read.return_value=[('请点击游戏界面',.99),('其他',.99)]
            self.assertFalse(t.dismiss_result(dev,frame))
            read.return_value=[('确定',.99),('',0)]
            popup.return_value=True
            self.assertFalse(t.dismiss_result(dev,frame))
            dev.run.assert_not_called()
            popup.return_value=False
            self.assertTrue(t.dismiss_result(dev,frame))

    def test_cleanup_session_reuses_only_confirmed_results(self):
        import training
        opts=options(mode='both')
        t=dict(id=1,level=120,name='甲')
        u=dict(id=2,level=80,name='乙')
        b=dict(quest={},_embers=opts,_training=[t,u])
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.return_value=(None,None,None)
        with ExitStack() as stack:
            def mock(obj,name,**kw):return stack.enter_context(patch.object(obj,name,**kw))
            mock(bridge,'state',return_value={'device_running':False})
            mock(overflow,'dismiss')
            mock(lantern,'to_list')
            mock(lantern,'ispage',return_value=True)
            mock(navigation,'last_quest',return_value=(300,200))
            mock(navigation,'checked_card')
            mock(e.time,'sleep')
            mock(e,'branch')
            mock(e,'leave')
            def feed(d,t,stars,remaining,preview_only):
                if t['id']==1:
                    self.assertTrue(training.remember_level(d,t,('90/90',.98)))
                    return 10
                return 0
            train=mock(training,'one',side_effect=feed)
            clean=mock(e,'clean_list',side_effect=[(30,True),(23,False),(63,False),(63,False),(53,True),(63,False)])
            e.handle(dev,b,{}, {})
            e.handle(dev,b,{}, {})
            self.assertEqual([c.args[1] for c in train.call_args_list],[t,u,u])
            self.assertTrue(training.remember_level(dev,u,('80/90',.96)))
            e.handle(dev,b,{}, {})
            self.assertEqual(train.call_count,3)
            opts['authorized']=False
            with self.assertRaises(RuntimeError):e.handle(dev,b,{}, {})
            opts['authorized']=True
            fresh=Mock()
            fresh.cancelled.return_value=False
            fresh.snap.return_value=(None,None,None)
            e.handle(fresh,b,{}, {})
            e.handle(fresh,b,{}, {})
            self.assertEqual([c.args[1] for c in train.call_args_list],[t,u,u,t,u,u])
            self.assertEqual([(c.args[1],c.args[-1]) for c in clean.call_args_list],
                [('store',53),('sell',23),('sell',63),('sell',63),('store',53),('sell',63)])

    def test_uncertain_training_does_not_skip_next_visit(self):
        import training
        d=Mock()
        t=dict(id=4,level=90,name='甲')
        for value in [('89/90',.99),('99/90',1),('90/90',.55),('0/0',1),('90',1)]:
            self.assertFalse(training.remember_level(d,t,value))
        self.assertFalse(e.completed_targets(d))


class NativeDelegation(unittest.TestCase):
    """只模拟 BBC 的响应，意外调用手帐选卡或提交路径应立即失败。"""
    compat = dict(bbcVersion='3.96', emberNative=1)

    def setUp(self):
        self.dev = self.device()
        self.request = self.enterContext(patch.object(bridge, '_request', side_effect=AssertionError('意外 BBC 请求')))
        self.clock = self.enterContext(patch.object(native, 'time'))
        self.clock.monotonic.return_value = 1
        self.verify = Mock()
        self.targets = [dict(id=100100, level=90, name='甲'), dict(id=100500, level=80, name='乙')]
        for method in ('embers.sell_batch', 'embers.archive_batch', 'training.one'):
            self.enterContext(patch(method, side_effect=AssertionError(method)))

    @staticmethod
    def device():
        return SimpleNamespace(cancelled=Mock(return_value=False), guard=Mock(return_value={'server':'CH'}),
                               bbc_active=False, snap=Mock(), log=Mock())

    @staticmethod
    def opts(**changes):
        if changes.get('mode')=='both':changes.setdefault('storeStars',[4,5])
        if changes.get('mode','sell') in ('sell','both'):changes.setdefault('qpOverflow',False)
        return options(nativeBBC=True, **dict({'limit':0, 'stars':[4]}, **changes))

    def commands(self):
        return [call.args[0] for call in self.request.call_args_list]

    def test_policy_requires_explicit_native_scope_and_consent(self):
        for mode, ranges in [('sell', [[3], [4], [4,5]]), ('both', [[3], [4], [4,5]]),
                             ('store', [[5], [4,5]]), ('train', [[4,5]])]:
            for stars in ranges:
                opts=self.opts(mode=mode, stars=stars, authorized=mode in ('sell','both'))
                if mode=='train':
                    opts['trainAuthorized']=True
                saved=e.policy(opts)
                self.assertEqual(saved,opts)
                self.assertIsNot(saved['stars'],stars)
        for change in [dict(authorized=False),dict(mode='both',authorized=False),dict(authorized=1),
                       dict(mode='train',stars=[4,5]),dict(mode='store',stars=[4]),dict(stars=[5]),
                       dict(stars=[4.0]),dict(stars=[4,4]),dict(stars=[5,4]),dict(mode='stop'),
                       dict(stars=[3,4]),dict(qpOverflow=1),dict(mode='store',stars=[5],qpOverflow=False),
                       dict(storeStars=[5]),dict(mode='both',storeStars=[4]),dict(limit=63),dict(limit=False),dict(trainAuthorized=1),dict(extra=True)]:
            with self.subTest(change=change),self.assertRaises(RuntimeError):
                e.policy(self.opts(**change))
        for mode in ['sell','both']:
            opts=self.opts(mode=mode)
            del opts['qpOverflow']
            with self.assertRaisesRegex(RuntimeError,'QP'):e.policy(opts)
        opts=self.opts(mode='both')
        del opts['storeStars']
        with self.assertRaisesRegex(RuntimeError,'保管室'):e.policy(opts)
        for opts,targets in [(self.opts(),self.targets),(self.opts(trainAuthorized=True),[])]:
            with self.assertRaisesRegex(RuntimeError,'授权'):
                native.process(self.dev,opts,targets,self.verify)
        self.request.assert_not_called()

    def test_legacy_consent_never_delegates_or_broadens(self):
        for stars,limit in [([5],63),([4],0),([4,5],105)]:
            opts=options(stars=stars,limit=limit)
            self.assertEqual(e.policy(opts),opts)
            with self.assertRaises(RuntimeError):
                native.process(self.dev,opts,[],self.verify)
            for bad in [dict(opts,nativeSale=True),dict(opts,nativeBBC=1)]:
                with self.assertRaises(RuntimeError):e.policy(bad)
        self.request.assert_not_called()

    def test_training_budget_is_opt_in_and_fails_closed_with_old_companion(self):
        for value in [False,True,-1,100000,3.5,'3',None]:
            with self.subTest(value=value),self.assertRaises(RuntimeError):
                e.policy(self.opts(trainAuthorized=True,trainLimit=value))
        with self.assertRaises(RuntimeError):e.policy(self.opts(trainLimit=40))
        for value in [0,1,99999]:
            self.assertEqual(e.policy(self.opts(trainAuthorized=True,trainLimit=value))['trainLimit'],value)
        self.request.side_effect=None
        self.request.return_value=self.compat
        with self.assertRaisesRegex(RuntimeError,'不支持强化限额'):
            native.run(self.dev,'train',[4,5],self.targets,train_limit=19)
        self.assertEqual(self.commands(),['bond_compat'])
        with self.assertRaises(RuntimeError):
            native.run(self.dev,'sell',[4],train_limit=19)

    def test_training_budget_is_shared_then_resets_without_limiting_sale(self):
        opts=self.opts(mode='both',trainAuthorized=True,trainLimit=23)
        runs=[]
        def reply(op,args=None):
            if op=='bond_compat':return dict(self.compat,emberTrainLimit=1)
            self.assertEqual(op,'bond_ember_start')
            kind=args['kind']
            if kind=='train':
                runs.append((args['trainLimit'],[t['id'] for t in args['targets']]))
                return dict(kind=kind,state='done',completed=[0],used=23,reason='budget')
            self.assertNotIn('trainLimit',args)
            return dict(kind=kind,state='done',batches=1,full=kind=='store')
        self.request.side_effect=reply
        for _ in range(2):native.process(self.dev,opts,self.targets,self.verify)
        self.assertEqual(runs,[(23,[100100,100500]),(23,[100500])])
        self.assertEqual(self.verify.call_count,5)

    def test_delegates_storage_then_training_then_sale_and_remembers_per_session(self):
        opts=self.opts(mode='both',storeStars=[5],stars=[3],trainAuthorized=True,qpOverflow=True)
        actions=[]
        def reply(op,args=None):
            if op=='bond_compat':return self.compat
            self.assertEqual(op,'bond_ember_start')
            self.assertEqual(args['expected'],bridge.config_id({'server':'CH'}))
            self.assertFalse(args['preview'])
            self.assertIs(args['qp'],args['kind']=='sell')
            self.assertEqual(args['permit'],args['kind'])
            self.assertEqual(args['targets'],[dict(id=t['id'],level=t['level']) for t in self.targets]
                             if args['kind']=='train' else [])
            actions.append((args['kind'],args['stars']))
            return dict(kind=args['kind'],state='done',completed=[0,1],used=8,
                        exhausted=False,batches=1,full=args['kind']=='store')
        self.request.side_effect=reply
        def verify():actions.append('checked')
        native.process(self.dev,opts,self.targets,verify)
        first=[('store',[5]),'checked',('train',[4,5]),'checked',('sell',[3]),'checked']
        self.assertEqual(actions,first)
        self.assertEqual(e.completed_targets(self.dev),{(100100,90),(100500,80)})
        native.process(self.dev,opts,self.targets,verify)
        self.assertEqual(actions,first+[('sell',[3]),'checked'])
        actions.clear()
        native.process(self.device(),opts,self.targets,verify)
        self.assertEqual(actions,first)

    def test_both_ranges_and_store_without_overflow_never_sells(self):
        from itertools import product
        for store,sell in product(([5],[4,5]),([3],[4],[4,5])):
            for full in (True,False):
                opts=self.opts(mode='both',stars=sell,storeStars=store)
                with patch.object(native,'run',return_value=dict(full=full,batches=1)) as run:
                    native.process(self.device(),opts,[],self.verify)
                self.assertEqual([c.args[1:] for c in run.call_args_list],
                                 [('store',store)]+([('sell',sell)] if full else []))
                if full:self.assertEqual(run.call_args.kwargs,{'qp':False})

    def test_storage_has_priority_over_training_and_sale_when_space_remains(self):
        opts=self.opts(mode='both',storeStars=[5],trainAuthorized=True)
        with patch.object(native,'run',return_value=dict(full=False,batches=1)) as run:
            native.process(self.dev,opts,self.targets,self.verify)
            run.assert_called_once_with(self.dev,'store',[5])
        self.assertFalse(e.completed_targets(self.dev))

    def test_qp_limit_stops_sale_without_reissuing(self):
        self.request.side_effect=[self.compat,dict(kind='sell',state='failed',detail='QPFull'),{}]
        with self.assertRaisesRegex(RuntimeError,'QP 上限'):
            native.process(self.dev,self.opts(),[],self.verify)
        self.assertEqual(self.commands(),['bond_compat','bond_ember_start','bond_ember_stop'])
        self.assertIs(self.request.call_args_list[1].args[1]['qp'],False)
        self.verify.assert_not_called()

    def test_standalone_mode_never_launches_an_extra_action(self):
        for kind,stars in [('store',[5]),('store',[4,5]),('train',[4,5]),('sell',[3]),('sell',[4]),('sell',[4,5])]:
            targets=self.targets if kind=='train' else []
            opts=self.opts(mode=kind,stars=stars,authorized=kind=='sell',trainAuthorized=bool(targets))
            result=dict(full=True,batches=1,completed=[0,1],used=18,exhausted=False)
            with self.subTest(kind=kind,stars=stars),patch.object(native,'run',return_value=result) as run:
                native.process(self.device(),opts,targets,self.verify)
                run.assert_called_once()
                self.assertEqual(run.call_args.args[1:3],(kind,stars))

    def test_zero_progress_does_not_reissue_or_switch_to_sale(self):
        with patch.object(native,'run',return_value=dict(full=False,batches=0)) as run:
            with self.assertRaisesRegex(RuntimeError,'没有可处理'):
                native.process(self.dev,self.opts(mode='both'),[],self.verify)
            run.assert_called_once_with(self.dev,'store',[4,5])
            self.verify.assert_called_once_with()

    def test_retries_only_unfinished_training_and_honors_sale_after_training(self):
        opts=self.opts(mode='sell',trainAuthorized=True)
        with patch.object(native,'run',side_effect=[
                dict(completed=[0],used=5,exhausted=True),
                dict(batches=0),
                dict(completed=[0],used=0,exhausted=False),
                dict(batches=1)]) as run:
            native.process(self.dev,opts,self.targets,self.verify)
            self.assertEqual(run.call_args_list[0].args,(self.dev,'train',[4,5],self.targets))
            native.process(self.dev,opts,self.targets,self.verify)
            self.assertEqual(run.call_args_list[2].args,(self.dev,'train',[4,5],self.targets[1:]))
            for index in (1,3):
                self.assertEqual(run.call_args_list[index].args,(self.dev,'sell',[4]))
        self.assertEqual(self.verify.call_count,4)

    def test_unverified_return_never_records_full_or_completed(self):
        self.verify.side_effect=RuntimeError('未回到原关卡')
        for targets in [self.targets,[]]:
            opts=self.opts(mode='sell' if targets else 'both',trainAuthorized=bool(targets))
            with patch.object(native,'run',return_value=dict(full=True,batches=1,completed=[0])) as run:
                with self.assertRaisesRegex(RuntimeError,'原关卡'):
                    native.process(self.dev,opts,targets,self.verify)
                run.assert_called_once()
            self.assertFalse(e.completed_targets(self.dev))
            self.assertFalse(getattr(self.dev,'_storage_full',False))

    def test_handle_dispatches_only_after_checked_quest_and_idle_bbc(self):
        opts=self.opts(mode='both',trainAuthorized=True)
        bundle=dict(quest={},_embers=opts,_training=self.targets)
        with patch.object(bridge,'state',return_value={'device_running':True}) as state, \
                patch.object(overflow,'dismiss') as dismiss,patch.object(lantern,'to_list'), \
                patch.object(lantern,'ispage',return_value=True),patch.object(e,'wait',return_value='map'), \
                patch.object(navigation,'seek_quest',return_value=(100,100)), \
                patch.object(navigation,'checked_card') as checked,patch.object(e.time,'sleep'), \
                patch.object(native,'process') as process,patch.object(e,'branch',side_effect=AssertionError):
            with self.assertRaisesRegex(RuntimeError,'尚未停止'):e.handle(self.dev,bundle,{}, {})
            dismiss.assert_not_called()
            process.assert_not_called()
            state.return_value={'device_running':False}
            e.handle(self.dev,bundle,{}, {})
            checked.assert_called_once()
            process.assert_called_once()
            self.assertEqual(process.call_args.args[:3],(self.dev,opts,self.targets))
            process.call_args.args[3]()
            self.assertEqual(checked.call_count,2)
            self.request.assert_not_called()

    def test_compatibility_checked_before_any_start(self):
        for info in [{},dict(bbcVersion='3.96'),dict(bbcVersion='3.95',emberNative=1),
                     dict(bbcVersion='3.96',emberNative=0)]:
            self.request.reset_mock()
            self.request.side_effect=[info]
            with self.assertRaisesRegex(RuntimeError,'3.96'):
                native.run(self.dev,'sell',[4])
            self.request.assert_called_once_with('bond_compat')
        self.request.reset_mock()
        self.request.side_effect=RuntimeError('旧接口')
        with self.assertRaisesRegex(RuntimeError,'旧接口'):
            native.run(self.dev,'store',[5])
        self.request.assert_called_once_with('bond_compat')
        self.dev.guard.assert_not_called()

    def test_tester_cannot_run_any_non_preview_or_unconfirmed_job(self):
        for kind in ('train','store','sell'):
            for active,confirmed,preview in [(False,True,True),(True,False,True),(True,True,False)]:
                self.dev.active,self.dev.confirmed=active,confirmed
                with self.assertRaisesRegex(RuntimeError,'预览'):
                    native.run(self.dev,kind,[4,5],self.targets if kind=='train' else [],preview=preview)
        self.request.assert_not_called()
        self.dev.active=self.dev.confirmed=True
        self.request.side_effect=[self.compat,dict(kind='sell',state='preview',stage='preview',batches=0)]
        native.run(self.dev,'sell',[4,5],preview=True)
        self.assertEqual(self.commands(),['bond_compat','bond_ember_start'])
        cmd=self.request.call_args.args[1]
        self.assertIs(cmd['preview'],True)
        self.assertEqual(cmd['permit'],'preview')
        self.assertFalse(self.dev.bbc_active)

    def test_lost_start_reply_reconciles_same_token_without_resubmitting(self):
        self.request.side_effect=[self.compat,bridge.ReadInterrupted('中断'),
            dict(kind='store',state='working',stage='filter',steps=3,batches=0),
            dict(kind='store',state='done',stage='return',steps=10,batches=1)]
        self.assertEqual(native.run(self.dev,'store',[5])['batches'],1)
        self.assertEqual(self.commands(),['bond_compat','bond_ember_start','bond_ember_status','bond_ember_status'])
        token=self.request.call_args_list[1].args[1]['token']
        self.assertRegex(token,'^[0-9a-f]{32}$')
        self.assertTrue(all(c.args[1]=={'token':token} for c in self.request.call_args_list[2:]))
        self.dev.snap.assert_called_once()
        self.assertFalse(self.dev.bbc_active)

    def test_cancellation_never_starts_or_stops_only_own_job(self):
        self.dev.cancelled.return_value=True
        with self.assertRaises(RuntimeError):native.run(self.dev,'sell',[4])
        self.request.assert_not_called()
        self.dev.cancelled.side_effect=[False,False,True]
        self.request.side_effect=[self.compat,dict(kind='sell',state='working'),{}]
        with self.assertRaisesRegex(RuntimeError,'停止'):native.run(self.dev,'sell',[4])
        self.assertEqual(self.commands(),['bond_compat','bond_ember_start','bond_ember_stop'])
        self.assertEqual(self.request.call_args.args[1],dict(token=self.request.call_args_list[1].args[1]['token']))
        self.assertFalse(self.dev.bbc_active)

    def test_bad_reply_failure_and_stall_stop_without_retry(self):
        for response in [dict(kind='store',state='done'),dict(kind='sell',state='failed'),
                         dict(kind='sell',state='preview'),dict(kind='sell',state='working')]:
            self.request.reset_mock()
            self.request.side_effect=[self.compat,response,{}]
            self.clock.monotonic.side_effect=[1,1,200]
            with self.assertRaises(RuntimeError):
                native.run(self.dev,'sell',[4])
            self.assertEqual(self.commands(),['bond_compat','bond_ember_start','bond_ember_stop'])
            self.assertFalse(self.dev.bbc_active)


class EmbeddedTrainingBudget(unittest.TestCase):
    """Exercise the shipped BBC extension with no emulator, BBC process or game data."""

    def setUp(self):
        import bbc_training
        from itertools import count

        self.scope={'_bd_build':'3.96'}
        exec(bbc_training.EXTENSION,self.scope)
        self.targets=[dict(id=505100,level=65),dict(id=503600,level=67)]
        self.actions=[]
        self.events=[]
        self.receipts=[]
        self.levels={505100:60,503600:60}
        self.fail_trim=False
        self.dev=SimpleNamespace(log=Mock())
        case=self

        class ExpBall:
            Tsbzl,Tskipljzl,Tgotoqhcz,Trecommend,Tlzqh,Tqhjd,Tskipczqh,TfeedClose=[object() for _ in range(8)]
            sbzl,ljzl,help,qhjd2,xzdx=[object() for _ in range(5)]

            def levelupServant(self,test):
                sid=self.LVtemps[0].variants[0]
                case.sid=sid
                self.touch([10,20],noTransform=True)
                self.needLVup[0]=case.levels[sid]
                # A full batch reaches our synthetic target. A three-card batch
                # only advances one level, so BBC tries another recommendation.
                for _ in range(3):
                    if self.needLVup[0]>=self.LVNums[0]:return
                    case.size=20
                    self.touch(self.Tlzqh)
                    self.touch(self.Tqhjd)
                    self.needLVup[0]=case.levels[sid]
                raise AssertionError('Unexpected repeat')

            def touch(self,point,**kwargs):
                if kwargs.get('noTransform'):return
                if point is self.Tlzqh:
                    case.confirm_open=True
                    return
                if point is self.Tqhjd:
                    case.actions.append((case.sid,case.size))
                    case.confirm_open=False
                    case.levels[case.sid]+=6 if case.size==20 else 1
                    return
                # Simulate the material picker. Leave the recommendation
                # unchanged after its decision if the reduction did not stick.
                if case.cells is None:
                    case.cells=[(130+i%7*115,240+i//7*130) for i in range(case.size)]
                elif point[0]>1500:
                    if not case.fail_trim:case.size=len(case.cells)
                    case.cells=None
                else:
                    x,y=case.cells.pop(0)
                    case.assertEqual(point[:2],[round(x*1.5)-5,round(y*1.5)-5])

        def exist(template,screen,device,*args):
            if args:return (.97,(10,20))
            return template is ExpBall.xzdx or template is ExpBall.help or (template is ExpBall.qhjd2 and case.confirm_open)

        self.cells=None
        self.confirm_open=False
        self.eb=ExpBall()
        self.eb.page=SimpleNamespace(server='CH',stopping=False)
        self.eb.device=Mock(running=True,oOffset={'scale':1},sOffset={'scale':1})
        self.eb.screen=np.zeros((720,1280,3),np.uint8)
        self.scope.update(_bd_train_faces=lambda targets:[[t['id']] for t in targets],
                          _bd_train_checked_slots=lambda a:None if self.cells is None else self.cells[:],
                          _bd_train_materials=lambda a,refs,stars:[4]*self.size,
                          _bd_train_receipt=Mock(side_effect=lambda a,b,n,refs:n==self.size))
        self.enterContext(patch.dict('sys.modules',expball=SimpleNamespace(
            ExpBall=ExpBall,Template=object,exist=exist)))
        self.enterContext(patch('time.sleep'))
        self.enterContext(patch('time.monotonic',side_effect=count(step=.5)))
        self.enterContext(patch.object(native,'run',side_effect=self.delegate))

    def delegate(self,dev,kind,stars,targets,*,train_limit):
        self.assertEqual(kind,'train')
        r=self.scope['_bd_native_training'](self.eb,targets,stars,self.events.append,False,train_limit)
        self.receipts.append(r)
        return r

    def trigger(self,limit):
        opts=dict(mode='train',nativeBBC=True,authorized=False,stars=[4,5],limit=0,
                  trainAuthorized=True,trainLimit=limit)
        native.process(self.dev,opts,self.targets,Mock())

    def test_two_targets_share_one_trigger_budget_and_resume_unfinished_only(self):
        self.trigger(23)
        self.assertEqual(self.actions,[(505100,20),(503600,3)])
        self.assertEqual(self.receipts,[dict(completed=[0],exhausted=False,used=23,reason='budget')])
        self.assertEqual(e.completed_targets(self.dev),{(505100,65)})
        self.assertIn('train_trim',self.events)
        self.assertEqual(self.events.count('train_confirm'),2)
        self.trigger(23)
        self.assertEqual(self.actions,[(505100,20),(503600,3),(503600,20)])
        self.assertEqual(self.receipts[1]['used'],20)
        self.assertEqual(e.completed_targets(self.dev),{(505100,65),(503600,67)})

    def test_failed_reduction_stops_before_game_confirmation(self):
        self.fail_trim=True
        with self.assertRaisesRegex(RuntimeError,'train_trim_failed'):
            self.trigger(3)
        self.assertIn('train_trim',self.events)
        self.assertNotIn('train_confirm',self.events)
        self.scope['_bd_train_receipt'].assert_not_called()
        self.assertEqual(self.actions,[])
        self.assertFalse(e.completed_targets(self.dev))
