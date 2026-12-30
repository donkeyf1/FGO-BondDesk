"""Offline script binding, including nesting the existing temporary team handler."""
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import bbc_assist
import bridge
import scriptbank


def base():
    return dict(server='CH',assistIdx=0,servant_0_name='甲',servant_1_name='乙',
                servant_2_name='丙',servant_3_name=None,servant_4_name=None,servant_5_name=None,
                assistMode='冠位助战',assistEquip=[[],None,['原礼装']],noGrandRefresh=1,
                assistTags=['旧'],skillsLevel=[10]*8,round1_turns=2,round1_turn0_np=[1],
                round1_turn1_np=[1],round1_turn0_skill=[1],usedServant=[0,1],
                snapshotDevice=['normal','127.0.0.1:5555'],operateDevice=['normal','127.0.0.1:5555'],
                clearAP=0,allowOtherApple=0,addFriend=0,fullFriendshipStop=1,
                gameCrushRestart=0,stuckRestart=0,dropImage=None,specialKeys=[])


def other():
    return dict(server='CH',assistIdx=1,servant_0_name='丁',servant_1_name='甲',
                servant_2_name=None,assistMode='从者礼装',assistEquip='新礼装',
                skillsLevel=[10]*6,round1_turns=1,round1_turn0_skill=[2],round1_turn0_np=[2],
                usedServant=[1],snapshotDevice=['normal','127.0.0.1:1234'],clearAP=1,allowOtherApple=1,
                addFriend=1,fullFriendshipStop=0,gameCrushRestart=1,stuckRestart=1,dropImage='other.png')


class OrdinarySupport(unittest.TestCase):
    """用合成的单栏与三栏布局做识别回归，不依赖本机游戏图库。"""
    def setUp(self):
        import numpy as np
        import navigation as nav
        import runner
        self.cfg = dict(base(), assistEquip=[['首选', '备选'], None, ['额外礼装']])
        self.screen = np.zeros((720, 1280, 3), np.uint8)
        rng = np.random.default_rng(1234)
        tiles = {'普通助战从者': rng.integers(0,256,(26,48,3),np.uint8)}
        for key in ('首选', '备选', '额外礼装'):
            tiles[key] = rng.integers(0,256,(44,158,3),np.uint8)
            tiles[key][27:39,139] = [[24,224,224],[40,248,247],[75,255,253],[117,255,253],
                                     [163,255,255],[170,255,255],[148,222,222],[123,185,185],
                                     [127,189,184],[163,227,170],[197,219,158],[209,210,153]]
        for y in (298,498):
            self.screen[y:y+26,250:298] = tiles['普通助战从者']
        self.screen[327:371,51:209] = tiles['备选']
        self.tiles = tiles
        self.enterContext(patch.object(nav, 'assist_page', return_value=True))
        self.enterContext(patch.object(nav, 'image', side_effect=lambda p:tiles[p.stem]))
        self.enterContext(patch.object(runner, '_names', return_value={'甲':'111', '乙':'222'}))
        self.enterContext(patch.object(nav, 'candidates', side_effect=lambda a, sid:
            [(.95,51,200)] if sid=='111' else [(.96,51,400)]))

    def test_only_matching_first_slot_changes_and_input_is_not_modified(self):
        before = deepcopy(self.cfg)
        out = scriptbank.ordinary_support(self.screen, self.cfg)
        self.assertEqual(out, dict(before, assistMode='从者礼装', assistEquip=['备选',None,None],
                                   noGrandRefresh=0))
        out['skillsLevel'][0] = 0
        self.assertEqual(self.cfg, before)
        self.assertIs(scriptbank.ordinary_support(self.screen, out), out)

    def test_not_another_servants_ce_or_grand_bonus(self):
        other_row = dict(self.cfg, servant_0_name='乙')
        self.assertIs(scriptbank.ordinary_support(self.screen, other_row), other_row)
        self.screen[327:371,51:209] = self.tiles['额外礼装']
        self.assertIs(scriptbank.ordinary_support(self.screen, self.cfg), self.cfg)

    def test_no_ordinary_layout_or_no_mlb(self):
        for box in [(298,324,250,298), (498,524,250,298), (350,370,186,198)]:
            with self.subTest(box=box):
                a = self.screen.copy()
                y, bottom, x, right = box
                a[y:bottom,x:right] = 0
                self.assertIs(scriptbank.ordinary_support(a, self.cfg), self.cfg)
        self.screen[298:324,250:298] = 0
        self.screen[498:524,250:298] = 0
        self.screen[228:272,221:379] = self.tiles['首选']
        self.assertIs(scriptbank.ordinary_support(self.screen, self.cfg), self.cfg)

    def test_unusable_configuration_or_resources_preserve_settings(self):
        import navigation as nav
        for equip in (None, [], [None,None,['备选']], [[],None,None], [['../备选'],None,None]):
            cfg = dict(self.cfg, assistEquip=equip)
            self.assertIs(scriptbank.ordinary_support(self.screen, cfg), cfg)
        with patch.object(nav, 'assist_page', return_value=False):
            self.assertIs(scriptbank.ordinary_support(self.screen, self.cfg), self.cfg)
        with patch.object(nav, 'image', side_effect=RuntimeError('没有模板')):
            self.assertIs(scriptbank.ordinary_support(self.screen, self.cfg), self.cfg)


