from unittest import TestCase
from unittest.mock import patch
import runner
import json
import engine
import scriptbank
if __package__:
    from . import test_batchcfg as fixture
else:
    import test_batchcfg as fixture

class StrictSlots(TestCase):
    def test_claim_summary_reuses_original_battle_order_and_skips_conflicts(self):
        import bondscore, run_entry
        sim=fixture.Switch()
        self.addCleanup(sim.doCleanups)
        sim.setUp()
        plan,_=sim.prep(ownOnly=True)
        plan['quest']['bond']=4748
        plan.update(_scores=True,_claim_bond=True,_battle_columns=(1,1,[1,3,2,0,4]))
        engine.save(plan,1,1,'uncertain','BBC 已停止，只核实到 0/1 次结算。',True)
        self.assertEqual(engine.resume_info(plan)['scoreOrder'],[1,3,2,0,4])
        rows=[[6010,200],[6020,300],[6030,400],[6040,500],None]
        changed=rows[:]
        changed[2]=[6030,800]
        save=fixture.Mock()
        with patch.object(engine.navigation.rv,'detect_frame',return_value={'bond_summary':True}), \
             patch.object(bondscore,'scan',side_effect=[rows,changed]) as read:
            engine.run('auto',plan,1,1,'127.0.0.1:16384',fixture.Mock(),lambda:False,save,ack=True)
        self.assertEqual(read.call_count,2)
        save.assert_called_once_with(2,[rows[1],rows[3],None,rows[0],None])
        self.assertNotIn('scoreOrder',engine.resume_info(plan))
        fixture.watch.launch.assert_not_called()
        for order in (None, [0,0,1,2,3], [1,2], [False,1,2,3,4]):
            fake=fixture.SimpleNamespace(bundle=plan,info={'scoreOrder':order})
            self.assertIsNone(run_entry._claim_scores(fake,None,None))

    def test_paused_battle_claim_only_requires_same_device_and_two_results(self):
        import run_entry, supply
        sim=fixture.Switch()
        self.addCleanup(sim.doCleanups)
        sim.setUp()
        plan,_=sim.prep(ownOnly=True)
        meter=supply.Meter(None,None,40)
        meter.start_estimate(147,64,previous={'resumeAp':dict(run=1,start=107,maximum=147)},first=1)
        plan.update(_claim_bond=True,_supply=meter)
        engine.save(plan,1,1,'uncertain','已请求暂停。',True)
        path=engine.STORE/(engine.key(plan)+'.json')
        data=json.loads(path.read_text('utf8'))
        data.update(battlePaused=True,pauseDevice=run_entry.pause_device('127.0.0.1:16384'))
        path.write_text(json.dumps(data),'utf8')
        self.assertFalse(engine.can_claim(data,2))
        def go():
            engine.run('auto',plan,1,1,'127.0.0.1:16384',fixture.Mock(),lambda:False,sim.counters.append,ack=True)
        with patch.object(engine.navigation.rv,'detect_frame',return_value={'kind':'battle'}):
            with self.assertRaisesRegex(RuntimeError,'未补记'):go()
        self.assertTrue(engine.can_claim(engine.resume_info(plan),1))
        self.assertEqual(meter.balance,107)
        with patch.object(engine.navigation.rv,'detect_frame',return_value={'bond_summary':True}):
            go()
        self.assertFalse(engine.can_claim(engine.resume_info(plan),1))
        self.assertEqual(sim.counters,[2])
        self.assertEqual(meter.balance,67)
        fixture.watch.launch.assert_not_called()

    def test_unread_upgrade_in_normal_two_run_batch(self):
        sim=fixture.Switch()
        self.addCleanup(sim.doCleanups)
        sim.setUp()
        plan,_=sim.prep(ownOnly=True)
        plan['steps'][0]['end']=2
        del plan['steps'][1]
        plan.update(_claim_bond=True,_end_on_cap=True,_goals={2:{3:11}},_cut=fixture.Mock())
        engine.save(plan,1,3,'uncertain','BBC 已停止，只核实到 0/2 次结算。',True)
        with patch.object(engine.navigation.rv,'detect_frame',return_value={'bond_reward':True}), \
             patch.object(engine.navigation,'bond_card_action',return_value=(engine.navigation.BOND_UP,(641,641))), \
             patch.object(engine.navigation.BondCardTask,'step',return_value=True) as advance, \
             patch.object(engine.stagegoals,'reward_target',return_value=3):
            engine.run('auto',plan,1,3,'127.0.0.1:16384',fixture.Mock(),lambda:False,sim.counters.append,ack=True)
        advance.assert_called_once()
        plan['_cut'].assert_called_once_with(1,2,{3:11})
        self.assertEqual(sim.counters,[2,4])
        self.assertEqual(fixture.watch.launch.call_count,1)
        self.assertFalse(engine.can_claim(engine.resume_info(plan),1))

    def test_confirmed_bond_page_claim_and_next_team(self):
        sim=fixture.Switch()
        self.addCleanup(sim.doCleanups)
        sim.setUp()
        sim.path.write_text(json.dumps(dict(fixture.strategy(7,20),round1_turn0_np=[1])),'utf8')
        sim.mapping=dict(formation=2,**scriptbank.catalog()[0])
        plan,_=sim.prep(strictSlots=True,ownOnly=True)
        plan['_claim_bond']=True
        import supply
        plan['_supply']=supply.Meter(None,None,40)
        plan['_supply'].start_estimate(150,87)
        for ok in (False,True):
            engine.save(plan,2,3,'uncertain','BBC 已停止，只核实到 0/1 次结算。',True)
            with patch.object(engine.navigation.rv,'detect_frame',return_value={'bond_summary':ok}):
                def run():
                    return engine.run('auto',plan,2,3,'127.0.0.1:16384',sim.mock_log,lambda:False,sim.counters.append,ack=True)
                sim.mock_log=fixture.Mock()
                if not ok:
                    with self.assertRaisesRegex(RuntimeError,'未补记'):run()
                    self.assertFalse(sim.counters)
                    self.assertEqual(plan['_supply'].balance,87)
                else:run()
        self.assertEqual(plan['_supply'].balance,7)
        self.assertEqual(sim.counters,[3,4])
        self.assertEqual(fixture.watch.launch.call_count,1)
        self.assertEqual(engine.resume_info(plan)['state'],'done')

    def test_resume_custom_same_segment_after_level_up(self):
        sim=fixture.Switch()
        self.addCleanup(sim.doCleanups)
        sim.setUp()
        sim.path.write_text(json.dumps(dict(fixture.strategy(7,20),round1_turn0_np=[1])),'utf8')
        sim.mapping=dict(formation=2,**scriptbank.catalog()[0])
        plan,_=sim.prep(strictSlots=True,ownOnly=True)
        plan['steps'][1]['end']=3
        plan['steps'][2].update(start=4,end=4)
        plan['runs']=4
        batches=[]
        def launch(dev,n,log,commit,cancelled,**kw):
            self.assertTrue(kw['custom_runs'])
            batches.append((n,sim.live['servant_1_name']))
            if n==2:
                commit(1,'升级奖励')
                return fixture.SimpleNamespace(won=1,reward_stop=True)
            return sim.launch(dev,n,log,commit,cancelled,**kw)
        fixture.watch.launch.side_effect=launch
        sim.execute(plan,last=4)
        self.assertEqual(batches,[(1,'角色2'),(2,'角色7'),(1,'角色7'),(1,'角色2')])
        self.assertEqual(sim.counters,[2,3,4,5])
        self.assertFalse(sim.leases)
        self.assertEqual(engine.resume_info(plan)['state'],'done')

    def test_strict_script_roundtrip(self):
        sim=fixture.Switch()
        self.addCleanup(sim.doCleanups)
        sim.setUp()
        with self.assertRaisesRegex(RuntimeError,'第 2 局.*第 2 位'):
            sim.prep(strictSlots=True,ownOnly=True)
        self.assertFalse(sim.actions or sim.counters)
        sim.path.write_text(json.dumps(dict(fixture.strategy(7,20),clearAP=1,round1_turn0_np=[1])),'utf8')
        sim.mapping=dict(formation=2,**scriptbank.catalog()[0])
        original=sim.path.read_bytes()
        plan,_=sim.prep(strictSlots=True,ownOnly=True)
        sim.execute(plan)
        actual=[row[1] for row in sim.actions if row[0]=='launch']
        wanted=[['@support' if s['name']=='助战' else s['id'] for s in step['slots']] for step in plan['steps']]
        self.assertEqual(actual,wanted)
        self.assertEqual(sim.counters,[2,3,4])
        self.assertEqual(engine.resume_info(plan)['state'],'done')
        self.assertEqual(sim.live,fixture.strategy())
        self.assertEqual(sim.path.read_bytes(),original)
        self.assertFalse(sim.leases)

    def test_explicit_positions(self):
        own=[dict(id=str(i),name=str(i)) for i in range(6)]
        own[2]=dict(id='',name='助战')
        runner.verify_positions(own,own,3)
        with self.assertRaisesRegex(RuntimeError,'助战'):
            runner.verify_positions(own,own,1)
        changed=list(own)
        changed[0],changed[3]=changed[3],changed[0]
        data=dict(_strict_slots=True,_own_only=True,steps=[dict(start=11,end=25,slots=own)])
        with patch.object(runner,'targets',return_value=(changed,{},3)):
            with self.assertRaisesRegex(RuntimeError,'第 11 局.*第 1 位'):
                runner.validate_range(data,{},11,25)
            with patch.object(runner,'Device') as device:
                step=dict(data['steps'][0],**runner.batchcfg.options(data,data['steps'][0],{}))
                with self.assertRaisesRegex(RuntimeError,'第 1 位'):
                    runner.prepare(step,{},lambda s:None,lambda:False)
                device.assert_not_called()
            del data['_strict_slots']
            self.assertEqual(runner.validate_range(data,{},11,25),([],False))
