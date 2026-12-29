"""Automatic formation binding and pre-lantern supplemental runs, no live device."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch
from copy import deepcopy
import json
import bridge,engine,lantern,navigation,rotation_host as host,runner,scriptbank,stagegoals,watch
if __package__:
    from . import test_batchcfg as fixture
else:
    import test_batchcfg as fixture


import lantern_picker
original_handle=lantern.handle

class Multi(TestCase):
    def test_mash_variant_used_by_script_matches_one_roster_id(self):
        doc=fixture.strategy()
        doc.update(servant_1_name='圣骑士')
        steps=[fixture.stage(1,[None,800100,7,8,9,10]),fixture.stage(2,[None,2,7,8,9,10])]
        self.assertEqual(scriptbank.matching_starts(doc,steps,{'圣骑士':'800102'}),[1])

    def test_five_teams_and_unused_front(self):
        ids={'角色'+str(i):str(i) for i in range(1,26)}
        steps=[fixture.stage(i,[None,i+1,7,8,9,10]) for i in range(1,6)]
        steps.append(fixture.stage(6,[None,2,15,13,12,11]))
        for i in range(1,6):
            doc=fixture.strategy(i+1,22)
            doc['servant_2_name']='占位'
            self.assertEqual(scriptbank.matching_starts(doc,steps,ids),[1,6] if i==1 else [i])
        doc.update(round1_turn0_np=[3])
        self.assertEqual(scriptbank.matching_starts(doc,steps,ids),[])
        doc.update(servant_2_name='角色7')
        self.assertEqual(scriptbank.matching_starts(doc,steps,ids),[5])

    def test_no_guess_from_assist_alone(self):
        doc=fixture.strategy()
        doc.update(round1_turn0_skill=[1],round1_turn0_np=[1])
        self.assertEqual(scriptbank.matching_starts(doc,[fixture.stage(1,[None,2,3,4,5,6])],{}),[])


class CatchUp(TestCase):
    def setUp(self):
        self.lab=fixture.Switch()
        self.addCleanup(self.lab.doCleanups)
        self.lab.setUp()
        self.b,_=self.lab.prep()
        self.event=dict(afterRun=2,id=8,name='角色8',level=12,count=1)
        self.b.update(_catch_up=True,feeds=[self.event],feedCount=1,_scores=True)
        self.key=engine.key(self.b)
        self.b['_record_extra']=lambda *a:host.save_extra(self.key,*a)
        self.lab.mock(stagegoals,'CapDetector')
        self.lab.mock(lantern,'to_list')
        self.on_list=self.lab.mock(lantern,'handle')
        self.lab.mock(navigation,'back_to_team')
        self.log=[]
        self.progress=[]
        def record(n,rows=None):
            self.progress.append(n)
            host.save_run(self.key,n-1,n-1,rows)
        self.record=record
        self.session=dict(profile='a'*24,plan=self.key)
        self.launched=[]
        def launch(dev,n,log,commit,cancelled,**kw):
            self.assertEqual(n,1)
            self.launched.append(self.lab.live['servant_1_name'])
            if kw.get('detector') is not None:
                self.assertEqual(self.lab.live['servant_1_name'],'角色8')
                commit(1,'ok',[[100,800-len(self.launched)*100]]*5)
                return SimpleNamespace(won=1,capped=False)
            return self.lab.launch(dev,n,log,commit,cancelled,**kw)
        watch.launch.side_effect=launch

    def execute(self):
        return engine.run('auto',self.b,1,3,'127.0.0.1:16384',self.log.append,lambda:False,self.record,lanterns=self.session)

    def test_cap_batches_use_current_order_and_early_bbc_stop(self):
        original=bridge._request.side_effect
        def request(cmd,args=None):
            result=original(cmd,args)
            if cmd=='bond_slots_status':result['capColumn']=True
            if cmd=='bond_slots_bind' and 'cap_column' in args:
                self.assertEqual(args['cap_column'],1)
                self.lab.live.update(fullFriendshipStop=1,ignoreFriendship='2345')
            return result
        bridge._request.side_effect=request
        self.on_list.side_effect=[lantern.NeedBond(self.event),None]
        self.lab.launch0=watch.launch.side_effect
        batches=[]
        def battle(dev,n,log,commit,cancelled,**kw):
            if not kw.get('detector'):
                def finish(i,msg):commit(i,msg,[[100,420]]*5)
                return self.lab.launch0(dev,n,log,finish,cancelled,**kw)
            self.assertEqual(dev.guard()['ignoreFriendship'],'2345')
            self.assertEqual(dev.expected['fullFriendshipStop'],1)
            batches.append(n)
            commit(1,'战果1',[[100,320]]*5)
            commit(2,'战果2',None)
            return SimpleNamespace(won=2,capped=True)
        watch.launch.side_effect=battle
        self.assertIn('实刷 5 局',self.execute())
        self.assertEqual(batches,[5])
        self.assertEqual(self.progress,[2,3,4])
        self.assertEqual(len(host.history(self.key)['extras']['2']),2)
        self.assertEqual(self.lab.live,fixture.strategy())
        self.assertFalse(self.lab.leases)
        self.assertEqual(self.on_list.call_count,2)

    def test_order_and_extra_limits(self):
        for pos in range(6):
            step=fixture.stage(1,[0,7,8,9,10,11])
            actual=['8','10','9','11','7']
            actual.insert(pos,'@support')
            order=stagegoals.columns(step,dict(target_ids=actual,support=pos+1))
            self.assertEqual(order,[4,0,2,1,3])
        self.assertEqual(engine.extra_count_for(None,0),2)
        self.assertEqual(engine.extra_count_for([[100,1]]*5,2),1)
        self.assertEqual(engine.extra_count_for([[100,11000]]*5,2),10)

    def test_original_strategy_until_ready(self):
        self.on_list.side_effect=[lantern.NeedBond(self.event),lantern.NeedBond(self.event),None]
        text=self.execute()
        self.assertIn('实刷 5 局',text)
        self.assertEqual(self.launched,['角色2','角色8','角色8','角色8','角色2'])
        self.assertEqual(self.progress,[2,3,4])
        rec=host.history(self.key)
        self.assertEqual(rec['intervals'],[[1,3]])
        self.assertEqual(len(rec['extras']['2']),2)
        self.assertEqual(engine.resume_info(self.b)['state'],'done')
        self.assertFalse(self.lab.leases)
        self.assertEqual(self.lab.live,fixture.strategy())
        with self.assertRaises(RuntimeError):host.save_extra(self.key,2,2,None,8)

    def test_other_feed_failures_never_replay(self):
        self.on_list.side_effect=RuntimeError('目标等级或费用不符')
        with self.assertRaisesRegex(RuntimeError,'费用'):self.execute()
        self.assertEqual(self.progress,[2,3])
        self.assertEqual(len(self.launched),2)
        self.assertEqual(engine.resume_info(self.b)['state'],'feeds')

    def test_switch_off(self):
        self.b['_catch_up']=False
        self.on_list.side_effect=lantern.NeedBond(self.event)
        with self.assertRaisesRegex(RuntimeError,'可开放'):self.execute()
        self.assertEqual(len(self.launched),2)

    def test_no_endless_blind_retries(self):
        def row(n):return dict(id=8,rows=[[10,n]]*5 if n else None)
        engine.require_extra_progress([row(123),row(113),row(103)],8,1)
        for values in ([None,None],[111,111],[10,1200]):
            with self.assertRaises(RuntimeError):engine.require_extra_progress(list(map(row,values)),8,1)

    def test_resume_pending_reuses_previous_binding(self):
        rec=fixture.bundle()
        rec.update(feeds=[self.event],feedCount=1)
        jobs=host.Jobs()
        key=jobs.register(dict(bundle=rec,session='0'*24,manual=True,profile='a'*24,stamp=1700000000))['key']
        host.save_run(key,1,2)
        self.lab.mock(host.dc,'status',return_value={'ocr':True})
        req=dict(first=3,last=3,key=key,autoSlots=True,scripts=[self.lab.mapping],mode='auto',
                 autoFeed=True,catchUp=True,serial='127.0.0.1:16384')
        preview=jobs.preflight(req)
        self.assertTrue(preview['catchUp'])
        b=jobs.ticket[3]
        self.assertIn(2,b['_bindings'])
        self.assertTrue(b['_resume_extra'])
        self.assertFalse(jobs.preflight(dict(req,catchUp=False))['catchUp'])

    def test_boundary_overflow_does_not_skip_lantern(self):
        import overflow,embers
        self.b['_embers']=dict(mode='store',limit=63,stars=[4])
        clean=self.lab.mock(embers,'handle')
        self.lab.mock(overflow,'detect',return_value=False)
        old=watch.launch.side_effect
        def full(*args,**kwargs):
            v=old(*args,**kwargs)
            if len(self.launched)==2:raise overflow.Full(1)
            return v
        watch.launch.side_effect=full
        self.execute()
        clean.assert_called_once()
        self.on_list.assert_called_once()
        self.assertEqual(self.progress,[2,3,4])

    def test_multiple_extras_no_new_budget(self):
        self.on_list.side_effect=[lantern.NeedBond(self.event)]*4+[None]
        self.execute()
        self.assertEqual(self.progress,[2,3,4])
        self.assertEqual(len(self.launched),7)
        self.assertNotIn('remain',self.session)
        self.assertEqual(len(host.history(self.key)['extras']['2']),4)

    def test_old_or_foreign_team_not_replayed(self):
        self.event['id']=2
        self.on_list.side_effect=lantern.NeedBond(self.event)
        with self.assertRaisesRegex(RuntimeError,'不适合自动补刷'):self.execute()
        self.assertEqual(len(self.launched),2)

    def test_real_handle_distinguishes_missing_target_and_bad_ocr(self):
        f=self.event
        dev=Mock()
        self.lab.mock(lantern.pd,'feed_record',return_value={})
        self.lab.mock(lantern,'route')
        self.lab.mock(lantern,'wait',return_value=object())
        self.lab.mock(lantern,'ispage',return_value=True)
        self.lab.mock(navigation,'last_quest',return_value=True)
        self.lab.mock(navigation,'checked_card')
        press=self.lab.mock(lantern,'press')
        self.lab.mock(lantern,'_prepare_people',return_value=object())
        self.lab.mock(lantern_picker,'select',side_effect=lantern.NotEligible('not ready'))
        with self.assertRaises(lantern.NeedBond):original_handle(dev,self.b,[f],self.session)
        self.assertEqual([a[2] for a,k in press.call_args_list],[(180,403),(84,40),(88,41)])
        dev.run.assert_not_called()
        self.assertNotIn('remain',self.session)
        lantern_picker.select.side_effect=RuntimeError('图库异常')
        with self.assertRaisesRegex(RuntimeError,'图库异常'):original_handle(dev,self.b,[f],self.session)
        dev.run.assert_not_called()
