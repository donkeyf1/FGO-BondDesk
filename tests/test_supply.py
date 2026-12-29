from unittest import TestCase
from unittest.mock import patch,Mock
from pathlib import Path
from tempfile import TemporaryDirectory
import rotation_host as host
import training,supply,bridge,apguard,embers
from test_apguard import screen

class Handoff(TestCase):
    def test_update_only_stable_apple(self):
        import engine
        dev=Mock(refill_apple='gold')
        with patch.object(bridge,'settings',return_value=dict(apple_type='copper')) as settings:
            engine.refresh_apple(dev)
            self.assertEqual(dev.refill_apple,'copper')
            self.assertEqual(settings.call_count,2)
            engine.refresh_apple(dev)
            dev.log.assert_called_once()
        for choices in [('stone',), (None,), ('gold','silver')]:
            with patch.object(bridge,'settings',side_effect=[dict(apple_type=a) for a in choices]),self.assertRaises(RuntimeError):
                engine.refresh_apple(dev)
            self.assertEqual(dev.refill_apple,'copper')

class Budget(TestCase):
    def test_ap_estimate_uses_settlements_and_carries_surplus(self):
        m=supply.Meter(None,None,40)
        with patch('supply.time.monotonic',side_effect=[0,20,301,302,303]):
            m.start_estimate(146,9)
            m.settled('copper')
            self.assertEqual(m.stats()['estimate']['copper'],4)
            m.settled('copper')
            m.settled('silver')
            m.settled('blue')
        self.assertEqual(m.stats()['estimate'],dict(copper=7,silver=1,blue=1,gold=0))
        self.assertEqual(m.used,0)

    def test_paid_ap_is_not_an_apple(self):
        m=supply.Meter(dict(strategy='after',limit=1),1,40)
        m.start_estimate(146,0)
        m.reserve(146)
        m.finish()
        for _ in range(3):m.settled('gold')
        self.assertEqual(sum(m.stats()['estimate'].values()),0)
        with self.assertRaises(RuntimeError):m.reserve(146)
    def test_quartz_layout_pair_and_conflicts(self):
        with patch.object(supply,'read',return_value=['消耗1个圣晶石','消耗1个圣晶石','165/146']):
            self.assertEqual(supply.proof(None),165)
        with patch.object(supply,'read',side_effect=[['','',''],['消耗1个圣晶石','','145/145']]):
            self.assertEqual(supply.proof(None),145)
        for alt in ['消耗2个圣晶石','消耗1个黄金果实']:
            with patch.object(supply,'read',return_value=['消耗1个圣晶石',alt,'165/146']),self.assertRaises(RuntimeError):
                supply.proof(None)
    def test_budget_is_per_start(self):
        for raw in (True,0,-1,1.2,10000):
            with self.assertRaises(RuntimeError):supply.policy(dict(strategy='direct',limit=raw),'auto')
        opt=supply.policy(dict(strategy='direct',limit=1),'auto')
        for ack in [True,None,2]:
            with self.assertRaises(RuntimeError):supply.Meter(opt,ack,40)
        m=supply.Meter(opt,1,40)
        self.assertEqual(m.batch(40),1)
        m.reserve(155)
        with self.assertRaises(RuntimeError):m.reserve(155)
        m.finish()
        m.finish()
        self.assertEqual(m.batch(30),3)
        self.assertEqual(m.stats()['stones'],1)
        with self.assertRaises(RuntimeError):m.reserve(155)
        self.assertEqual(supply.Meter(None,None,40).batch(60),60)
    def test_only_one_stone(self):
        for text in ['消耗2个圣晶石','消耗1个黄金果实','']:
            with patch.object(supply,'read',return_value=[text,text,'145/145']),self.assertRaises(RuntimeError):supply.proof(None)
    def test_direct(self):
        m=supply.Meter(dict(strategy='direct',limit=1),1,40)
        dev=Mock(supply=m,refill_apple='gold')
        dev.cancelled.return_value=False
        a,b=screen('list'),screen('confirm')
        dev.snap.side_effect=[(None,x,None) for x in (a,b,b)]
        with patch.object(apguard,'_check',return_value=True),patch.object(apguard,'_scroll',return_value=a),patch('time.sleep'),patch.object(supply,'read',return_value=['消耗1个圣晶石','','145/145']):
            apguard.replenish(dev,a)
            self.assertEqual(dev.run.call_count,2)
            m.finish()
            with self.assertRaises(RuntimeError):apguard.replenish(dev,a)
            self.assertEqual(dev.run.call_count,2)
    def test_no_false_empty(self):
        with patch.object(apguard,'_scroll',return_value=screen('list')):
            self.assertFalse(supply.exhausted(None,None,'gold'))
    def test_restore(self):
        dev=Mock()
        dev.cancelled.return_value=False
        for typ in ('askyesno','showinfo'):
            with patch.object(bridge,'bbc_idle',side_effect=[bridge.PopupPending(),{}]),patch.object(bridge,'state',return_value={'device_running':False,'popups':[dict(type=typ,title='脚本停止',id='12')]}),patch.object(bridge,'_request') as req,patch('time.sleep'):
                if typ=='showinfo':
                    bridge.restored(dev,{})
                    req.assert_called_once_with('popup_response','12')
                else:
                    with self.assertRaises(bridge.PopupPending):bridge.restored(dev,{})
                    req.assert_not_called()