class Bank(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.settings=self.root/'settings'
        self.settings.mkdir()
        with self.script('第二队.json').open('w',encoding='utf-8-sig') as f:
            json.dump(other(),f,ensure_ascii=False)
        p=patch.object(scriptbank.deskcfg,'layout',return_value=NS(bbc=self.root))
        p.start()
        self.addCleanup(p.stop)
        self.info,=scriptbank.catalog()
        self.original=base()

    def script(self,name='第二队.json'):
        return self.settings/name

    def load(self):
        return scriptbank.load(**self.info,base_cfg=self.original)

    def test_grand_empty_multi_select_preserves_other_support_filters(self):
        for source,target in (
            ([['主礼装'], None, None], [['主礼装'], None, []]),
            ([None, '羁绊卡', ['报酬礼装']], [[], '羁绊卡', ['报酬礼装']]),
            ([['主礼装'], None, ['报酬礼装']], [['主礼装'], None, ['报酬礼装']]),
        ):
            doc=dict(base(),assistEquip=deepcopy(source))
            self.assertEqual(scriptbank._strategy(doc,self.original)['assistEquip'],target)
            self.assertEqual(doc['assistEquip'],source)
        ordinary=dict(other(),assistEquip=['普通',None,None])
        self.assertEqual(scriptbank._strategy(ordinary,self.original)['assistEquip'],ordinary['assistEquip'])

    def test_catalog_integrity_and_safety(self):
        (self.settings/'invalid.json').write_text('{')
        (self.settings/'jp.json').write_text(json.dumps(dict(other(),server='JP')))
        expected=hashlib.sha256(self.script().read_bytes()).hexdigest()
        self.assertEqual(scriptbank.catalog(),[dict(name='第二队.json',digest=expected)])
        merged=self.load()
        self.assertEqual(self.original,base())
        for key in self.original:
            if not scriptbank.action(key):
                self.assertEqual(merged[key],self.original[key])
        self.assertEqual(merged['assistIdx'],1)
        self.assertEqual(merged['servant_0_name'],'丁')
        self.assertEqual(merged['skillsLevel'],[10]*6+[0,0])
        self.assertEqual(merged['assistEquip'],['新礼装',None,None])
        self.assertEqual(merged['assistTags'],[])
        self.assertEqual(merged['round1_turn0_np'],[2])
        self.assertNotIn('round1_turn1_np',merged)
        self.assertEqual(hashlib.sha256(self.script().read_bytes()).hexdigest(),expected)
        self.script().write_text(json.dumps(other()))
        with self.assertRaisesRegex(ValueError,'已修改'):
            self.load()

    def test_reject_external_or_bad_config(self):
        for bad in ('../第二队.json',r'..\第二队.json','a:b.json','C:/a.json','./第二队.json','.json',None):
            with self.assertRaises(ValueError):
                scriptbank.load(bad,self.info['digest'],self.original)
        with self.assertRaises(ValueError):
            scriptbank.load(self.info['name'],None,self.original)
        self.script().write_text(json.dumps(dict(other(),specialKeys=['unknown'])))
        with self.assertRaisesRegex(ValueError,'特殊指令'):
            scriptbank.load(**scriptbank.catalog()[0],base_cfg=self.original)
        self.script().unlink()
        with self.assertRaises(ValueError):
            self.load()

    def setup_page(self):
        # Fake only BBC's UI, device and TCP. Dispatch the actual embedded adapter.
        ast.parse(bbc_assist.EXTENSION,feature_version=(3,6))
        class Page:
            def reset(self):
                self.servantGroup=[NS(servantName=self.SS.get('servant_%d_name'%i),
                                      exist=bool(self.SS.get('servant_%d_name'%i))) for i in range(6)]
        page=Page()
        page.SS=deepcopy(self.original)
        page.device=NS(running=False,available=True)
        page.stopping=False
        page.reset()
        self.page=page
        (self.root/'servant_info_CH.json').write_text(json.dumps(dict.fromkeys('甲乙丙丁')))
        handlers={'start_battle':lambda:self.fail('unexpected battle')}
        scope=dict(__file__=str(self.root/'dist'/'test'/'bbc_tcp_server.py'),
                   CommandDispatcher=NS(HANDLERS=handlers),CT=NS(),popup_event_queue=Queue(),
                   get_bb_page=lambda:page,ensure_imports=lambda:None,
                   BattleSettingsAPI=NS(get_settings=lambda:dict(success=True,apple_type='gold')))
        exec(bbc_assist.EXTENSION,scope)
        scope['_bd_thread']=NS(Thread=Mock())
        self.handlers=handlers
        self.ops=[]
        def dispatch(command,args=None):
            self.ops.append(command)
            answer=handlers[command](**(args or {}))
            if not answer.get('success'):raise RuntimeError('refused '+command)
            return answer
        for p in [patch.object(bridge,'bbc_idle',side_effect=lambda:deepcopy(page.SS)),
                  patch.object(bridge,'_request',side_effect=dispatch)]:
            p.start()
            self.addCleanup(p.stop)
        self.dev=NS(expected=self.original,cancelled=lambda:False,log=Mock())

    def test_cap_columns_are_temporary_and_exclude_support(self):
        self.setup_page()
        cfg=dict(self.original,ignoreFriendship='3',fullFriendshipStop=0)
        self.page.SS=deepcopy(cfg)
        for target in range(1,6):
            for names in ({},{'servant_2_name':'丁'}):
                with bridge.temporary_team(self.dev,cfg,names,cap_column=target):
                    self.assertEqual(self.page.SS['fullFriendshipStop'],1)
                    self.assertEqual(self.page.SS['ignoreFriendship'],'12345'.replace(str(target),''))
                    self.assertEqual(self.dev.expected,self.page.SS)
                self.assertEqual(self.page.SS,cfg)
        with bridge.temporary_team(self.dev,cfg,{},cap_column=[2,5]):
            self.assertEqual(self.page.SS['ignoreFriendship'],'134')
        self.assertEqual(self.page.SS,cfg)
        for col in [0,6,True,'1',[1,1],[],[2,7]]:
            self.assertFalse(self.handlers['bond_slots_bind'](
                token='a'*32,expected=bridge.config_id(cfg),values={},cap_column=col)['success'])
        self.assertFalse(self.handlers['bond_slots_bind'](
                token='a'*32,expected=bridge.config_id(cfg),values={'ignoreFriendship':'12345'},cap_column=2)['success'])
        self.assertEqual(self.page.SS,cfg)

    def test_disable_clear_ap(self):
        self.setup_page()
        self.assertEqual(bridge.disable_clear_ap(self.original),self.original)
        self.assertEqual(self.ops,[])
        cfg=dict(self.original,clearAP=1)
        self.page.SS=deepcopy(cfg)
        self.page.device.running=True
        with self.assertRaises(RuntimeError):bridge.disable_clear_ap(cfg)
        self.page.device.running=False
        with self.assertRaises(RuntimeError):bridge.disable_clear_ap(dict(cfg,master_equip=999))
        self.assertEqual(self.page.SS,cfg)
        self.assertEqual(bridge.disable_clear_ap(cfg),self.original)
        self.assertEqual(self.page.SS,self.original)
        self.assertEqual(cfg['clearAP'],1)

    def test_long_native_store_is_not_idle_time_for_the_temporary_script(self):
        import threading
        self.setup_page()
        scope=self.handlers['bond_ember_start'].__globals__
        clock=NS(now=0)
        scope['_bd_time']=NS(monotonic=lambda:clock.now)
        scope['_bd_build']='3.96'
        dev=self.page.device
        dev.prepare=lambda:setattr(dev,'running',True)
        dev.updateScreen=lambda:None
        dev.stop=lambda:setattr(dev,'running',False)
        token='a'*32
        class Store:
            menu,boxfull,ljbhfm,ljbg,czqh='main','full','sale','store','exp'
            screen=None
            def argsInit(self):pass
            def gotoMenu(self):pass
            def sell(self,**kw):
                # BBC owns the adapter lock throughout storage. BondDesk is
                # polling the job, but no script heartbeat can acquire the lock.
                for dt in range(108):
                    clock.now+=1
                    scope['_bd_ember_info'](token)
                return True
        class SingleTick(Exception):pass
        def watchdog_once():
            scope['_bd_time'].sleep=Mock(side_effect=[None,SingleTick()])
            try:scope['_bd_script_watch'](lease)
            except SingleTick:pass
        with bridge.temporary_script(self.dev,self.original,self.load()) as active:
            lease=scope['_bd_script']
            clock.now=88
            module=NS(ExpBall=Store,exist=lambda t,*a:t=='main')
            scope['_bd_thread']=NS(Thread=Mock(),Event=threading.Event)
            with patch.dict('sys.modules',expball=module):
                result=self.handlers['bond_ember_start']('store',[5],[],False,bridge.config_id(active),token,'store',False)
                self.assertEqual(result['state'],'working')
                scope['_bd_thread'].Thread.call_args.kwargs['target']()
            self.assertEqual(scope['_bd_ember_info'](token)['state'],'done')
            self.assertEqual(clock.now,196)
            watchdog_once()
            self.assertIs(scope['_bd_script'],lease)
            self.assertEqual(self.page.SS,active)
            clock.now+=181
            watchdog_once()
            self.assertIsNone(scope['_bd_script'])
            self.assertEqual(self.page.SS,self.original)

    def _clock_page(self):
        self.setup_page()
        scope=self.handlers['bond_assist_select'].__globals__
        clock=NS(now=0)
        scope['_bd_time']=NS(monotonic=lambda:clock.now)
        return scope,clock

    @staticmethod
    def _watch_across(scope,kind,work):
        # A watchdog is asleep (or waiting on the native lock) for the entire
        # operation. Its first observation after handoff must not undo it.
        class Tick(Exception):pass
        lease=scope['_bd_roster' if kind=='team' else '_bd_script']
        def finish():raise Tick()
        callbacks=iter((work,finish))
        scope['_bd_time'].sleep=lambda delay:next(callbacks)()
        try:scope['_bd_'+kind+'_watch'](lease)
        except Tick:pass

    def _pick_after(self,scope,clock,delay):
        scope['CT'].BATTLE_TYPE=['normal']
        dev=self.page.device
        dev.prepare=lambda:setattr(dev,'running',True)
        dev.stop=lambda:setattr(dev,'running',False)
        dev.updateScreen=lambda:None
        battle=NS(reset=lambda:None,screen=None,listUpdateBtn=None,chooseRightClass=lambda:None,
                  chooseAssist=lambda:setattr(clock,'now',clock.now+delay))
        with patch.dict('sys.modules',FGObattle=NS(Battle=Mock(return_value=battle),exist=lambda *a:True)):
            self.assertTrue(self.handlers['bond_assist_select']()['success'])
            scope['_bd_thread'].Thread.call_args.kwargs['target']()
            self.assertEqual(self.handlers['bond_assist_status']()['state'],'done')

    def test_long_support_select_refreshes_parent_without_slots(self):
        scope,clock=self._clock_page()
        with bridge.temporary_script(self.dev,self.original,self.load()) as active:
            self._watch_across(scope,'script',lambda:self._pick_after(scope,clock,420))
            self.assertEqual(self.page.SS,active)
        self.assertEqual(self.page.SS,self.original)

    def test_slow_dispatch_does_not_replay_start_or_expire_the_team(self):
        scope,clock=self._clock_page()
        def dispatch():
            clock.now+=196
            return {'success':True}
        scope['_bd_native_start']=Mock(side_effect=dispatch)
        with bridge.temporary_team(self.dev,self.original,{},cap_column=3) as team:
            self._watch_across(scope,'team',self.handlers['start_battle'])
            self.assertEqual(self.page.SS,team)
            scope['_bd_native_start'].assert_called_once_with()
        self.assertEqual(self.page.SS,self.original)

    def test_long_support_select_refreshes_nested_slots_then_parent(self):
        scope,clock=self._clock_page()
        with bridge.temporary_script(self.dev,self.original,self.load()) as active:
            with bridge.temporary_team(self.dev,active,{'servant_2_name':'乙'},cap_column=3) as team:
                self._watch_across(scope,'team',lambda:self._pick_after(scope,clock,420))
                self.assertEqual(self.page.SS,team)
            self._watch_across(scope,'script',lambda:None)
            self.assertEqual(self.page.SS,active)
        self.assertEqual(self.page.SS,self.original)

    def test_preflight_loading_renews_only_its_slots_and_stops_on_release(self):
        scope,clock=self._clock_page()
        with patch.object(bridge.threading,'Thread') as host:
            with bridge.temporary_team(self.dev,self.original,{},cap_column=[1,2]) as team:
                def loading():
                    def wait(seconds):
                        if clock.now>=280:return True
                        clock.now+=seconds
                        return False
                    target=host.call_args.kwargs['target']
                    stop,*args=host.call_args.kwargs['args']
                    self.assertFalse(stop.is_set())
                    target(NS(wait=wait),*args)
                self._watch_across(scope,'team',loading)
                self.assertEqual(self.page.SS,team)
                self.assertEqual(self.ops.count('bond_slots_touch'),8)
            self.assertTrue(host.call_args.kwargs['args'][0].is_set())
        self.assertEqual(self.page.SS,self.original)

    def test_wrong_owner_cannot_delay_abandoned_slots_cleanup(self):
        scope,clock=self._clock_page()
        with bridge.temporary_team(self.dev,self.original,{},cap_column=4):
            def abandon():
                clock.now+=121
                self.assertFalse(self.handlers['bond_slots_touch']('x'*32)['success'])
            self._watch_across(scope,'team',abandon)
            self.assertIsNone(scope['_bd_roster'])
        self.assertEqual(self.page.SS,self.original)

    def test_delayed_resume_survives_equal_ui_rebuild_without_adopting_edits(self):
        scope,clock=self._clock_page()
        with bridge.temporary_script(self.dev,self.original,self.load()) as active:
            with bridge.temporary_team(self.dev,active,{'servant_2_name':'乙'}) as team:
                def native_return():
                    self.page.SS=deepcopy(team)
                    self._pick_after(scope,clock,196)
                self._watch_across(scope,'team',native_return)
                self.assertIsNotNone(scope['_bd_roster'])
                token=scope['_bd_roster'][1]
                def host_return():
                    clock.now+=120
                    self.assertTrue(self.handlers['bond_slots_touch'](token)['success'])
                    clock.now+=35
                self._watch_across(scope,'team',host_return)
                self.assertIsNotNone(scope['_bd_roster'])
            self.assertEqual(self.page.SS,active)
            self.page.SS=deepcopy(active)
            self._watch_across(scope,'script',lambda:self._pick_after(scope,clock,196))
            self.assertIsNotNone(scope['_bd_script'])
        self.assertEqual(self.page.SS,self.original)

    def test_parent_heartbeat_cannot_keep_abandoned_team_alive(self):
        scope,clock=self._clock_page()
        with bridge.temporary_script(self.dev,self.original,self.load()) as active:
            with bridge.temporary_team(self.dev,active,{'servant_2_name':'乙'}):
                def parent_only():
                    clock.now+=121
                    self.assertTrue(self.handlers['bond_script_touch'](scope['_bd_script']['token'])['success'])
                self._watch_across(scope,'team',parent_only)
                self.assertIsNone(scope['_bd_roster'])
            self.assertEqual(self.page.SS,active)
        self.assertEqual(self.page.SS,self.original)

    def test_script_then_two_nested_teams_then_error(self):
        self.setup_page()
        cfg=self.load()
        with self.assertRaisesRegex(RuntimeError,'simulated interruption'):
            with bridge.temporary_script(self.dev,self.original,cfg) as active:
                self.assertEqual(active,self.page.SS)
                self.assertEqual(active,self.dev.expected)
                for who in ('乙','丙'):
                    with bridge.temporary_team(self.dev,active,{'servant_2_name':who}):
                        self.assertEqual(self.page.SS['servant_2_name'],who)
                        self.assertEqual(self.dev.expected,self.page.SS)
                        self.page.SS['usedServant'] += [0,2]
                    self.assertEqual(self.page.SS,cfg)
                raise RuntimeError('simulated interruption')
        self.assertEqual(self.page.SS,base())
        self.assertIs(self.dev.expected,self.original)
        self.assertEqual(self.ops.count('bond_slots_release'),2)
        self.assertEqual(self.ops.count('bond_script_release'),1)
        bridge.scripts_ready()

    def test_reload_equal_dict_after_battle_and_stop_lag(self):
        self.setup_page()
        def finish(wait):
            self.page.stopping=False
        with patch('bridge.time.sleep',side_effect=finish):
            with bridge.temporary_script(self.dev,self.original,self.load()) as active:
                with bridge.temporary_team(self.dev,active,{'servant_2_name':'乙'},cap_column=3):
                    self.page.SS=deepcopy(self.page.SS)
                    self.page.stopping=True
                self.assertEqual(self.page.SS,active)
                self.page.SS=deepcopy(self.page.SS)
        self.assertEqual(self.ops.count('bond_slots_release'),2)
        self.assertEqual(self.page.SS,self.original)

    def test_lease_is_not_owned_by_another_token(self):
        self.setup_page()
        with bridge.temporary_team(self.dev,self.original,{'servant_2_name':'丁'}):
            release=self.handlers['bond_slots_release']
            answer=release(token='x'*32)
            self.assertFalse(answer['success'])
            self.assertEqual(answer['reason'],'owner')
            self.assertEqual(self.page.SS['servant_2_name'],'丁')
        self.assertEqual(self.page.SS,self.original)

    def test_changed_script_stays_untouched(self):
        self.setup_page()
        with self.assertRaisesRegex(RuntimeError,'原脚本已还原'):
            with bridge.temporary_script(self.dev,self.original,self.load()):
                self.page.SS=dict(base(),round1_turn0_np=[3])
        self.assertEqual(self.page.SS['round1_turn0_np'],[3])

    def test_active_battle_and_runtime_mutation_rejected(self):
        self.setup_page()
        cfg=self.load()
        self.page.device.running=True
        with self.assertRaises(RuntimeError):
            with bridge.temporary_script(self.dev,self.original,cfg):self.fail('busy')
        self.page.device.running=False
        with self.assertRaisesRegex(RuntimeError,'补给'):
            with bridge.temporary_script(self.dev,self.original,dict(cfg,clearAP=1)):self.fail('unsafe')
        answer=self.handlers['bond_script_bind'](token='a'*32,expected=bridge.config_id(self.original),
            values={'assistIdx':1,'clearAP':1})
        self.assertFalse(answer['success'])
        self.assertEqual(self.page.SS,base())

    def test_old_adapter_error(self):
        with patch.object(bridge,'_request',side_effect=RuntimeError('unsupported')):
            with self.assertRaisesRegex(RuntimeError,'新版 BBC'):bridge.scripts_ready()
