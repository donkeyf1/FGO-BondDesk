"""Exercise real batch accounting with in-memory BBC and isolated progress files."""
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import bbc_embers
import bridge
import embers
import engine
import navigation
import overflow
import rotation_host
import watch

if __package__:
    from . import test_batchcfg as fixture
else:
    import test_batchcfg as fixture


class ResumeAfterOverflow(TestCase):
    def setUp(self):
        self.monitor=watch.launch
        self.lab=fixture.Switch()
        self.addCleanup(self.lab.doCleanups)
        self.lab.setUp()
        self.lab.mock(rotation_host.dc,'status',return_value={'ocr':True})
        self.version=self.lab.mock(bbc_embers,'check_version')
        self.policy=dict(mode='store',stars=[5],nativeBBC=True,limit=0,authorized=False)
        self.plan,preview=self.lab.prep(embers=self.policy)
        self.assertEqual(preview['embers'],self.policy)
        self.version.assert_called_once_with()
        self.version.reset_mock()
        self.cleaned=[]
        self.handle=embers.handle
        self.clean=self.lab.mock(embers,'handle',side_effect=self.cleanup_inventory)

    def cleanup_inventory(self,dev,bundle,step,cfg):
        self.assertFalse(bridge.state()['device_running'])
        self.assertEqual(cfg,dev.guard())
        self.assertNotIn('slots',[kind for kind,*_ in self.lab.leases])
        info=engine.resume_info(bundle)
        self.assertEqual(info['state'],'paused')
        self.assertFalse(info['pending'])
        self.cleaned.append(info['next'])

    def tearDown(self):
        self.assertEqual(self.lab.leases,[])
        self.assertEqual(self.lab.live,fixture.strategy())

    def test_old_ui_cannot_request_storage_sale_or_training(self):
        for mode,limit in [('store',63),('sell',105),('both',0),('train',0)]:
            old=dict(mode=mode,stars=[5],limit=limit,authorized=mode in ('sell','both'))
            with self.subTest(mode=mode),self.assertRaisesRegex(RuntimeError,'处理方式已更新'):
                self.lab.prep(embers=old,training=[dict(id=800100,level=90)] if mode=='train' else [])
        self.version.assert_not_called()
        self.clean.assert_not_called()
        watch.launch.assert_not_called()

    def test_native_authorizations_checked_before_connecting(self):
        target=[dict(id=800100,level=90)]
        for opts,training in [(self.policy,target),(dict(self.policy,trainAuthorized=True),[]),
                              (dict(self.policy,mode='sell',stars=[3],qpOverflow=False),[])]:
            with self.subTest(opts=opts),self.assertRaisesRegex(RuntimeError,'授权|同意'):
                self.lab.prep(embers=opts,training=training)
        self.version.assert_not_called()
        self.clean.assert_not_called()
        watch.launch.assert_not_called()

    def test_old_bbc_cannot_fall_back_to_legacy_cleanup(self):
        self.version.side_effect=RuntimeError('旧版 BBC')
        with self.assertRaisesRegex(RuntimeError,'旧版 BBC'):
            self.lab.prep(embers=self.policy)
        self.version.assert_called_once_with()
        self.clean.assert_not_called()
        watch.launch.assert_not_called()

    def test_partial_commit_full_then_only_remaining_runs(self):
        # Watch sees a real battle/loot transition and a full-dialog handoff.
        # The second batch must start at two, not repeat the confirmed battle.
        self.plan['steps']=[dict(self.plan['steps'][0],end=3)]
        attempts=[]
        def batch(dev,n,log,commit,cancelled,**kw):
            attempts.append(n)
            if len(attempts)>1:
                self.assertEqual(attempts,[3,2])
                for k in (1,2):commit(k,'loot')
                return SimpleNamespace(won=2,capped=False)
            frames=['battle','loot','unknown']
            active=[dict(device_running=True,battle_settings=dict(battle_type_index=0,run_times=k))
                    for k in (3,2,2)]
            with ExitStack() as ctx:
                stub=lambda *a,**kw:ctx.enter_context(patch.object(*a,**kw))
                stub(bridge,'start_batch',side_effect=lambda n,cfg,send,**kw:send())
                stub(bridge,'state',side_effect=active[:2]+[dict(active[2],device_running=False)]*4)
                stop=stub(bridge,'stop')
                stub(watch.rv,'detect_frame',side_effect=[
                    dict(kind=k,proof=k=='loot',evidence=k) for k in frames])
                stub(overflow,'_buttons',return_value=[True])
                stub(overflow,'detect',return_value=True)
                ctx.enter_context(patch('time.sleep'))
                try:
                    return self.monitor(dev,n,log,commit,cancelled,**kw)
                finally:
                    stop.assert_not_called()
        watch.launch.side_effect=batch
        self.lab.execute(self.plan)
        self.assertEqual(attempts,[3,2])
        self.assertEqual(self.cleaned,[2])
        self.assertEqual(self.lab.counters,[2,3,4])
        self.assertTrue(navigation.back_to_team.call_args.kwargs['verified_list'])
        self.assertEqual(engine.resume_info(self.plan)['state'],'done')

    def test_bound_script_interruption_restores_before_retry(self):
        def batch(*args,**kw):
            if watch.launch.call_count==2:raise overflow.Full(0)
            return self.lab.launch(*args,**kw)
        watch.launch.side_effect=batch
        self.lab.execute(self.plan)
        self.assertEqual(self.cleaned,[2])
        self.assertEqual(self.lab.counters,[2,3,4])
        self.assertEqual([a[1] for a in self.lab.actions if a[0]=='assist'],[1,2,2,3])
        self.assertTrue(navigation.back_to_team.call_args_list[1].kwargs['verified_list'])

    def test_no_second_cleanup_at_same_run(self):
        watch.launch.side_effect=overflow.Full(0)
        with self.assertRaisesRegex(RuntimeError,'同一局再次'):
            self.lab.execute(self.plan)
        self.assertEqual(self.cleaned,[1])
        self.assertEqual(watch.launch.call_count,2)
        self.assertFalse(self.lab.counters)
        self.assertEqual(engine.resume_info(self.plan)['next'],1)

    def test_failed_cleanup_pauses_at_unplayed_run(self):
        self.clean.side_effect=RuntimeError('未能核实种火')
        def batch(*args,**kw):
            if watch.launch.call_count==2:raise overflow.Full(0)
            return self.lab.launch(*args,**kw)
        watch.launch.side_effect=batch
        with self.assertRaisesRegex(RuntimeError,'未能核实种火'):
            self.lab.execute(self.plan)
        info=engine.resume_info(self.plan)
        self.assertEqual((info['next'],info['state'],info['pending']),(2,'paused',False))
        self.assertEqual(self.lab.counters,[2])
        self.clean.assert_called_once()
        self.assertEqual(watch.launch.call_count,2)

    def test_uncommitted_bbc_count_never_credited(self):
        watch.launch.side_effect=overflow.Full(1)
        with self.assertRaisesRegex(RuntimeError,'满仓时局数'):
            self.lab.execute(self.plan)
        self.clean.assert_not_called()
        info=engine.resume_info(self.plan)
        self.assertEqual((info['next'],info['state'],info['pending']),(1,'uncertain',True))
        self.assertFalse(self.lab.counters)

    def test_before_first_battle_rechecks_quest(self):
        self.lab.mock(overflow,'detect',side_effect=[True,False,False])
        self.lab.execute(self.plan)
        self.assertEqual(self.cleaned,[1])
        self.assertTrue(navigation.back_to_team.call_args_list[0].kwargs['verified_list'])
        self.assertEqual(self.lab.counters,[2,3,4])

    def test_inventory_dialog_while_navigating_to_next_stage(self):
        back=navigation.back_to_team
        original=back.side_effect
        def navigate(dev,quest,step,cfg,**kwargs):
            if back.call_count==1:
                self.assertEqual(self.lab.counters,[2])
                self.assertEqual(step['start'],2)
                raise overflow.Full(0)
            return original(dev,quest,step,cfg,**kwargs)
        back.side_effect=navigate
        self.lab.execute(self.plan)
        self.assertEqual(self.cleaned,[2])
        self.assertEqual(back.call_count,3)
        self.assertTrue(back.call_args_list[1].kwargs['verified_list'])
        self.assertEqual([a[1] for a in self.lab.actions if a[0]=='assist'],[1,2,3])
        self.assertEqual(self.lab.counters,[2,3,4])
        self.assertEqual(watch.launch.call_count,3)
        self.assertEqual(engine.resume_info(self.plan)['state'],'done')

    def test_default_stop_leaves_full_dialog_intact(self):
        plan,preview=self.lab.prep()
        self.assertEqual(preview['embers']['mode'],'stop')
        self.version.assert_not_called()
        self.clean.side_effect=self.handle
        dismiss=self.lab.mock(overflow,'dismiss')
        watch.launch.side_effect=overflow.Full(0)
        with self.assertRaisesRegex(RuntimeError,'满仓'):
            self.lab.execute(plan)
        dismiss.assert_not_called()
        navigation.back_to_team.assert_not_called()
        self.assertEqual(watch.launch.call_count,1)
        self.assertFalse(self.lab.counters)
        info=engine.resume_info(plan)
        self.assertEqual((info['next'],info['state'],info['pending']),(1,'paused',False))