class SupplyHistory(TestCase):
    key='e'*24

    def setUp(self):
        folder=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(host.pd,'DATA',folder/'data'))
        self.enterContext(patch.object(host.engine,'STORE',folder/'progress'))

    def meter(self,maximum=150,start=0,stone=None):
        m=supply.Meter(stone,stone['limit'] if stone else None,40)
        m.start_estimate(maximum,start,previous=host.history(self.key).get('supply'),
                         save=lambda row:host.save_supply(self.key,row))
        return m

    def history(self):
        return host.Jobs().progress(self.key)['history']

    def test_observed_and_projected_are_disjoint_and_reuse_ap(self):
        m=self.meter()
        with patch('supply.read',return_value=['消耗1个白银果实','','']):
            m.apple(None,'silver')
        self.assertEqual(self.history()['supply']['pending'],'silver')
        m.finish()
        m.settled('gold')
        first=self.history()['supply']
        self.assertEqual(first['observed']['silver'],1)
        self.assertFalse(first['estimated'])
        self.assertEqual(first['balance'],35)
        self.assertEqual(first['fruit'],m.stats()['estimate'])
        m.settled('gold')
        host.save_supply(self.key,m.totals())
        host.save_supply(self.key,m.totals())
        second=self.history()['supply']
        self.assertEqual(second['fruit'],dict(gold=1,silver=1,blue=0,copper=0))
        self.assertEqual(second['projected']['gold'],1)
        self.assertTrue(second['estimated'])
        self.assertEqual(second['balance'],145)
        resumed=self.meter()
        resumed.settled('gold')
        self.assertEqual(self.history()['supply']['balance'],105)
        self.assertEqual(self.history()['supply']['fruit'],second['fruit'])
        # 手动修正当前 AP 后，按新值推算。
        self.meter(start=2).settled('copper')
        self.assertEqual(self.history()['supply']['projected']['copper'],4)

    def test_stone_limit_does_not_persist_and_pending_is_not_billed(self):
        m=self.meter(stone=dict(strategy='direct',limit=1))
        m.reserve(150)
        self.assertEqual(self.history()['supply']['stones'],0)
        m.finish()
        m.finish()
        paid=self.history()['supply']
        self.assertEqual(paid['stones'],1)
        self.assertNotIn('limit',paid)
        self.assertNotIn('strategy',paid)
        next_job=self.meter()
        self.assertEqual(next_job.limit,0)
        with self.assertRaises(RuntimeError):next_job.reserve(100)
        next_job.settled('gold')
        self.assertEqual(self.history()['supply']['stones'],1)
        self.assertEqual(sum(self.history()['supply']['fruit'].values()),0)
        self.meter(stone=dict(strategy='direct',limit=1)).reserve(120)
        self.assertEqual(self.history()['supply']['pending'],'stone')
        self.meter().settled('gold')
        self.assertEqual(self.history()['supply']['unknown'],1)
        self.assertEqual(self.history()['supply']['stones'],1)

    def test_spend_timestamp_tracks_confirmed_consumption_only(self):
        m=self.meter(stone=dict(strategy='after',limit=1))
        m.settled('gold')
        self.assertNotIn('supplyModified',self.history())
        m.reserve(150)
        self.assertNotIn('supplyModified',self.history())
        with patch('rotation_host.time.time',return_value=18):
            m.finish()
        with patch('rotation_host.time.time',return_value=19):
            m.settled('gold')
            host.save_run(self.key,1,1)
        self.assertEqual(self.history()['supplyModified'],18)
        self.assertEqual(self.history()['modified'],19)
        with patch('rotation_host.time.time',return_value=22),patch('supply.read',return_value=['','','']):
            m.apple(None,'gold')
            self.assertEqual(self.history()['supplyModified'],18)
            m.finish()
        self.assertEqual(self.history()['supplyModified'],22)
        self.assertEqual(self.history()['modified'],19)

    def test_unreadable_amount_and_missing_ap_are_not_invented(self):
        m=self.meter()
        with patch('supply.read',return_value=['','','']):
            m.apple(None,'copper',True)
        m.finish()
        m.settled('gold')
        self.assertEqual(self.history()['supply']['unknown'],1)
        self.assertEqual(sum(self.history()['supply']['fruit'].values()),0)
        self.meter(maximum=None).settled('gold')
        self.assertEqual(sum(self.history()['supply']['fruit'].values()),0)

    def test_level_only_for_settled_runs_and_preserved_by_supply(self):
        host.save_run(self.key,1,1)
        host.save_run(self.key,3,3)
        for n in (0,2,4):
            self.assertFalse(host.save_level(self.key,n,7,10))
        self.assertTrue(host.save_level(self.key,1,'7',10))
        self.assertFalse(host.save_level(self.key,1,7,10))
        self.assertTrue(host.save_level(self.key,1,8,11))
        host.save_extra(self.key,3,1,None,8)
        self.assertTrue(host.save_level(self.key,3,8,12))
        self.meter().settled('blue')
        result=self.history()
        self.assertEqual(result['levels'],{'1':[[7,10],[8,11]],'3':[[8,12]]})
        self.assertEqual(result['intervals'],[[1,1],[3,3]])
        self.assertEqual(len(result['extras']['3']),1)

    def test_job_preserves_normal_extra_level_pause_and_error(self):
        # 同步执行真实的 Jobs 工作函数，所有设备、BBC、对话框及引擎外部操作均替换。
        for name in ('diagnostics','bridge','dc.devices','engine.validate_config','Jobs.notify_pause'):
            self.enterContext(patch('rotation_host.'+name))
        self.enterContext(patch.object(host.runner,'validate_range',return_value=([],False)))
        self.enterContext(patch.object(host.threading,'Thread',
            side_effect=lambda target,daemon:Mock(start=target)))
        def job(action,first):
            jobs=host.Jobs()
            bundle=dict(quest=dict(name='测试',ap=40),_own_only=True,_forms=[],_bindings=[],_fixed=None)
            jobs.ticket=('ticket',float('inf'),self.key,bundle,'','auto',first,10,'test',False,None,{})
            def run(mode,b,lo,hi,serial,log,cancelled,progress,**kw):
                return action(b,progress,jobs.stop)
            with patch.object(host.engine,'run',side_effect=run):
                return jobs.start(dict(ticket='ticket',apStart=0,apMax=150))
        def normal(b,progress,stop):
            b['_supply'].settled('blue')
            progress(2)
            b['_record_level'](1,7,10)
            b['_record_extra'](1,1,None,8)
            b['_supply'].settled('blue')
            b['_record_level'](1,8,11)
            return '完成'
        def pause(b,progress,stop):
            with patch('supply.read',return_value=['消耗1个黄金果实','','']):
                b['_supply'].apple(None,'gold')
            b['_supply'].finish()
            stop.set()
            raise RuntimeError('手动暂停')
        def fail(b,progress,stop):
            b['_supply'].settled('blue')
            progress(3)
            raise RuntimeError('模拟异常')
        self.assertEqual(job(normal,1)['message'],'完成')
        self.assertEqual(self.history()['supply']['projected']['blue'],2)
        self.assertEqual(job(pause,2)['message'],'手动暂停')
        self.assertEqual(self.history()['supply']['observed']['gold'],1)
        self.assertEqual(job(fail,2)['message'],'模拟异常')
        result=self.history()
        self.assertEqual(result['supply']['fruit'],dict(gold=1,silver=0,blue=2,copper=0))
        self.assertEqual(result['levels'],{'1':[[7,10],[8,11]]})
        self.assertEqual(result['intervals'],[[1,2]])
        self.assertEqual(len(result['extras']['1']),1)

