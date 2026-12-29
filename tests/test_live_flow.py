"""在内存中检查 BBC 只读命令、按配队匹配、预演与满绊判断。"""
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import live_flow as flow


def row(first, last, hero):
    slots = [dict(id=str(i) if i else '',name=f'角色{i}' if i else '助战',
                  ce='',grand='',condition='',form='',**{'class':''}) for i in [0,hero,3,4,5,6]]
    return dict(start=first,end=last,slots=slots,tea=False)


def config(hero):
    return dict(server='CH',assistIdx=0,servant_0_name='角色1',servant_1_name=f'角色{hero}',
                servant_2_name='占位',usedServant=[0,1,2],round1_turns=1,
                round1_turn0_skill=[1,[4,1]],round1_turn0_np=[2],master_equip=hero,
                clearAP=0,addFriend=0,gameCrushRestart=0,stuckRestart=0,fullFriendshipStop=0)


class Flow(TestCase):
    def setUp(self):
        self.cfg=config(2)
        self.dev=SimpleNamespace(active=False,cancelled=lambda:False)
        self.rows=[row(1,612,2),row(613,620,7)]
        self.feeds=[dict(afterRun=612,id=3,name='角色3',level=12,count=1)]
        self.log=[]
        self.frame=(None,None,'confirm')
        self.no=Mock(side_effect=AssertionError('禁止操作'))
        self.calls=[]
        def request(name):
            self.calls.append(name)
            return {'get_status':dict(ready=True,device_available=True,device_running=False),
                    'bond_slots_status':dict(version=1,capable=True,idle=True,capColumn=True),
                    'bond_script_status':dict(version=1,capable=True,idle=True),
                    'bond_assist_status':dict(version=1,state='idle'),
                    'get_settings':dict(battle_type_index=0,run_times=50)}[name]
        self.enterContext(patch.object(flow.bridge,'_request',side_effect=request))
        self.enterContext(patch.object(flow.runner,'_names',return_value={f'角色{x}':str(x) for x in range(1,11)}))
        self.enterContext(patch.object(flow.runner.ce,'_gallery',return_value=[]))
        self.enterContext(patch.object(flow.gear,'resources',side_effect=lambda n:(f'御主服{n}',None)))
        self.catalog=self.enterContext(patch.object(flow.scriptbank,'catalog',
                                        return_value=[dict(name='默认.json',digest='abc')]))
        self.load=self.enterContext(patch.object(flow.scriptbank,'load',return_value=config(7)))
        self.enterContext(patch.object(flow.stagegoals,'templates',return_value=()))

    def check(self, mode):
        before=deepcopy((self.cfg,self.rows,self.feeds))
        req=SimpleNamespace(mode=mode,step=self.rows[0],steps=self.rows,feeds=self.feeds)
        flow.run(self.dev,self.cfg,self.frame,req,self.log.append,self.no,self.no)
        self.no.assert_not_called()
        self.assertEqual((self.cfg,self.rows,self.feeds),before)
        return '\n'.join(self.log)

    def test_interface_and_status(self):
        self.assertEqual({k for _,items in flow.GROUPS for k in items},set(flow.ACTIONS))
        self.assertFalse(any(active for _,_,active in flow.ACTIONS.values()))
        self.assertIn('次数 50',self.check('flow_status'))
        self.assertEqual(self.calls,['get_status','bond_assist_status','bond_script_status','bond_slots_status','get_settings'])

    def test_library_and_match(self):
        self.assertIn('默认.json',self.check('flow_library'))
        text=self.check('flow_match')
        self.assertIn('第 2 位需要「角色7」',text)
        self.assertIn('匹配 1/2',text)

    def test_segment(self):
        text=self.check('flow_segment')
        self.assertIn('首批到第 500 局',text)
        self.assertIn('临时补位为「角色3」',text)
        self.assertIn('脚本固定',text)

    def test_route(self):
        text=self.check('flow_route')
        self.assertIn('预选 默认.json',text)
        self.assertIn('可预选 2 段',text)
        self.assertIn('角色2 → 角色7',text)

    def test_ambiguity(self):
        self.catalog.return_value*=2
        self.assertIn('多份脚本可用',self.check('flow_route'))

    def test_caps_and_no_data(self):
        text=self.check('flow_goals')
        self.assertIn('角色3 Lv.11',text)
        self.assertIn('监控结算列 · 2',text)
        self.assertIn('首批最多 2 局',text)
        self.feeds.clear()
        self.assertIn('无法推断',self.check('flow_goals'))

    def test_launch_check_never_authorizes_items(self):
        with patch.object(flow.runner,'roster',return_value=['@support','2','3','4','5','6']), \
                patch.object(flow.engine,'verify_launch') as verify:
            self.assertIn('开关与固定站位核对通过',self.check('flow_ready'))
            self.assertIs(verify.call_args.args[1]['allow_items'],False)
            self.assertNotIn('tea',verify.call_args.args[1])
        self.dev.active=True
        with self.assertRaisesRegex(RuntimeError,'只读'):self.check('flow_ready')

    def test_cancel(self):
        self.dev.cancelled=lambda:True
        with self.assertRaisesRegex(RuntimeError,'取消'):self.check('flow_route')
        self.load.assert_not_called()
