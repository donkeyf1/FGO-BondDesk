"""Offline stage, progress and compatibility tests. No emulator, BBC or real account."""
from contextlib import ExitStack, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import numpy as np

import bbc_assist
import bridge
import device
import engine
import lantern
import navigation
import rotation_host as host
import runner
import stagegoals
import watch


def step(first, last):
    slots = [dict(id=str(i), name='member'+str(i)) for i in range(1, 6)]
    slots.insert(1, dict(id='', name='助战'))
    return dict(start=first, end=last, slots=slots, tea=False)


TEAM = dict(same=True, target_ids=['@support','2','1','3','5','4'], support=1)
EVENT = dict(id=1, name='member1', afterRun=7, level=12, count=1)


class Targets(TestCase):
    def test_stage_and_all_feeds_must_match(self):
        b = dict(steps=[step(1, 7)], feeds=[EVENT])
        def check(targets):
            return stagegoals.validate(b, [dict(end=7, targets=targets)])
        self.assertEqual(check([[1, 11], [2, 10]]), {7: {1: 11, 2: 10}})
        for targets in ([[6, 10]], [[2, 10]], [[1, 12]], [[1, 11], [1, 11]]):
            with self.assertRaises(RuntimeError):
                check(targets)

    @patch('stagegoals.templates', return_value=())
    @patch('stagegoals.bond_page', return_value=True)
    def test_actual_slots_and_two_samples(self, page, templates):
        s = step(1, 7)
        order = stagegoals.columns(s, TEAM)
        self.assertEqual(order, [1, 0, 2, 4, 3])
        d = stagegoals.CapDetector(s, order, {1: 11, 4: 15})
        self.assertEqual(d.indices, [1, 4])
        frame = np.zeros((720, 1280, 3), np.uint8)
        with patch('stagegoals.matches', side_effect=lambda a, r: a.any()):
            frame[523, 150] = 1  # non-target
            self.assertFalse(d.see(frame))
            frame[523, 370] = 1
            self.assertFalse(d.see(frame))
            frame[523, 1040] = 1
            self.assertFalse(d.see(frame))
            self.assertTrue(d.see(frame))

    def test_bbc_build_change_creates_an_independent_companion(self):
        with TemporaryDirectory() as folder:
            maa = Path(folder)
            src = maa/'BBchannel/dist/BBchannel64'
            src.mkdir(parents=True)
            server = src/'bbc_tcp_server.py'
            server.write_bytes(b'# local fixture\n')
            exe = src/'BBchannel.exe'
            exe.write_bytes(b'first')
            versions = {bbc_assist.digest(exe): '3.90'}
            adapter=src/'_ctypes.pyd'
            adapter.write_bytes(b'fixture')
            with (patch.object(bbc_assist,'VERSIONS',versions),
                  patch.object(bbc_assist,'SERVERS',{bbc_assist.digest(server):'fixture'}),
                  patch.object(bbc_assist,'ADAPTER',{adapter.name:bbc_assist.digest(adapter)})):
                old, _ = bbc_assist.prepare(maa)
                exe.write_bytes(b'updated')
                with self.assertRaises(ValueError):
                    bbc_assist.prepare(maa)
                versions[bbc_assist.digest(exe)] = '3.96'
                new, _ = bbc_assist.prepare(maa)
                self.assertNotEqual(old, new)
                self.assertEqual(old.read_bytes(), b'first')
                self.assertEqual(new.read_bytes(), b'updated')
                self.assertEqual(server.read_bytes(), b'# local fixture\n')
                server.write_bytes(b'other')
                with self.assertRaises(ValueError):
                    bbc_assist.prepare(maa)

    def test_watcher_leaves_stop_to_bbc_after_confirmed_victory(self):
        dev = Mock(expected={})
        dev.snap.side_effect = [(None, 'battle', None), (None, 'victory', None), (None, 'loot', None)]
        dev.peek.return_value = (None, 'victory', None)
        state = dict(device_running=True, battle_settings=dict(run_times=5, battle_type_index=0))
        idle = dict(device_running=False)
        read = lambda name: dict(kind=name, proof=name=='victory', evidence=name)
        detector = Mock()
        detector.see.side_effect = [False, True]
        commit = Mock()
        with patch.object(bridge, 'start_batch', side_effect=lambda n,c,send,**kw:send()), \
             patch.object(bridge, 'state', side_effect=[state,state,state,idle,idle]), \
             patch.object(bridge, 'stop') as stop, patch.object(watch.rv, 'detect_frame', side_effect=read), \
             patch('time.sleep'):
            result = watch.launch(dev, 5, Mock(), commit, lambda: False, detector=detector)
        stop.assert_not_called()
        commit.assert_called_once_with(1,'victory',None)
        self.assertTrue(result.capped)
        self.assertEqual(result.won,1)


    def test_lost_max_requests_level_check_only_after_bbc_stops_on_experience(self):
        self.check_lost_max(False)
        self.check_lost_max(True)

    def check_lost_max(self, reward):
        import itertools
        dev = Mock(expected={'fullFriendshipStop':1})
        dev.snap.side_effect = [(None, 'battle', None)]+[(None, 'victory', None)]*30
        dev.peek.return_value = (None, 'victory', None)
        state = dict(device_running=True, battle_settings=dict(run_times=5, battle_type_index=0))
        idle = dict(state,device_running=False)
        read = lambda name: dict(kind=name, proof=name=='victory', evidence=name, bond_reward=reward)
        detector = Mock()
        detector.see.return_value=False
        commit = Mock()
        with patch.object(bridge,'start_batch',side_effect=lambda n,c,send,**kw:send()), \
             patch.object(bridge,'state',side_effect=[state]*3+[idle]*20), \
             patch.object(bridge,'stop') as stop,patch.object(watch.rv,'detect_frame',side_effect=read), \
             patch.object(navigation,'experience_page',return_value=not reward), \
             patch('time.sleep'),patch('time.monotonic',side_effect=itertools.count()):
            result=watch.launch(dev,5,Mock(),commit,lambda:False,detector=detector)
        self.assertTrue(result.needs_cap_check)
        self.assertFalse(result.capped)
        stop.assert_not_called()
        commit.assert_called_once_with(1,'victory',None)

    def test_gold_bond_reward_is_a_postbattle_page_not_a_second_clear(self):
        a=np.zeros((720,1280,3),np.uint8)
        def paste(name,x,y):
            t=navigation.REF[name]
            a[y:y+len(t),x:x+len(t[0])]=t
        paste('bondMessage',698,324)
        self.assertFalse(navigation.rv.bond_reward(a))
        paste('resultTitle',526,32)
        self.assertTrue(navigation.rv.bond_reward(a))
        self.assertEqual(navigation._action(a,{}),('确认牵绊等级提升奖励',(641,641)))
        reward=navigation.rv.detect_frame(a)
        self.assertEqual((reward['kind'],reward['proof']),('victory',True))
        tracker=watch.Evidence(3)
        tracker.accept(dict(kind='battle',proof=False))
        for _ in range(5):tracker.accept(reward)
        self.assertEqual(tracker.won,1)
        self.assertFalse(tracker.capped)

    def test_check_level_does_not_open_a_cap(self):
        member={'id':'1','name':'test'}
        with patch.object(lantern,'ispage',return_value=True),patch.object(lantern,'read') as read, \
             patch.object(lantern,'press') as tap:
            read.return_value=[('test',.99),('test',.99),('11/11',.99),('11/12',.99)]
            lantern.capped_level(None,member,11)
            with self.assertRaises(RuntimeError):lantern.capped_level(None,member,12)
            with self.assertRaises(RuntimeError):lantern.capped_level(None,dict(member,name='b'),11)
            tap.assert_not_called()