class Training(TestCase):
    def test_receipt_second_row_is_left_aligned(self):
        import numpy as np
        rng=np.random.default_rng(19)
        a=np.zeros((720,1280,3),np.uint8)
        with patch.object(training,'popup',return_value=True):
            for n in (1,9,10,11,14,19,20):
                b=np.zeros_like(a)
                for i in range(n):
                    x,y=round(433+87.5*(i%10)),235+97*(i//10)
                    cx=round(640+89.5*(i-(n-1)/2)) if n<=10 else round(237.25+89.5*(i%10))
                    cy=263 if n<=10 else 222+94*(i//10)
                    chip=rng.integers(0,256,(68,68,3),dtype=np.uint8)
                    a[y-34:y+34,x-34:x+34]=chip
                    b[cy-34:cy+34,cx-34:cx+34]=chip
                self.assertTrue(training.receipt(a,b,n),n)
                b[cy-34:cy+34,cx-34:cx+34]=0
                self.assertFalse(training.receipt(a,b,n),n)
    def test_target(self):
        for level in [1,121,True,'65']:
            with self.assertRaises(RuntimeError):training.targets([dict(id=800100,level=level)])
        row=dict(id=800100,level=60)
        self.assertEqual(training.targets([row])[0]['level'],60)
        with self.assertRaises(RuntimeError):training.targets([row,row])
    def test_recommendation(self):
        t=dict(id=800100,name='玛修',level=60)
        data=[['玛修',1],['玛修',1],['50/70',1],['59/70',1],['2,500',1]]
        with patch.object(training,'materials',return_value=[4,5]),patch('lantern.read',return_value=data):
            self.assertFalse(training.plan(None,t,[4],20))
            self.assertFalse(training.plan(None,t,[4,5],1))
            self.assertFalse(training.plan(None,dict(t,level=58),[4,5],2))
            self.assertFalse(training.plan(None,dict(t,name='其他'),[4,5],2))
            self.assertTrue(training.plan(None,t,[4,5],2))
