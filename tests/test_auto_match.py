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


class Preflight(TestCase):
    """临时目录和模拟 BBC，整个预检禁止改设备、存档或脚本。"""
    def setUp(self):
        self.lab=fixture.Switch()
        self.addCleanup(self.lab.doCleanups)
        self.lab.setUp()

    def save(self,name,main,**settings):
        path=self.lab.path.with_name(name)
        path.write_text(json.dumps(dict(fixture.strategy(main),**settings)),'utf8')
        return name

    def single(self,**kw):
        result=fixture.bundle()
        result['csv']=result['csv'].replace('编队 2','编队 1')
        with patch.object(fixture,'bundle',return_value=result):
            return self.lab.prep(scripts=[],autoFormations=[1],first=2,last=2,**kw)

    def test_single_valid_tab_precedes_saved_json_and_explicit_choice(self):
        self.lab.live=fixture.strategy(7)
        self.save('同队.json',7)
        b,_=self.single()
        self.assertEqual(b['_bindings'],{})
        self.assertFalse(self.lab.actions)

    def test_single_fallback_preview_and_pinned_digest(self):
        b,reply=self.single(mode='check')
        self.assertEqual(b['_bindings'][2][1],self.lab.path.name)
        self.assertTrue(reply['bindings'][0]['auto'])
        self.assertFalse(self.lab.leases)
        self.assertFalse(self.lab.actions)
        self.save(self.lab.path.name,7)
        with self.assertRaisesRegex(RuntimeError,'已修改'):
            runner.validate_range(b,self.lab.live,2,2)

    def test_missing_slot_one_and_support_second(self):
        # 用户案例中的第一主力不在本次方案里，不能把助战或第三位占位误作主力。
        self.lab.path.unlink()
        self.lab.live.update(assistIdx=1,servant_0_name='角色20',round1_turn0_np=[1])
        with self.assertRaisesRegex(RuntimeError,'第 1 位固定从者「角色20」.*该位计划为「角色7」'):
            self.single()
        self.save('新主力.json',2,assistIdx=1,servant_0_name='角色7',servant_2_name='角色22',round1_turn0_np=[1])
        b,answer=self.single()
        self.assertEqual(b['_bindings'][2][1],'新主力.json')
        self.assertEqual(answer['supportSlot'],2)
        self.assertEqual(answer['locked'],[1,2])
        self.assertFalse(self.lab.leases)

    def test_multiteam_autorun_reorders_only_when_allowed_and_returns_to_first(self):
        self.save('第一队.json',2)
        b,_=self.lab.prep(scripts=[],autoFormations=[1,2])
        self.assertEqual([b['_bindings'][n][1] for n in (1,2,3)],['第一队.json','另一队.json','第一队.json'])
        self.lab.execute(b)
        self.assertEqual(self.lab.counters,[2,3,4])
        self.assertEqual(self.lab.live,fixture.strategy())
        self.assertEqual(self.lab.leases,[])
        with self.assertRaisesRegex(RuntimeError,'编队 2'):
            self.lab.prep(scripts=[],autoFormations=[1,2],strictSlots=True)

    def test_explicit_tab_and_manual_script_cannot_be_replaced(self):
        self.save('可用.json',2)
        self.lab.live=fixture.strategy(8)
        for selection in ([],[dict(self.lab.mapping,formation=1)]):
            with self.subTest(selection=selection):
                with self.assertRaisesRegex(RuntimeError,'第 2 位固定从者「角色8」.*该位计划为「角色2」.*可用.json'):
                    self.lab.prep(scripts=selection,last=1,autoFormations=[])
        self.assertFalse(self.lab.actions)
        self.assertFalse(self.lab.leases)

    def test_exact_first_then_tie_needs_manual_choice(self):
        self.save('精确.json',7)
        b,_=self.single()
        self.assertEqual(b['_bindings'][2][1],'精确.json')
        self.save('同队.json',7)
        with self.assertRaisesRegex(RuntimeError,'多份.*同队.json.*精确.json.*手动'):
            self.single()
        self.assertFalse(self.lab.actions)

    def test_repeat_and_swap_dependencies_not_in_all_rows_are_excluded(self):
        self.save('部分匹配.json',2,round1_turn0_skill=[[12,3,4],7])
        self.save('第一队.json',2)
        self.save('仅助战.json',2,round1_turn0_skill=[1],round1_turn0_np=[1])
        self.save('非法.json',2,specialKeys=['unverified'])
        self.save('换人不符.json',2,round1_turn0_skill=[[12,3,4],7],servant_3_name='角色4')
        b,_=self.lab.prep(scripts=[],autoFormations=[1,2])
        self.assertEqual(b['_bindings'][1][1],'第一队.json')

    def test_common_master_overrides_incompatible_exact_choice(self):
        self.save('精确但衣服不同.json',7,master_equip=99)
        b,_=self.lab.prep(scripts=[],autoFormations=[2])
        self.assertEqual(b['_bindings'][2][1],'另一队.json')

    def test_common_support_overrides_incompatible_exact_choice(self):
        self.save('精确但助战不同.json',2,assistIdx=1,servant_0_name='角色7',round1_turn0_np=[1])
        b,answer=self.lab.prep(scripts=[],autoFormations=[2])
        self.assertEqual(b['_bindings'][2][1],'另一队.json')
        self.assertEqual(answer['supportSlot'],1)

    def test_explicit_binding_cannot_be_automatic_too(self):
        with self.assertRaisesRegex(RuntimeError,'自动匹配'):
            self.lab.prep(autoFormations=[2])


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
