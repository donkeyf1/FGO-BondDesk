"""Recreate the reported end-of-segment and in-flight transitions without a game device."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch, Mock
import bridge
import watch


class StartupList(TestCase):
    def test_return_to_team_no_commit(self):
        import engine
        for page in ('sv','ce','reward'):
            dev=Mock()
            dev.snap.return_value=(None,None,page)
            end=(None,None,'confirm')
            dev.act.side_effect=[end] if page=='sv' else [(None,None,'dialog'),end]
            self.assertIs(engine._entry_frame(dev),end)
            self.assertEqual([c.args[1] for c in dev.act.call_args_list],
                             [(87,40)]+([] if page=='sv' else [(439,561)]))

    def test_do_not_act_on_unknown_or_save_edit(self):
        import engine
        dev=Mock()
        for page in ('confirm','edit','transfer',None,'dialog'):
            dev.snap.return_value=(None,None,page)
            self.assertEqual(engine._entry_frame(dev)[2],page)
        dev.act.assert_not_called()
        dev.snap.return_value=(None,None,'sv')
        dev.act.return_value=(None,None,'edit')
        with self.assertRaisesRegex(RuntimeError,'未保存'):
            engine._entry_frame(dev)
        self.assertEqual(dev.act.call_count,1)

    def test_close_only_with_unchanged_page_and_idle_bbc(self):
        import engine,device
        dev=device.Device(Mock(),lambda:False)
        dev.snap=Mock(return_value=(None,None,'sv'))
        dev.peek=Mock(return_value=(None,None,'confirm'))
        dev.guard=Mock()
        dev.run=Mock()
        with self.assertRaisesRegex(RuntimeError,'页面发生'):
            engine._entry_frame(dev)
        dev.guard.side_effect=RuntimeError('BBC 运行中')
        with self.assertRaisesRegex(RuntimeError,'BBC 运行中'):
            engine._entry_frame(dev)
        dev.run.assert_not_called()


class Restore(TestCase):
    def setUp(self):
        self.original=dict(server='CH',assistIdx=1,servant_3_name='乙',fullFriendshipStop=0)
        self.temp=dict(self.original,servant_3_name='甲',fullFriendshipStop=1,ignoreFriendship='1234')
        self.dev=NS(expected=self.original,cancelled=lambda:False,log=Mock())
        self.sleep=self.enterContext(patch('bridge.time.sleep'))
        self.req=self.enterContext(patch.object(bridge,'_request'))
        self.read=self.enterContext(patch.object(bridge,'bbc_idle'))
        self.free=dict(version=1,capable=True,idle=True,capColumn=True)
        self.held=dict(self.free,idle=False)
        self.rejected=bridge._ReleaseRejected('busy')

    def scope(self):
        return bridge.temporary_team(self.dev,self.original,{'servant_3_name':'甲'},cap_column=5)

    def test_busy_then_restore_same_token_no_battle(self):
        self.req.side_effect=[self.free,{},self.rejected,self.held,self.held,{}]
        self.read.side_effect=[self.original,self.temp,bridge._Busy(),self.temp,self.original]
        with self.scope():pass
        calls=self.req.call_args_list
        self.assertEqual([r.args[0] for r in calls],['bond_slots_status','bond_slots_bind','bond_slots_release',
            'bond_slots_status','bond_slots_status','bond_slots_release'])
        self.assertEqual(calls[1].args[1]['token'],calls[2].args[1]['token'])
        self.assertEqual(calls[-1],calls[2])

    def test_lost_reply_with_released_lease_and_correct_config(self):
        for failure in (bridge.ReadInterrupted('lost'),RuntimeError('old companion failure')):
            self.req.reset_mock()
            self.req.side_effect=[self.free,{},failure,self.free]
            self.read.side_effect=[self.original,self.temp,self.original]
            with self.scope():pass
            self.assertEqual(self.req.call_count,4)

    def test_delayed_readback_no_repeat_writes(self):
        self.req.side_effect=[self.free,{},{}]
        self.read.side_effect=[self.original,self.temp,self.temp,self.original]
        with self.scope():pass
        self.assertEqual(self.req.call_count,3)

    def test_changed_config_not_overwritten_or_logged_in_full(self):
        edited=dict(self.original,servant_3_name='私人字段',customSecret='abc')
        self.req.side_effect=[self.free,{},self.rejected,self.free,self.free]
        self.read.side_effect=[self.original,self.temp,edited,edited]
        with self.assertRaisesRegex(RuntimeError,'第 4 位从者'):
            with self.scope():pass
        self.assertNotIn('私人字段',str(self.dev.log.mock_calls))
        self.assertNotIn('customSecret',str(self.dev.log.mock_calls))
        self.assertEqual(self.req.call_count,5)

    def test_cancel_and_unknown_owner(self):
        self.req.side_effect=[self.free,{},bridge._ReleaseRejected('owner')]
        self.read.side_effect=[self.original,self.temp]
        with self.assertRaisesRegex(RuntimeError,'临时记录已更换'):
            with self.scope():pass
        self.req.side_effect=[self.free,{},self.rejected,self.held]
        self.read.side_effect=[self.original,self.temp,bridge._Busy()]
        with self.assertRaisesRegex(RuntimeError,'未能确认'):
            with self.scope():self.dev.cancelled=lambda:True
        self.sleep.assert_not_called()

    def test_script_response_lost(self):
        self.req.side_effect=[bridge.ReadInterrupted('lost'),self.free]
        self.read.side_effect=[self.original]
        bridge._finish_override(self.dev,'script','x'*32,self.original,self.temp,True)
        self.assertEqual([c.args[0] for c in self.req.call_args_list],['bond_script_release','bond_script_status'])


class Batch(TestCase):
    @staticmethod
    def state(left,active=True):
        return dict(device_running=active,battle_settings=dict(run_times=left,battle_type_index=0))

    def replay(self,count,blip=False,changed=False,popup=False):
        cfg=dict(server='CH',assistIdx=1,servant_1_name='原')
        dev=NS(expected=cfg,bbc_active=False,snap=Mock())
        trace=[]
        for left in range(count,0,-1):
            trace.append((self.state(left),'battle'))
            if left==count and blip:
                trace.append((self.state(left,False),'unknown'))
                trace.append((self.state(left),'battle'))
            trace.append((self.state(left-1,left>1),'loot'))
        if popup:
            trace[:0]=[(dict(self.state(count),popup_queue_size=1),'unknown')]*4
            self.enterContext(patch.object(watch.time,'monotonic',side_effect=iter(range(0,1000,6))))
        dev.snap.side_effect=[(None,k,None) for _,k in trace]
        log=Mock()
        wins=[]
        with patch.object(bridge,'start_batch',side_effect=lambda n,c,send:send()) as start, \
             patch.object(bridge,'_request',return_value=dict(config={} if changed else cfg)) as request, \
             patch.object(bridge,'stop') as stop,patch('time.sleep'), \
             patch.object(bridge,'state',side_effect=[s for s,_ in trace]), \
             patch.object(watch.rv,'detect_frame',side_effect=lambda k:dict(kind=k,evidence=k,proof=True)):
            try:
                result=watch.launch(dev,count,log,lambda n,msg:wins.append(n),lambda:False)
            finally:
                start.assert_called_once()
                stop.assert_not_called()
                self.assertEqual(request.call_count,int(blip))
                if changed:self.assertTrue(dev.bbc_active)
        self.assertEqual(wins,list(range(1,count+1)))
        self.assertEqual(result.won,count)
        if popup:self.assertEqual(sum('待处理弹窗' in call.args[0] for call in log.call_args_list),1)

    def test_popup_observe_only(self):
        self.replay(1,popup=True)

    def test_verified_reward_only_interrupts_custom_batch(self):
        for left,custom,can_resume in [(2,True,True),(1,True,True),(0,True,False),(1,False,False)]:
            wins=[]
            dev=NS(expected={'fullFriendshipStop':1},snap=Mock(return_value=(None,'page',None)))
            battle=dict(kind='battle',proof=True,evidence='battle')
            reward=dict(kind='victory',proof=True,evidence='upgrade',bond_reward=True)
            with self.subTest(left=left,custom=custom), patch.object(bridge,'start_batch',side_effect=lambda n,c,send:send()), \
                 patch.object(bridge,'stop') as stop,patch('time.sleep'), \
                 patch.object(watch.time,'monotonic',side_effect=iter(range(0,200,2))), \
                 patch.object(bridge,'state',side_effect=[self.state(2)]*3+[self.state(left,False)]*15), \
                 patch.object(watch.rv,'detect_frame',side_effect=[battle]+[reward]*18):
                def run():
                    return watch.launch(dev,2,Mock(),lambda n,msg:wins.append(n),lambda:False,custom_runs=custom)
                if can_resume:self.assertTrue(run().reward_stop)
                else:
                    with self.assertRaisesRegex(RuntimeError,'只核实到'):run()
                self.assertEqual(wins,[1])
                stop.assert_not_called()

    def test_card_after_settlement_can_resume_but_never_counts_as_result(self):
        import navigation
        battle=dict(kind='battle',proof=True,evidence='battle')
        victory=dict(kind='victory',proof=True,evidence='victory')
        unknown=dict(kind='unknown',proof=False,evidence='')
        for card,paid,left,resume in [(navigation.CE_SHOW,True,1,True),
                (navigation.CE_INFO,True,2,True),(None,True,1,False),
                (navigation.CE_SHOW,False,2,False),(navigation.CE_INFO,True,0,False)]:
            wins=[]
            dev=NS(expected={'fullFriendshipStop':1},snap=Mock(return_value=(None,'page',None)))
            with self.subTest(card=card,paid=paid,left=left), \
                 patch.object(bridge,'start_batch',side_effect=lambda n,c,send:send()), \
                 patch.object(bridge,'stop') as stop,patch('time.sleep'), \
                 patch.object(watch.time,'monotonic',side_effect=iter(range(0,200,2))), \
                 patch.object(bridge,'state',side_effect=[self.state(2)]*3+[self.state(left,False)]*15), \
                 patch.object(navigation,'bond_card_action',return_value=(card,(0,0)) if card else None), \
                 patch.object(watch.rv,'detect_frame',side_effect=[battle]+[victory if paid else unknown]*2+[unknown]*16):
                def run():
                    return watch.launch(dev,2,Mock(),lambda n,msg:wins.append(n),lambda:False,custom_runs=True)
                if resume:self.assertTrue(run().reward_stop)
                else:
                    with self.assertRaisesRegex(RuntimeError,'只核实到'):run()
                self.assertEqual(wins,[1] if paid else [])
                stop.assert_not_called()

    def test_32_and_14_ended_and_25_flickered(self):
        self.replay(32)
        self.replay(14)
        self.replay(25,True)

    def test_no_reattach_after_different_config_or_counter_reset(self):
        with self.assertRaisesRegex(RuntimeError,'编成或次数不符'):self.replay(25,True,True)
        tracker=watch.Evidence(25)
        tracker.won=10
        self.assertFalse(watch._same_batch(None,tracker,self.state(15)['battle_settings'],self.state(25),None,None))
