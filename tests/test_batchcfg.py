"""Plan → preflight → game/BBC team alignment. Never connect to BBC or an emulator."""
from contextlib import ExitStack, nullcontext
from copy import deepcopy
import csv
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch

import bridge,device,engine,navigation,rotation_host,runner,scriptbank,watch


def strategy(main=2,support=1):
    return dict(server='CH',assistIdx=0,servant_0_name='角色'+str(support),
                servant_1_name='角色'+str(main),servant_2_name=None,
                servant_3_name=None,servant_4_name=None,servant_5_name=None,
                usedServant=[0,1,2],round1_turns=1,round1_turn0_skill=[1,[4,1]],
                round1_turn0_np=[2],master_equip=7,clearAP=0,addFriend=0,
                gameCrushRestart=0,stuckRestart=0,fullFriendshipStop=0)


def stage(n,ids):
    return dict(start=n,end=n,tea=False,slots=[dict(id=str(i) if i else '',
                name='角色'+str(i) if i else '助战',ce='',grand='',condition='',form='',**{'class':''}) for i in ids])


def bundle():
    steps=[stage(1,[0,2,3,4,5,6]),stage(2,[0,7,8,9,10,11]),stage(3,[0,2,12,13,14,15])]
    stream=io.StringIO(newline='')
    writer=csv.writer(stream,quoting=csv.QUOTE_ALL)
    writer.writerow(['起始局','结束局','位置','从者','普通礼装','冠位礼装','茶壶','编队',
                     '战斗形象','礼装形象条件','从者ID','职阶'])
    for step,idx in zip(steps,[1,2,1]):
        for i,slot in enumerate(step['slots'],1):
            writer.writerow([step['start'],step['end'],i,slot['name'],'','','','编队 '+str(idx),'','',slot['id'],''])
    return dict(format='fgo-bond-rotation/1',quest=dict(name='测试',ap=40),runs=3,
                feeds=[],feedCount=0,steps=steps,csv='\ufeff'+stream.getvalue())


