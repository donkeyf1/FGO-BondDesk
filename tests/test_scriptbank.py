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