class Workflow(TestCase):
    def run_stage(self, feed=False, auto=False, last=9, early=True, capped=True, check=False):
        with ExitStack() as ctx:
            def mock(obj, name, **kw):
                return ctx.enter_context(patch.object(obj, name, **kw))
            store=Path(ctx.enter_context(TemporaryDirectory()))
            ctx.enter_context(patch.object(engine, 'STORE', store/'save'))
            ctx.enter_context(patch.object(host.pd, 'DATA', store/'data'))
            mock(engine,'exclusive',return_value=nullcontext())
            mock(engine,'verify_launch')
            mock(engine,'validate',return_value='gold')
            mock(engine,'after_batch',return_value={})
            mock(bridge,'select_device')
            mock(bridge,'assist_ready')
            mock(bridge,'settings',return_value=dict(apple_type='gold'))
            mock(bridge,'state',return_value=dict(device_running=False))
            counts=mock(bridge,'set_count')
            dev=Mock()
            dev.guard.return_value={}
            dev.snap.return_value=(None,None,'confirm')
            mock(device,'Device',return_value=dev)
            mock(navigation,'assist_page',return_value=False)
            back=mock(navigation,'back_to_team')
            mock(runner,'targets')
            prepared=mock(runner,'prepare',return_value=TEAM)
            mock(stagegoals,'CapDetector')
            mock(lantern,'to_list')
            handle=mock(lantern,'handle')
            verify=mock(lantern,'check_caps')
            def batch(dev,n,log,commit,cancelled,detector=None,**kw):
                done=bool(detector and capped)
                won=3 if done else n
                for j in range(1,won+1):
                    commit(j,'victory')
                return SimpleNamespace(won=won,capped=done and not check,needs_cap_check=done and check)
            mock(watch,'launch',side_effect=batch)
            b=dict(quest=dict(name='mock',bond=100), steps=[step(1,7),step(8,9)],
                   feeds=[EVENT] if feed else [], runs=9, _end_on_cap=early, _goals={7:{1:11}})
            k=engine.key(b)
            b['_cut']=lambda *args:host.save_cut(k,*args)
            progress=lambda n:host.save_run(k,n-1,n-1)
            msg=engine.run('auto',b,1,last,'127.0.0.1:5555',Mock(),lambda:False,progress,
                           lanterns=dict(profile='fixture',remain=1) if auto else None)
            saved=engine.resume_info(b)
            hist=host.history(k)
            self.assertEqual(prepared.call_count,counts.call_count)
            self.assertEqual(back.call_count,counts.call_count-1+int(check))
            self.assertEqual(verify.call_count,int(check))
            if handle.called:self.assertEqual(handle.call_args.args[2],[EVENT])
            if hist.get('cuts'):
                with self.assertRaises(RuntimeError):host.save_run(k,4,4)
            return saved,hist,[c.args[0] for c in counts.call_args_list],handle.call_count,msg

    def test_missing_max_checked_then_next_stage_or_planned_feed(self):
        for feed in (True,False):
            saved,hist,counts,feeds,msg=self.run_stage(check=True,feed=feed,auto=feed)
            self.assertEqual((saved['next'],hist['intervals'],counts,feeds),(10,[[1,3],[8,9]],[7,2],int(feed)))

    def test_no_feed_changes_teams(self):
        saved,hist,counts,feeds,msg=self.run_stage()
        self.assertEqual((saved['next'],hist['intervals'],counts,feeds),(10,[[1,3],[8,9]],[7,2],0))
        self.assertEqual(hist['cuts'],[dict(after=3,end=7,targets=[[1,11]])])
        self.assertIn('实刷 5 局',msg)

    def test_pause_for_manual_dreamfire(self):
        saved,hist,counts,feeds,msg=self.run_stage(feed=True)
        self.assertTrue(saved['pending'])
        self.assertEqual((saved['state'],saved['next'],counts,feeds),('feeds',8,[7],0))

    def test_auto_dreamfire_before_second_batch(self):
        saved,hist,counts,feeds,msg=self.run_stage(feed=True,auto=True)
        self.assertEqual((saved['state'],counts,feeds),('done',[7,2],1))
        self.assertEqual(hist['intervals'],[[1,3],[8,9]])

    def test_stop_after_stage_and_respect_shorter_range(self):
        saved,hist,counts,feeds,msg=self.run_stage(last=7)
        self.assertEqual((saved['next'],counts,feeds),(8,[7],0))
        saved,hist,counts,feeds,msg=self.run_stage(last=5,feed=True,auto=True)
        self.assertEqual((saved['next'],counts,feeds),(8,[5],0))

    def test_no_early_stop_without_proof_or_permission(self):
        for opts in (dict(early=False),dict(capped=False)):
            saved,hist,counts,feeds,msg=self.run_stage(**opts)
            self.assertNotIn('cuts',hist)
            self.assertEqual((hist['intervals'],counts,feeds),([[1,9]],[7,2],0))

