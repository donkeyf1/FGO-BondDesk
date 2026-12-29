"""Offline stage, progress and compatibility tests. No emulator, BBC or real account."""
from contextlib import ExitStack, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch, call
from threading import Event
import numpy as np

import bbc_assist
import bridge
import device
import engine
import lantern
import lantern_picker
import navigation
import rotation_host as host
import runner
import sortie
import stagegoals
import watch
from battle_rewards import BattleRewards
from settlement import Settlement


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
            self.assertEqual(d.confirmed,{1})
            self.assertTrue(d.see(frame))
            self.assertEqual(d.confirmed,{1,4})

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

    def test_bbc_partial_stop_never_counts_the_others(self):
        import itertools
        dev=Mock(expected={'fullFriendshipStop':1})
        dev.snap.side_effect=[(None,'battle',None)]+[(None,'victory',None)]*8
        dev.peek.return_value=(None,'victory',None)
        state=dict(device_running=True,battle_settings=dict(run_times=5,battle_type_index=0))
        detector=Mock(track_partial=True,confirmed={4})
        detector.see.return_value=False
        with ExitStack() as ctx:
            ctx.enter_context(patch.object(bridge,'start_batch',side_effect=lambda n,c,send:send()))
            ctx.enter_context(patch.object(bridge,'state',side_effect=[state]*3+[dict(state,device_running=False)]*5))
            stop=ctx.enter_context(patch.object(bridge,'stop'))
            ctx.enter_context(patch.object(watch.rv,'detect_frame',side_effect=lambda k:dict(kind=k,proof=k=='victory',evidence=k)))
            ctx.enter_context(patch('time.sleep'))
            ctx.enter_context(patch('time.monotonic',side_effect=itertools.count()))
            tracker=watch.launch(dev,5,Mock(),Mock(),lambda:False,detector=detector)
            self.assertEqual((tracker.won,tracker.capped,tracker.partial_caps),(1,False,{4}))
            stop.assert_not_called()

    def test_partial_list_cannot_confirm_a_fifteen_or_a_missing_servant(self):
        dev=Mock()
        with ExitStack() as ctx:
            for key in ['route','press','wait','_prepare_people','capped_level']:
                ctx.enter_context(patch.object(lantern,key))
            ctx.enter_context(patch.object(navigation,'checked_card'))
            ctx.enter_context(patch.object(navigation,'last_quest',return_value=True))
            ctx.enter_context(patch.object(lantern,'ispage',return_value=True))
            ctx.enter_context(patch.object(lantern_picker,'select',side_effect=[(87,137),lantern.NotEligible('missing')]))
            ids=lantern.check_caps(dev,{},step(1,7),{1:11,2:15,4:10},allow_partial=True)
            self.assertEqual(ids,{1})
            lantern.capped_level.assert_called_once()
            with self.assertRaises(RuntimeError):lantern.check_caps(dev,{},step(1,7),{2:15},allow_partial=True)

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

    def test_covered_title_and_multiple_rewards(self):
        rv=navigation.rv
        a=np.zeros((720,1280,3),np.uint8)
        a[324:364,698:978]=navigation.REF['bondMessage']
        for x,y,t in [(836,396,rv._LEVEL_MARK),(1000,384,rv._LEVEL_ARROW)]:
            self.assertFalse(rv.bond_reward(a))
            for j,row in enumerate(t):
                for i,count in enumerate(row):
                    for n in range(int(count)):
                        a[y+4*j+n//4,x+4*i+n%4]=(0,200,244)
        self.assertTrue(rv.bond_reward(a))
        self.assertEqual(navigation.bond_card_action(a)[0],navigation.BOND_UP)
        team=dict(slots=[dict(id='1',name='甲'),dict(id='2',name='乙')])
        with patch.object(stagegoals,'templates',return_value=()):
            det=stagegoals.CapDetector(team,[0,1],{1:11,2:15})
        tr=watch.Evidence(2)
        tr.accept(dict(kind='battle',proof=False))
        for name,lv,done in [('甲',11,False),('甲',11,False),('丙',15,False),('乙',14,False),('乙',15,True)]:
            text=f'从者币（{name}）×50获得'
            data=[(str(lv-1),[1,1]),(str(lv),[1,1]),(text,[1]*len(text))]
            with patch.object(lantern,'read',return_value=data):
                self.assertEqual(det.reward(a,Mock()),done)
            tr.accept(rv.detect_frame(a))
        self.assertEqual(tr.won,1)

    def test_check_level_does_not_open_a_cap(self):
        member={'id':'1','name':'test'}
        with patch.object(lantern,'ispage',return_value=True),patch.object(lantern,'read') as read, \
             patch.object(lantern,'portrait_match',side_effect=lambda a,sid:.97 if sid=='1' else .1),patch.object(lantern,'press') as tap:
            read.return_value=[('11/11',.99),('11/12',.99)]
            lantern.capped_level(None,member,11)
            with self.assertRaises(RuntimeError):lantern.capped_level(None,member,12)
            with self.assertRaises(RuntimeError):lantern.capped_level(None,dict(member,id='2'),11)
            tap.assert_not_called()


class LevelCalibration(TestCase):
    def setUp(self):
        self.step = step(1, 40)
        self.image = np.zeros((720, 1280, 3), np.uint8)
        for name, x, y in [('bondMessage',698,324), ('resultTitle',526,32)]:
            tile = navigation.REF[name]
            self.image[y:y+len(tile), x:x+len(tile[0])] = tile
        self.record = Mock()
        self.log = Mock()
        self.dev = Mock()

    @staticmethod
    def text(name, level):
        text = f'从者币（{name}）×50获得'
        return [(str(level-1), [1,1]), (str(level), [1,1]), (text, [1]*len(text))]

    def board(self, goals=None):
        detector = None
        if goals:
            with patch.object(stagegoals, 'templates', return_value=()):
                detector = stagegoals.CapDetector(self.step, [0,1,2,3,4], goals)
        batch = Settlement(watch.Evidence(3), Mock(), detector=detector)
        batch.tracker.won = 2
        batch.settled_victory = True
        levels = stagegoals.LevelRecorder(self.step, 31, False, self.record, self.log)
        self.addCleanup(levels.close)
        return BattleRewards(batch, levels=levels)

    def award(self, rewards, owned=True):
        rewards.step(self.dev, self.image, 'victory', armed=True, active=True,
                     owned=owned, log=self.log)

    def test_unambiguous_own_alias_only(self):
        member = self.step['slots'][0]
        member.update(id='4000100',name='Ｕ－奥尔加玛丽')
        value = self.text('奥尔加玛丽·阿尼姆斯菲亚', 13)
        with patch.object(lantern, 'read', return_value=value) as read:
            self.assertEqual(stagegoals.reward_level(self.image,self.step), (4000100,13))
            self.assertIsNone(stagegoals.reward_target(self.image,self.step,{4000100:14}))
            self.step['slots'][2]['name'] = '奥尔加玛丽·阿尼姆斯菲亚'
            self.assertIsNone(stagegoals.reward_level(self.image,self.step))
            for name in ('助战','未上场'):
                read.return_value = self.text(name,12)
                self.assertIsNone(stagegoals.reward_level(self.image,self.step))
            for part in (0,1,2):
                read.return_value = self.text('member5',12)
                read.return_value[part][1][-1] = .52
                self.assertIsNone(stagegoals.reward_level(self.image,self.step))

    def test_targets_and_non_targets_share_ocr_but_only_existing_goals_stop(self):
        rewards = self.board({1:11, 3:15})
        batch = rewards.settlement
        rows = [('member2',12), ('member2',12), ('member3',14), ('member1',11)]
        with patch.object(rewards, '_click', return_value=True), \
                patch.object(lantern,'read',side_effect=[self.text(*r) for r in rows]) as read:
            for _ in rows:
                self.award(rewards)
            rewards.levels.close()
            self.assertEqual(read.call_count, len(rows))
        self.assertEqual(self.record.call_args_list, [call(32,2,12),call(32,3,14),call(32,1,11)])
        self.assertEqual(batch.detector.confirmed, {1})
        self.assertFalse(batch.tracker.capped)
        batch.commit.assert_not_called()

    def test_passive_screen_only_calibrates_and_never_advances(self):
        rewards = self.board({1:11})
        with patch.object(lantern,'read',return_value=self.text('member1',11)), \
                patch.object(rewards, '_click', return_value=False):
            self.award(rewards)
            self.award(rewards)
            rewards.levels.close()
        self.record.assert_called_once_with(32,1,11)
        self.assertFalse(rewards.settlement.tracker.capped)
        self.dev.run.assert_not_called()

    def test_coin_overlay_fallback_calibrates_without_new_cap(self):
        rewards = self.board({1:11})
        old, new, clean = self.text('member1',11)
        raw = ('从者市（member1）×50获得004.203', [])
        self.image[497,700] = (0,180,244)
        self.image[498,700] = (230,230,230)
        with patch.object(lantern,'read',return_value=[old,new,raw,clean]) as ocr, \
                patch.object(rewards,'_click',return_value=True):
            self.award(rewards)
            rewards.levels.close()
            self.assertEqual(ocr.call_count,1)
            sent = ocr.call_args.args[0]
            self.assertFalse(sent[0,0].any())
            self.assertTrue((sent[1,0]==230).all())
        self.record.assert_called_once_with(32,1,11)
        self.assertFalse(rewards.settlement.tracker.capped)
        self.assertFalse(rewards.settlement.detector.confirmed)

    def test_long_coin_name_tight_crop_keeps_roman_numeral_without_new_cap(self):
        name = '诸葛孔明〔埃尔梅罗Ⅱ世〕'
        self.step['slots'][0].update(id='501900',name=name)
        old,new,correct = self.text(name,13)
        raw = self.text(name.replace('Ⅱ','∥'),13)[2]
        weak = self.text(name,13)[2]
        weak[1][weak[0].index('Ⅱ')] = .828
        with patch.object(lantern,'read',return_value=[old,new,raw,weak,correct]) as read:
            self.assertEqual(stagegoals._reward_readings(self.image,self.step,calibrate=True),
                             (None,(501900,13)))
            self.assertIn([0,7,548,46],read.call_args.args[1])
            read.return_value = [old,new,raw,self.text('member2',13)[2],correct]
            self.assertIsNone(stagegoals.reward_level(self.image,self.step))
            read.return_value = [old,new,raw,weak,weak]
            self.assertIsNone(stagegoals.reward_level(self.image,self.step))

    def test_no_goal_no_wait_for_ocr_and_no_unsettled_calibration(self):
        rewards = self.board()
        batch = rewards.settlement
        started, release = Event(), Event()
        def read(frame, *args, **kwargs):
            started.set()
            release.wait(3)
            return self.text('member4',14)
        with patch.object(lantern,'read',side_effect=read) as ocr, patch.object(rewards,'_click',return_value=True) as click:
            self.award(rewards,owned=False)
            batch.settled_victory = False
            self.award(rewards)
            batch.settled_victory = True
            batch.mismatch = 1
            self.award(rewards)
            click.assert_not_called()
            ocr.assert_not_called()
            batch.mismatch = None
            try:
                self.award(rewards)
                self.assertTrue(started.wait(2))
                click.assert_called_once()
                self.record.assert_not_called()
                batch.tracker.won = 3
            finally:
                release.set()
                rewards.levels.close()
        self.record.assert_called_once_with(32,4,14)
        self.assertFalse(batch.tracker.capped)

    def test_extra_batch_uses_previous_settled_run_and_joins_till_last_entry(self):
        run = SimpleNamespace(bundle={'_record_level':self.record},step=self.step,number=34,extra_count=1,
            manage=False,quest={},log=self.log,checkpoint=Mock(),dev=self.dev,cancelled=lambda:False)
        batch = sortie.Batch({}, 2, [], Mock(), extra=True)
        def launch(*args, levels, **kwargs):
            levels.capture(1,self.image)
            levels.capture(2,self.image)
            run.extra_count += 2
            return SimpleNamespace(won=2)
        with patch.object(watch,'launch',side_effect=launch), patch.object(bridge,'state',return_value={'device_running':False}), \
                patch.object(lantern,'read',side_effect=[self.text('member1',11), self.text('member4',12)]):
            sortie._observe(run,batch,2)
        self.assertEqual(self.record.call_args_list, [call(33,1,11),call(33,4,12)])
        self.assertEqual(run.number,34)

    def test_read_or_write_failure_does_not_cancel_battle_or_create_cap(self):
        rewards = self.board({1:15})
        self.record.side_effect = OSError('disk')
        with patch.object(lantern,'read',side_effect=[RuntimeError('ocr'), self.text('member2',13)]), \
                patch.object(rewards,'_click',return_value=True) as click:
            self.award(rewards)
            self.award(rewards)
            rewards.levels.close()
        self.assertEqual(click.call_count, 2)
        self.assertFalse(rewards.settlement.tracker.capped)
        rewards.settlement.commit.assert_not_called()


class Workflow(TestCase):
    def run_stage(self, feed=False, auto=False, last=9, early=True, capped=True, check=False, multi=False):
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
            dev.guard.return_value={'fullFriendshipStop':0} if multi else {}
            cols=[]
            if multi:
                mock(bridge,'slots_ready',return_value={'capColumn':True})
                def bind(dev,cfg,changes,**kw):
                    cols.append(kw.get('cap_column'))
                    return nullcontext(cfg)
                mock(bridge,'temporary_team',side_effect=bind)
                engine.after_batch.return_value=dev.guard.return_value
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
                if multi and len(cols)==1:
                    commit(1,'victory')
                    return SimpleNamespace(won=1,capped=False,partial_caps={1})
                done=bool(detector and capped)
                won=(2 if multi else 3) if done else n
                for j in range(1,won+1):
                    commit(j,'victory')
                return SimpleNamespace(won=won,capped=done and not check,needs_cap_check=done and check)
            mock(watch,'launch',side_effect=batch)
            b=dict(quest=dict(name='mock',bond=100), steps=[step(1,7),step(8,9)],
                   feeds=[EVENT] if feed else [], runs=9, _end_on_cap=early, _goals={7:{1:11}})
            if multi:b['_goals']={7:{1:10,4:15}}
            k=engine.key(b)
            b['_cut']=lambda *args:host.save_cut(k,*args)
            progress=lambda n:host.save_run(k,n-1,n-1)
            msg=engine.run('auto',b,1,last,'127.0.0.1:5555',Mock(),lambda:False,progress,
                           lanterns=dict(profile='fixture',plan=k) if auto else None)
            if multi:self.assertEqual(cols,[[2,5],[5],None])
            saved=engine.resume_info(b)
            hist=host.history(k)
            self.assertEqual(prepared.call_count,counts.call_count)
            self.assertEqual(back.call_count,counts.call_count-1+int(check))
            self.assertEqual(verify.call_count,int(check))
            if handle.called:self.assertEqual(handle.call_args.args[2],[EVENT])
            if hist.get('cuts'):
                with self.assertRaises(RuntimeError):host.save_run(k,4,4)
            return saved,hist,[c.args[0] for c in counts.call_args_list],handle.call_count,msg

    def test_early_stop_10_and_15_only_after_both(self):
        saved,hist,counts,feeds,msg=self.run_stage(multi=True)
        self.assertEqual((saved['next'],hist['intervals'],counts,feeds),(10,[[1,3],[8,9]],[7,6,2],0))
        self.assertEqual(hist['cuts'][0]['targets'],[[1,10],[4,15]])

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