class Switch(TestCase):
    def setUp(self):
        ctx=ExitStack()
        self.addCleanup(ctx.close)
        tmp=Path(ctx.enter_context(TemporaryDirectory())).resolve()
        self.mock=lambda *args,**kw:ctx.enter_context(patch.object(*args,**kw))
        self.mock(engine,'STORE',tmp/'records')
        self.mock(rotation_host.pd,'DATA',tmp/'data')
        self.mock(rotation_host.dc,'configure')
        self.mock(scriptbank.deskcfg,'layout',return_value=SimpleNamespace(bbc=tmp))
        self.path=tmp/'settings'/'另一队.json'
        self.path.parent.mkdir()
        self.path.write_text(json.dumps(dict(strategy(8,20),clearAP=1,round1_turn0_np=[1])),'utf8')
        self.mapping=dict(formation=2,**scriptbank.catalog()[0])
        self.mock(engine,'exclusive',return_value=nullcontext())
        self.mock(engine,'verify_launch')
        self.mock(bridge,'select_device')
        self.mock(bridge,'assist_ready')
        self.mock(bridge,'state',return_value=dict(device_running=False))
        self.mock(bridge,'initial_settings',return_value=dict(apple_type='gold'))
        self.mock(bridge,'settings',return_value=dict(apple_type='gold'))
        self.mock(bridge,'set_count',return_value='test')
        self.mock(bridge,'bbc_idle',side_effect=lambda *a:deepcopy(self.live))
        self.mock(bridge,'_request',side_effect=self.request)
        self.live=strategy()
        self.leases=[]
        self.actions=[]
        self.game=['@support','2','16','17','18','19']
        self.counters=[]
        self.cancel_at=None
        self.mock(navigation,'assist_page',return_value=True)
        self.mock(navigation,'_select_support',side_effect=self.assist)
        self.mock(navigation,'back_to_team',side_effect=lambda dev,q,step,cfg,**kwargs:
                  navigation.select_support(dev,step,cfg))
        self.mock(watch,'launch',side_effect=self.launch)
        self.mock(runner,'_names',return_value={'角色'+str(i):str(i) for i in range(1,25)})
        self.mock(runner.ce,'_gallery',return_value=[])
        self.mock(runner,'faces')
        self.mock(runner,'roster',side_effect=lambda *args:self.game[:])
        # 本组只模拟普通单栏队伍，设备返回的帧没有真实截图。
        self.mock(runner,'_crowns',return_value=set())
        def read(dev,frame,ids,*args,**kw):
            return frame,{(i,'ce'):'' for i in range(2,7)},set()
        self.mock(runner,'read_cards',side_effect=read)
        self.mock(runner,'read_editor',side_effect=read)
        def guard(dev):
            if dev.expected is not None:self.assertEqual(dev.expected,self.live)
            return deepcopy(self.live)
        def swap(dev,frame,n,sid):
            self.assertIn(n,dev.mutable)
            self.assertNotEqual(n,1)
            self.assertNotIn(sid,self.game)
            self.game[n-1]=sid
            return None,None,'edit'
        self.mock(device.Device,'guard',new=guard)
        self.mock(device.Device,'servant',new=swap)
        self.mock(device.Device,'snap',return_value=(None,None,'confirm'))
        self.mock(device.Device,'wait',return_value=(None,None,'confirm'))
        self.mock(device.Device,'act',return_value=(None,None,'confirm'))
        self.mock(device.Device,'run',side_effect=AssertionError('Unexpected ADB command'))

    def request(self,command,args=None):
        if command=='bond_ap_off':
            self.assertEqual(args,dict(expected=bridge.config_id(self.live)))
            self.assertEqual(self.live['clearAP'],1)
            self.live['clearAP']=0
            return dict(success=True,clearAP=0)
        kind,op=command.split('_')[1:]
        self.assertIn(kind,('script','slots'))
        if op=='status':return dict(success=True,version=1,capable=True,idle=True)
        if op=='bind':
            self.assertEqual(args['expected'],bridge.config_id(self.live))
            self.leases.append((kind,args['token'],deepcopy(self.live)))
            if kind=='script':
                self.live={k:v for k,v in self.live.items() if not scriptbank.action(k)}
            self.live.update(args['values'])
        elif op=='release':
            what,token,self.live=self.leases.pop()
            self.assertEqual((what,token),(kind,args['token']))
        else:self.fail(command)
        return dict(success=True)

    def assist(self,dev,step,cfg):
        self.assertEqual(self.live,cfg)
        self.assertEqual(dev.guard(),cfg)
        self.assertEqual(cfg['clearAP'],0)
        self.actions.append(('assist',step['start'],cfg['servant_0_name'],cfg['servant_1_name'],
                             cfg['servant_2_name'],cfg['round1_turn0_np']))
        if self.cancel_at==step['start']:raise RuntimeError('模拟助战选择中断')

    def launch(self,dev,n,log,commit,cancelled,**kw):
        self.assertEqual(n,1)
        self.assertEqual(dev.guard(),self.live)
        self.assertEqual(self.live['servant_1_name'],'角色'+self.game[1])
        self.assertEqual(self.live['servant_2_name'],'角色'+self.game[2])
        self.actions.append(('launch',self.game[:],kw['order']))
        commit(1,'offline')
        return SimpleNamespace(won=1,capped=False)

    def prep(self,**kw):
        jobs=rotation_host.Jobs()
        result=bundle()
        key=jobs.register(dict(bundle=result,session='0'*24,manual=True))['key']
        request=dict(first=1,last=3,key=key,autoSlots=True,scripts=[self.mapping],mode='auto',
                     serial='127.0.0.1:16384')
        request.update(kw)
        answer=jobs.preflight(request)
        planned=jobs.ticket[3]
        self.assertEqual(key,engine.key(planned))
        planned['_forms_ok']=True
        return planned,answer

    def execute(self,b,mode='auto',first=1,last=3):
        return engine.run(mode,b,first,last,'127.0.0.1:16384',Mock(),lambda:False,self.counters.append)

    def test_cross_team_master_switch_requires_explicit_option(self):
        self.path.write_text(json.dumps(dict(strategy(8,20),master_equip=0)),'utf8')
        self.mapping=dict(formation=2,**scriptbank.catalog()[0])
        with self.assertRaisesRegex(RuntimeError,'御主'):
            self.prep()
        with patch.object(runner.gear,'resources',side_effect=lambda n:(str(n),None)), \
                patch.object(runner.gear,'master') as change:
            b,answer=self.prep(autoMaster=True)
            self.assertEqual([x['masterName'] for x in answer['bindings']],['7','0'])
            self.execute(b)
            self.assertEqual([args[1]['master_equip'] for args,_ in change.call_args_list],[7,0,7])
        self.assertEqual(self.counters,[2,3,4])

    def test_read_only_ignores_enabled_master(self):
        b,_=self.prep(mode='check',first=1,last=1,autoMaster=True)
        self.assertFalse(b['_auto_master'])
        with patch.object(runner.gear,'master',side_effect=AssertionError('read only')):
            self.execute(b,'check',1,1)

    def test_master_failure_before_bbc_does_not_count(self):
        with patch.object(runner.gear,'resources',return_value=('衣服',None)), \
                patch.object(runner.gear,'master',side_effect=RuntimeError('御主服未核对')):
            b,_=self.prep(autoMaster=True)
            with self.assertRaisesRegex(RuntimeError,'御主服未核对'):self.execute(b)
        self.assertFalse(self.counters)
        self.assertEqual(self.live,strategy())
        self.assertFalse(any(a[0]=='launch' for a in self.actions))

    def test_front_bonus_not_silently_lost(self):
        b,_=self.prep(frontBonus=True)
        runner.validate_range(b,self.live,1,3)
        slots=b['steps'][0]['slots']
        slots[1],slots[4]=slots[4],slots[1]
        with self.assertRaisesRegex(RuntimeError,'前排加成'):
            runner.validate_range(b,self.live,1,3)
        b['_front_bonus']=False
        runner.validate_range(b,self.live,1,3)

    def test_tea_not_required_to_review_party(self):
        b,_=self.prep(mode='check',first=1,last=1)
        b['steps'][0]['tea']=True
        runner.validate_range(b,self.live,1,1)
        with self.assertRaisesRegex(RuntimeError,'茶壶'):
            self.execute(b,first=1,last=1)
        self.assertEqual(self.counters,[])

    def test_clear_ap_disabled_only_for_auto_and_stays_off_between_scripts(self):
        self.live['clearAP']=1
        saved=self.path.read_bytes()
        b,_=self.prep(first=2,last=2,mode='check')
        self.execute(b,'check',2,2)
        self.assertEqual(self.live['clearAP'],1)
        b,_=self.prep()
        b['_script']=bridge.config_id(self.live)
        self.execute(b)
        self.assertEqual(self.counters,[2,3,4])
        self.assertEqual(self.live,strategy())
        self.assertEqual(self.path.read_bytes(),saved)

    def test_switch_before_assist_and_return_to_unbound_script(self):
        b,preview=self.prep()
        self.assertEqual(len(preview['bindings']),2)
        self.execute(b)
        self.assertEqual(self.actions,[
            ('assist',1,'角色1','角色2','角色3',[2]),
            ('launch',['@support','2','3','4','5','6'],[0,1,2,3,4]),
            ('assist',2,'角色20','角色8','角色7',[1]),
            ('launch',['@support','8','7','9','10','11'],[1,0,2,3,4]),
            ('assist',3,'角色1','角色2','角色12',[2]),
            ('launch',['@support','2','12','13','14','15'],[0,1,2,3,4])])
        self.assertEqual(self.counters,[2,3,4])
        self.assertEqual(engine.resume_info(b)['state'],'done')
        self.assertEqual(self.live,strategy())
        self.assertEqual(self.leases,[])

    def test_nested_assist_error_restores_and_does_not_count(self):
        b,_=self.prep()
        self.cancel_at=2
        with self.assertRaisesRegex(RuntimeError,'模拟助战选择中断'):self.execute(b)
        self.assertEqual(self.counters,[2])
        self.assertEqual(engine.resume_info(b)['next'],2)
        self.assertEqual(self.live,strategy())
        self.assertEqual(self.leases,[])

    def test_no_binding_and_one_required_servant(self):
        self.live.update(servant_1_name=None,round1_turn0_np=[1],round1_turn0_skill=[1])
        original=deepcopy(self.live)
        b,answer=self.prep(scripts=[],last=1)
        self.assertEqual(answer['locked'],[1])
        self.execute(b,last=1)
        self.assertEqual(self.actions[0],('assist',1,'角色1','角色2','角色3',[1]))
        self.assertEqual(self.live,original)
        self.assertEqual(self.counters,[2])

    def test_edited_saved_script_cannot_start(self):
        b,_=self.prep(first=2,last=2)
        self.path.write_text(json.dumps(strategy()),'utf8')
        with self.assertRaisesRegex(RuntimeError,'脚本已修改'):self.execute(b,first=2,last=2)
        self.assertEqual(self.actions,[])
        self.assertEqual(self.live,strategy())
        self.assertFalse(self.counters)

    def test_read_only_check_never_binds_or_modifies(self):
        b,_=self.prep(first=2,last=2,mode='check')
        before=self.game[:]
        with patch.object(bridge,'temporary_script',side_effect=AssertionError('read-only')):
            self.execute(b,'check',2,2)
        self.assertFalse(self.actions)
        self.assertEqual(self.game,before)
        self.assertEqual(self.live,strategy())

    def test_adjust_only_swaps_required_servant_and_restores_without_start(self):
        b,_=self.prep(first=2,last=2,mode='team')
        self.execute(b,'team',2,2)
        self.assertEqual(self.game,['@support','8','7','9','10','11'])
        self.assertEqual(self.live,strategy())
        self.assertFalse(self.actions)
        self.assertFalse(self.counters)
        self.assertFalse(self.leases)

    def test_original_script_remains_supported_with_auto_slots_off(self):
        self.live['servant_2_name']='角色3'
        original=deepcopy(self.live)
        b,_=self.prep(scripts=[],last=1,autoSlots=False)
        self.game[2]='3'
        with patch.object(bridge,'temporary_script',side_effect=AssertionError('no override')):
            self.execute(b,last=1)
        self.assertEqual(self.live,original)
        self.assertEqual(self.counters,[2])
        self.assertFalse(self.leases)

    def test_base_script_change_after_user_confirmation_blocks_action(self):
        b,_=self.prep()
        self.live['round1_turn0_np']=[1]
        with self.assertRaisesRegex(RuntimeError,'脚本.*变化'):self.execute(b)
        self.assertEqual(self.live['round1_turn0_np'],[1])
        self.assertFalse(self.actions)
        self.assertFalse(self.leases)

    def test_reject_nonexistent_and_duplicate_binding(self):
        for entries in ([self.mapping,self.mapping],[dict(self.mapping,formation=9)]):
            with self.assertRaises(RuntimeError):self.prep(scripts=entries)

    def test_auto_slots_never_override_explicit_dependencies(self):
        with self.assertRaisesRegex(RuntimeError,'第 2 位'):
            self.prep(fixedSlots=[1])
        self.live['round1_turn0_skill']=[7]
        with self.assertRaisesRegex(RuntimeError,'第 3 位'):
            self.prep()
