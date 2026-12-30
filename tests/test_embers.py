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


class InventoryCounter(unittest.TestCase):
    def setUp(self):
        import bbc_inventory
        self.env=dict(_bd_train_image=lambda a:a,_bd_time=Mock(),_BDEmberStop=RuntimeError)
        exec(bbc_inventory.EXTENSION,self.env)

    def test_hold_and_drag_never_exceed_remaining_and_only_receipts_debit(self):
        for store in (True,False):
            for cap in (1,2,6,7,8,14,20,21,22,63,99,100,105):
                dev=Mock(holdPos=True)
                receipt={}
                quota=self.env['_BDInventoryLimit'](dev,store,cap,receipt,Mock())
                while quota.remaining():
                    before=quota.remaining()
                    quota.swipeAlong([(205,367)],offset='locker',hold=True)
                    quota.swipeAlong([(204,367),(1404,799)],1,.2,'locker')
                    x,y=dev.swipeAlong.call_args.args[0][-1]
                    n=round((y-367)/213)*7+round((x-204)/200)+1
                    self.assertEqual(n,min(21,before))
                    self.env['_bd_inventory_count']=Mock(side_effect=[0,None,n,n])
                    quota.reserve(dev)
                    quota.reserve(dev)
                    quota.check()
                    self.assertEqual(quota.remaining(),before)
                    quota.receipt()
                    self.assertEqual(quota.remaining(),before-n)
                    with self.assertRaises(RuntimeError):quota.receipt()
                self.assertEqual(receipt['used'],cap)
                with self.assertRaisesRegex(RuntimeError,'quota_end'):
                    quota.swipeAlong([],offset='locker',hold=True)

    def test_short_or_unsafe_selection(self):
        quota=self.env['_BDInventoryLimit'](Mock(holdPos=True),True,20,{},Mock())
        quota.swipeAlong([(204,367)],offset='locker',hold=True)
        quota.swipeAlong([(204,367),[594,357,614,377]],1,.2,'locker')
        self.assertEqual(quota._bound,3)
        for count in (0,None,4,21,140):
            self.env['_bd_inventory_count']=Mock(return_value=count)
            with self.assertRaisesRegex(RuntimeError,'quota_count'):quota.reserve(Mock())
            with self.assertRaisesRegex(RuntimeError,'quota_unverified'):quota.check()
        self.env['_bd_inventory_count']=Mock(return_value=2)
        quota.reserve(Mock())
        quota.receipt()
        self.assertEqual(quota.remaining(),18)

    def test_counter_reads_numerators_and_rejects_wrong_page_or_clipped_digit(self):
        import base64,cv2
        masks=np.unpackbits(np.frombuffer(base64.b64decode(self.env['_bd_quota_bits']),dtype=np.uint8)).reshape(-1,16,12)
        count=self.env['_bd_inventory_count']
        img=np.zeros((720,1280,3),dtype=np.uint8)
        self.assertIsNone(count(img,True))
        for store in (True,False):
            for n in (0,1,2,7,12,14,20,21):
                img.fill(0)
                chars=str(n)+('/30' if store else '/999')
                x=(538 if store else 860)-(len(chars)*17-9)//2
                left=x
                for c in chars:
                    glyph=masks[self.env['_bd_quota_digits'].index(c)]
                    w=8 if c=='/' else 15
                    img[119:140,x:x+w]=cv2.resize(glyph*255,(w,21))[:,:,None]
                    x+=w+2
                self.assertEqual(count(img,store),n)
                self.assertIsNone(count(img,not store))
                if n>9:
                    img[:,left:left+15]=0
                    self.assertIsNone(count(img,store))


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

    def test_training_levels_are_optional_monotonic_and_not_target_levels(self):
        self.dev.save_training_level=Mock()
        seen={}
        for values in [{}, {'0':True,'1':290,'2':33},{'0':61},{'0':61},{'0':59},{'0':62}]:
            native._observe_levels(self.dev,self.targets,dict(trainingLevels=values,trainingUnread=[1]),seen)
        self.assertEqual([c.args for c in self.dev.save_training_level.call_args_list],[(100100,61),(100100,62)])
        self.assertEqual(sum('未读到' in c.args[0] for c in self.dev.log.call_args_list),1)
        self.dev.save_training_level.side_effect=OSError('unavailable')
        native._observe_levels(self.dev,self.targets,dict(trainingLevels={'1':24}),seen)
        self.assertIn('继续运行',self.dev.log.call_args.args[0])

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
                       dict(storeStars=[5]),dict(mode='both',storeStars=[4]),dict(limit=100000),dict(limit=False),dict(trainAuthorized=1),dict(extra=True)]:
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
            self.assertEqual(e.policy(self.opts(trainAuthorized=True,trainLimit=value))['limit'],value)
            self.assertEqual(e.policy(self.opts(limit=value))['limit'],value)
        with self.assertRaises(RuntimeError):e.policy(self.opts(trainAuthorized=True,trainLimit=5,limit=30))
        self.request.side_effect=None
        self.request.return_value=self.compat
        with self.assertRaisesRegex(RuntimeError,'不支持强化限额'):
            native.run(self.dev,'train',[4,5],self.targets,train_limit=19)
        self.assertEqual(self.commands(),['bond_compat'])
        with self.assertRaises(RuntimeError):
            native.run(self.dev,'sell',[4],train_limit=19)

    def test_total_budget_stops_after_training_then_resets_on_next_full(self):
        opts=self.opts(mode='both',trainAuthorized=True,trainLimit=100,trainFirst=True)
        runs=[]
        def reply(op,args=None):
            if op=='bond_compat':return dict(self.compat,emberTrainLimit=1,emberTotalLimit=1)
            self.assertEqual(op,'bond_ember_start')
            kind=args['kind']
            self.assertEqual(kind,'train')
            runs.append((args['trainLimit'],[t['id'] for t in args['targets']]))
            return dict(kind=kind,state='done',completed=[0],used=100,reason='budget')
        self.request.side_effect=reply
        for _ in range(2):native.process(self.dev,opts,self.targets,self.verify)
        self.assertEqual(runs,[(100,[100100,100500]),(100,[100500])])
        self.assertEqual(self.verify.call_count,2)
        self.assertFalse(getattr(self.dev,'_storage_full',False))

    def test_total_allowance_is_shared_in_both_orders_and_without_training(self):
        for first,amounts,expected in [
                (True,(80,20,0),[('train',100),('store',20)]),
                (True,(60,17,23),[('train',100),('store',40),('sell',23)]),
                (True,(0,0,100),[('train',100),('store',100),('sell',100)]),
                (False,(0,100,0),[('store',100)]),
                (False,(23,77,0),[('store',100),('train',23)]),
                (False,(22,77,1),[('store',100),('train',23),('sell',1)]),
                (None,(0,22,78),[('store',100),('sell',78)])]:
            with self.subTest(first=first,amounts=amounts):
                dev=self.device()
                opts=self.opts(mode='both',storeStars=[5],limit=100,trainAuthorized=first is not None)
                if first:opts['trainFirst']=True
                calls=[]
                def reply(op,args=None):
                    if op=='bond_compat':return dict(self.compat,emberTrainLimit=1,emberTotalLimit=1)
                    self.assertEqual(op,'bond_ember_start')
                    k=args['kind']
                    calls.append((k,args['trainLimit' if k=='train' else 'inventoryLimit']))
                    count=amounts[['train','store','sell'].index(k)]
                    return dict(kind=k,state='done',used=count,completed=[],full=k=='store',batches=(count+20)//21)
                self.request.side_effect=reply
                native.process(dev,opts,self.targets if first is not None else [],self.verify)
                self.assertEqual(calls,expected)
                self.assertIn('100/100 张',dev.log.call_args.args[0])

    def test_total_does_not_fall_back_to_an_uncapped_job(self):
        opts=self.opts(mode='both',trainAuthorized=True,trainFirst=True,limit=100)
        self.request.side_effect=[dict(self.compat,emberTrainLimit=1)]
        with self.assertRaisesRegex(RuntimeError,'满仓处理总上限'):
            native.process(self.dev,opts,self.targets,self.verify)
        self.assertEqual(self.commands(),['bond_compat'])
        for used,batches in [(None,1),(True,1),(-1,1),(14,0),(0,1),(22,1),(4,5),(101,5)]:
            self.request.side_effect=[dict(self.compat,emberTrainLimit=1,emberTotalLimit=1),
                                      dict(kind='store',state='done',used=used,batches=batches),{}]
            with self.subTest(used=used,batches=batches),self.assertRaisesRegex(RuntimeError,'张数回执'):
                native.run(self.dev,'store',[5],inventory_limit=100)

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

    def test_train_first_stores_remainder_then_delegates_only_when_full(self):
        opts=self.opts(mode='both',stars=[4,5],storeStars=[5],trainFirst=True,trainAuthorized=True)
        actions=[]
        def handle(dev,kind,stars,targets=(),**kw):
            actions.append((kind,stars))
            return dict(batches=1,used=12,completed=[0,1],full=len(actions)==3)
        with patch.object(native,'run',side_effect=handle):
            native.process(self.dev,opts,self.targets,self.verify)
            self.assertEqual(actions,[('train',[4,5]),('store',[5])])
            native.process(self.dev,opts,self.targets,self.verify)
            self.assertEqual(actions[-2:],[('store',[5]),('sell',[4,5])])
            native.process(self.dev,opts,self.targets,self.verify)
            self.assertEqual(len(actions),5)
            self.assertEqual(actions[-1],('sell',[4,5]))
        for invalid in (dict(trainFirst=1),dict(trainAuthorized=False),dict(trainFirst=False)):
            with self.assertRaises(RuntimeError):native.policy(dict(opts,**invalid))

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

    def test_return_to_quest_closes_only_a_stable_menu(self):
        for page in ('强化','编队','商店'):
            for changed in (True,False):
                with self.subTest(page=page,changed=changed):
                    dev=self.device()
                    dev.run=Mock()
                    dev.snap.side_effect=[(None,s,None) for s in (page,'map' if changed else page,'map')]
                    with patch.object(e,'return_menu',side_effect=lambda a:'' if a=='map' else a), \
                            patch.object(lantern,'ispage',return_value=True),patch.object(e.time,'sleep'), \
                            patch.object(navigation,'seek_quest',return_value=(881,211)) as seek, \
                            patch.object(navigation,'checked_card') as checked:
                        e.verify_native_return(dev,{})
                    seek.assert_called_once_with(dev,'map',{})
                    self.assertEqual(checked.call_args.args[2:4],('map',(881,211)))
                    if changed:dev.run.assert_not_called()
                    else:dev.run.assert_called_once_with('shell','input','tap',88,41)

    def test_idle_inventory_does_not_close_unconfirmed_selections(self):
        image=np.zeros((720,1280,3),np.uint8)
        with patch.object(lantern,'ispage',return_value=True),patch.object(e,'sell',return_value=True) as sell, \
             patch.object(e,'store',return_value=True),patch.object(e,'empty',return_value=False) as empty, \
             patch.object(e,'ratios',return_value=[(0,100)]) as count:
            self.assertEqual(e.return_menu(image,read_title=True),'')
            empty.return_value=True
            self.assertIn('灵基变还',e.return_menu(image))
            sell.return_value=False
            self.assertIn('保管室',e.return_menu(image))
            count.return_value=[(1,100)]
            self.assertEqual(e.return_menu(image,read_title=True),'')
            count.side_effect=RuntimeError('读数缺失')
            self.assertEqual(e.return_menu(image,read_title=True),'')

    def test_empty_sell_then_shop_then_gate_and_daily(self):
        import relaunch
        dev=self.device()
        dev.run=Mock()
        screens=[np.full((720,1280,3),i,np.uint8) for i in range(5)]
        def n(a):return int(a[0,0,0])
        def menu(a):return {0:'灵基变还（已选 0 张）',1:'商店'}.get(n(a),'')
        def route(a,_):return {2:('迦勒底之门',(890,334)),3:('每日任务',(1000,210))}.get(n(a))
        dev.snap.side_effect=[(None,screens[k],None) for k in [0,0,1,1,2,2,3,3,4]]
        with patch.object(e,'return_menu',side_effect=menu),patch.object(e.time,'sleep'), \
             patch.object(lantern,'ispage',return_value=True),patch.object(relaunch,'known',side_effect=route), \
             patch.object(navigation,'seek_quest',return_value=(888,207)) as seek, \
             patch.object(navigation,'checked_card',return_value=(screens[4],(888,207))):
            self.assertIs(e.verify_native_return(dev,dict(name='搜集种火'),startup=True),screens[4])
        self.assertEqual([c.args[-2:] for c in dev.run.call_args_list],[(88,41),(88,41),(890,334),(1000,210)])
        seek.assert_called_once()

    def test_return_respects_mid_check_handoff_and_stop(self):
        for busy in (True,False):
            dev=self.device()
            dev.run=Mock()
            def taken():
                dev.bbc_active=busy
                dev.cancelled.return_value=not busy
            dev.guard.side_effect=taken
            dev.snap.return_value=(None,'menu',None)
            with patch.object(e,'return_menu',return_value='强化'),patch.object(e.time,'sleep'):
                with self.assertRaisesRegex(RuntimeError,'未点击'):e.verify_native_return(dev,{})
                dev.run.assert_not_called()

    def test_handoff_has_receipts_and_next_step_not_command(self):
        opts=self.opts(mode='both',stars=[4,5],storeStars=[5],limit=100,trainFirst=True,trainAuthorized=True)
        states=[]
        def verify():states.append(self.dev._ember_return)
        results=[dict(used=52,completed=[0,1]),dict(used=42,batches=2,full=True),dict(used=6,batches=1)]
        with patch.object(native,'check_version'),patch.object(native,'run',side_effect=results) as run:
            native.process(self.dev,opts,self.targets,verify)
            self.assertEqual([c.kwargs.get('inventory_limit',c.kwargs.get('train_limit')) for c in run.call_args_list],[100,48,6])
        self.assertEqual([(r['kind'],r['following'],sum(r['counts'].values())) for r in states],
                         [('train','store',52),('store','sell',94),('sell','resume',100)])
        self.assertNotIn('_ember_return',vars(self.dev))
        failed_dev=self.device()
        with patch.object(native,'check_version'),patch.object(native,'run',return_value=results[2]):
            with self.assertRaisesRegex(RuntimeError,'返回'):
                native.process(failed_dev,self.opts(limit=6),[],Mock(side_effect=RuntimeError('返回')))
        self.assertNotIn('_ember_return',vars(failed_dev))

    def test_handle_dispatches_only_after_checked_quest_and_idle_bbc(self):
        opts=self.opts(mode='both',trainAuthorized=True)
        bundle=dict(quest={},_embers=opts,_training=self.targets)
        with patch.object(bridge,'state',return_value={'device_running':True}) as state, \
                patch.object(overflow,'dismiss') as dismiss,patch.object(lantern,'to_list'), \
                patch.object(lantern,'ispage',return_value=True), \
                patch.object(self.dev,'snap',return_value=(None,'map',None)), \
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

    def test_training_uses_bbc_status_only_and_keeps_running_with_unread_levels(self):
        self.dev.snap.side_effect=AssertionError('强化中不需要手帐单独截图')
        self.dev.save_training_level=Mock()
        status=dict(kind='train',state='working',batches=0)
        self.request.side_effect=[dict(self.compat,emberTrainLimit=1),
            dict(status,stage='train_find',steps=0),
            dict(status,stage='train_review',steps=2),
            dict(status,stage='train_reopen',steps=3),
            dict(status,stage='train_confirm',steps=4,used=20,trainingUnread=[0]),
            dict(status,stage='train_next',steps=7,used=40,trainingLevels={'1':42}),
            dict(status,stage='return',steps=8,state='done',used=40,completed=[],
                 trainingUnread=[0],trainingLevels={'1':42})]
        result=native.run(self.dev,'train',[4,5],self.targets,train_limit=100)
        self.assertEqual(result['used'],40)
        self.assertEqual(self.commands(),['bond_compat','bond_ember_start']+['bond_ember_status']*5)
        self.dev.snap.assert_not_called()
        self.dev.save_training_level.assert_called_once_with(100500,42)
        self.assertFalse(self.dev.bbc_active)

    def test_optional_training_record_reads_only_the_current_level_without_blocking(self):
        import base64,threading
        pixels=base64.b64encode(bytes(52*157)).decode('ascii')
        received=threading.Event()
        release=threading.Event()
        self.dev.save_training_level=Mock()
        answer=dict(trainingSample=[1,pixels],trainingUnread=[1])
        def read(image,boxes):
            self.assertEqual(image.shape,(52,157,3))
            received.set()
            self.assertTrue(release.wait(3))
            return [('103/104',.99)]
        seen={}
        with patch('lantern.read',side_effect=read) as ocr,patch('threading.Thread',wraps=threading.Thread) as threads:
            native._observe_levels(self.dev,self.targets,answer,seen)
            native._observe_levels(self.dev,self.targets,answer,seen)
            self.assertTrue(received.wait(3))
            self.dev.save_training_level.assert_not_called()
            release.set()
            for t in threading.enumerate():
                if t.name=='training-level':t.join(3)
            ocr.assert_called_once()
            threads.assert_called_once()
        self.dev.save_training_level.assert_called_once_with(100500,103)
        self.dev.snap.assert_not_called()
        self.request.assert_not_called()

    def test_training_observation_ignores_missing_model_and_out_of_range_levels(self):
        import base64
        pixels=base64.b64encode(bytes(52*157)).decode('ascii')
        self.dev.save_training_level=Mock()
        for result in ([('20/10',1)],[('0/120',1)],[('103/104',.3)],[('1/999',1)],[],RuntimeError('no model')):
            with patch('lantern.read',side_effect=[result]):
                native._observe_partial(self.dev,100100,'甲',pixels)
        for payload in ('',None,[],len(pixels)*'!',pixels*2):
            native._observe_partial(self.dev,100100,'甲',payload)
        self.dev.save_training_level.assert_not_called()
        self.dev.snap.assert_not_called()
        self.request.assert_not_called()

    def test_failed_training_still_keeps_the_failure_frame_and_stops_only_its_job(self):
        self.dev.snap.return_value=(None,'failure-frame','unknown')
        self.request.side_effect=[self.compat,dict(kind='train',state='working',stage='train_find'),
                                  dict(kind='train',state='failed',stage='train_selected',detail='stopped'),{}]
        with patch('diagnostics.ember_failure') as record:
            with self.assertRaisesRegex(RuntimeError,'stopped'):
                native.run(self.dev,'train',[4,5],self.targets)
            record.assert_called_once_with('train','train_selected','failure-frame',self.dev)
        self.dev.snap.assert_called_once()
        self.assertEqual(self.commands(),['bond_compat','bond_ember_start','bond_ember_status','bond_ember_stop'])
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
        self.dev.snap.assert_not_called()
        self.assertFalse(self.dev.bbc_active)

    def test_no_parallel_adb_or_replay_during_native_store_and_sale(self):
        self.dev.snap.side_effect=RuntimeError('ADB unavailable')
        for kind in ('store','sell'):
            with self.subTest(kind=kind):
                self.request.reset_mock()
                self.request.side_effect=[self.compat,
                    dict(kind=kind,state='working',stage='filter',steps=3,batches=0),
                    dict(kind=kind,state='working',stage='return',steps=12,batches=1),
                    dict(kind=kind,state='done',stage='return',steps=13,batches=1)]
                self.assertEqual(native.run(self.dev,kind,[5])['batches'],1)
                self.assertEqual(self.commands(),['bond_compat','bond_ember_start',
                                                 'bond_ember_status','bond_ember_status'])
                self.dev.snap.assert_not_called()
                self.assertFalse(self.dev.bbc_active)

    def test_stalled_store_captures_once_without_resubmitting(self):
        self.dev.snap.return_value=(None,'storage-page','unknown')
        self.request.side_effect=[self.compat,dict(kind='store',state='working',stage='filter'),{}]
        self.clock.monotonic.side_effect=[1,1,200]
        with patch('diagnostics.ember_failure') as capture:
            with self.assertRaisesRegex(RuntimeError,'长时间没有进展'):
                native.run(self.dev,'store',[5])
            capture.assert_called_once_with('store','filter','storage-page',self.dev)
        self.dev.snap.assert_called_once()
        self.assertEqual(self.commands(),['bond_compat','bond_ember_start','bond_ember_stop'])

    def test_cancellation_never_starts_or_stops_only_own_job(self):
        self.dev.cancelled.return_value=True
        with self.assertRaises(RuntimeError):native.run(self.dev,'sell',[4])
        self.request.assert_not_called()
        self.dev.cancelled.side_effect=[False,False,True]
        self.request.side_effect=[self.compat,dict(kind='sell',state='working'),{}]
        with self.assertRaisesRegex(RuntimeError,'停止'):native.run(self.dev,'sell',[4])
        self.assertEqual(self.commands(),['bond_compat','bond_ember_start','bond_ember_stop'])
        self.assertEqual(self.request.call_args.args[1],dict(token=self.request.call_args_list[1].args[1]['token']))
        self.dev.snap.assert_not_called()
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
            sbzl,ljzl,help,qhjd2,xzdx,feedClose=[object() for _ in range(6)]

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
                    if not case.confirm_open:
                        case.native_retries=getattr(case,'native_retries',0)+1
                        return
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
                          _bd_train_count=lambda a,refs:self.size)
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
        self.assertNotIn('_bd_train_receipt',self.scope)
        self.assertEqual(self.actions,[])
        self.assertFalse(e.completed_targets(self.dev))

    def test_native_recommendation_needs_no_card_or_receipt_templates(self):
        self.assertEqual(set(self.scope['_bd_train_templates']()),{'trainAdd'})
        self.assertNotIn('_bd_train_materials',self.scope)
        self.assertNotIn('_bd_train_receipt',self.scope)
        self.trigger(20)
        self.assertEqual(self.actions,[(505100,20)])
        self.assertIn('train_level_0_66',self.events)

    def test_native_open_retry_and_late_confirmation_each_count_once(self):
        def delayed(eb,test):
            self.sid=eb.LVtemps[0].variants[0]
            eb.touch([10,20],noTransform=True)
            self.size=20
            eb.needLVup[0]=60
            for _ in range(3):
                eb.touch(eb.Tlzqh)
                self.confirm_open=False # The animation swallowed the first command.
                eb.touch(eb.Tlzqh)
                eb.touch(eb.Tlzqh) # BBC can repeat its own request.
                eb.touch(eb.Tqhjd)
                eb.touch(eb.Tqhjd) # No second completed batch for a repeated tap.
            eb.needLVup[0]=self.levels[self.sid]
        with patch.object(type(self.eb),'levelupServant',delayed):
            self.trigger(60)
        self.assertEqual(self.actions,[(505100,20)]*3)
        self.assertEqual(self.events.count('train_reopen'),6)
        self.assertEqual(self.native_retries,3)
        self.assertEqual([s for s in self.events if s.startswith('train_used_')],
                         ['train_used_20','train_used_40','train_used_60'])
        self.assertEqual(self.receipts[0]['used'],60)

    def test_optional_unread_level_after_native_return_does_not_stop_training(self):
        def missing(eb,test):
            self.sid=eb.LVtemps[0].variants[0]
            eb.touch([10,20],noTransform=True)
            self.size=20
            eb.needLVup[0]=self.levels[self.sid]
            eb.touch(eb.Tlzqh)
            eb.touch(eb.Tqhjd)
            eb.needLVup[0]=None
        with patch.object(type(self.eb),'levelupServant',missing):
            self.trigger(40)
        self.assertEqual(len(self.actions),2)
        self.assertIn('train_unread_0',self.events)
        self.assertIn('train_unread_1',self.events)
        self.assertFalse(e.completed_targets(self.dev))
