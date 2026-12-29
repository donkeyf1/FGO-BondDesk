"""Offline lineup tests. No adb, network or game actions."""
import ast
from contextlib import ExitStack, nullcontext
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch

import bbc_assist,bridge,device,engine,lineup,navigation,rotation_host,runner,stagegoals,watch

NAMES={'角色'+str(n):str(n) for n in range(1,15)}
ADDRESS='127.0.0.1:16384'

def cfg(**overrides):
    values=dict(server='CH',assistIdx=0,usedServant=[0,1,2],servant_0_name='角色1',servant_1_name='角色2',
                servant_2_name=None,servant_3_name=None,servant_4_name=None,servant_5_name=None,
                round1_turn0_skill=[2,3,[4,1],[5,1],[6,1],[11,1]],round1_turn0_np=[1])
    return dict(values,**overrides)

def row(n,ids=(0,2,3,4,5,6),fixed=(1,2)):
    return dict(start=n,end=n,tea=False,_own_only=True,_forms_ok=True,_fixed=list(fixed) if fixed is not None else None,
                slots=[dict(id=str(s) if s else '',name='角色'+str(s) if s else '助战',ce='',grand='',condition='',form='') for s in ids])

def plan():
    b=dict(quest=dict(name='测试',ap=40),steps=[row(1),row(2,(0,2,7,8,9,10))],feeds=[],runs=2,
           _forms_ok=True,_own_only=True,_fixed=[1,2],_manual=True)
    for step in b['steps']:
        for key in ('_fixed','_own_only','_forms_ok'):step.pop(key)
    return b


class Rules(TestCase):
    def test_custom_slots(self):
        for bad in [[True],[1,1],[0],[7],'1,2',{},[2.0]]:
            with self.assertRaises(ValueError):lineup.normalize(bad)
        self.assertEqual(lineup.normalize([5,3]),[3,5])
        self.assertEqual(lineup.fixed_slots(cfg(),[2]),{1,2})
        self.assertEqual(lineup.fixed_slots(cfg(round1_turn0_skill=[]),[]),{1})
        self.assertEqual(lineup.fixed_slots(cfg(servant_4_name='角色5'),None),{1,2,3,5})
        self.assertEqual(lineup.fixed_slots(cfg(servant_3_name='角色4',round1_turn0_skill=[[12,2,4]]),[2,4]),{1,2,4})

    def test_block_skills_targets_np_swap_and_reserve(self):
        for change in [dict(round1_turn0_skill=[7]),dict(round1_turn0_skill=[[4,3]]),dict(round2_turn1_np=[3]),
                       dict(round1_turn0_skill=[[12,2,4]]),dict(round3_extraSkill=[9]),dict(usedServant=[0,1,3])]:
            with self.subTest(change=change),self.assertRaisesRegex(RuntimeError,'依赖第'):
                lineup.fixed_slots(cfg(**change),[1,2])

    def test_swap_out_placeholder_all_front_reserve_pairs_and_directions(self):
        for front in (1,2,3):
            for reserve in (4,5,6):
                for pair in ([front,reserve],[reserve,front]):
                    with self.subTest(pair=pair):
                        script=cfg(round1_turn0_skill=[[12,*pair],front*3,[front*3-1,front]],
                                   round1_turn0_np=[front],usedServant=[reserve-1,0,1,2])
                        ref=lineup.references(script)
                        self.assertEqual(ref,{reserve:{'换人','技能','技能目标','宝具','操作序列'}})
                        script['round1_turn0_skill'].insert(0,front*3)
                        self.assertIn('技能',lineup.references(script)[front])

    def test_swap_real_script_front_is_free_only_after_swap(self):
        script=cfg(assistIdx=2,servant_2_name='角色3',servant_3_name='角色4',
                   usedServant=[3,0,1],round1_turn0_skill=[1,2,3,[12,2,4],4,[5,1],[6,1]])
        self.assertEqual(lineup.fixed_slots(script,[1,4]),{1,3,4})
        with self.assertRaisesRegex(RuntimeError,'第 4 位'):lineup.fixed_slots(script,[1])
        script['round1_turn0_skill'].insert(0,[1,2])
        with self.assertRaisesRegex(RuntimeError,'技能目标依赖第 2 位'):lineup.fixed_slots(script,[1,4])

    def test_swap_chain_card_order_and_rounds(self):
        cards=dict(card1=dict(cards=['2B']),card2=dict(cards=[]),card3=dict(cards=[]))
        script=dict(round2_turn0_np=[2],round1_turn10_skill=[[12,2,6],5],
                    round1_turn2_strategy=cards,round1_turn2_skill=[[12,2,5]],
                    round1_turn10_np=[2])
        self.assertEqual(lineup.references(script),{5:{'换人','选卡'},6:{'换人','技能','宝具'}})
        script['round3_turn0_skill']=[[12,2,5],6]
        self.assertIn('技能',lineup.references(script)[2])
        self.assertEqual(lineup.references(dict(reversed(list(script.items())))),lineup.references(script))

    def test_branch_does_not_assume_optional_swap(self):
        for script in (dict(round1_extraSkill=[[12,1,6]]),
                       dict(round1_turn0_skill=[['Start',1,[1]],[12,1,6],['End']])):
            ref=lineup.references(dict(script,round2_turn0_np=[1]))
            for n in (1,6):self.assertIn('宝具',ref[n])
        for pair in ([True,5],[2,2],[7,1],[0,4]):
            with self.assertRaises(RuntimeError):lineup.references(cfg(round1_turn0_skill=[[12,*pair]]))

    def test_strategies(self):
        s=dict(card1=dict(type=0,cards=[1]),card2=dict(type=1,cards=['3B','2A']),card3=dict(type=2,cards=[]))
        for key in ('round1_turn0_condition','round2_extraStrategy','round1_turn0_strategy'):
            with self.assertRaisesRegex(RuntimeError,'第 3 位'):
                lineup.fixed_slots(cfg(**{key:[s]}),[1,2])

    def test_condition_and_special_commands_protect_front_and_swap(self):
        for row in [[['Start',1,[1]],[12,2,4],['End']], [[-2,2],[12,2,4]]]:
            script=cfg(round1_turn0_skill=row,servant_2_name='角色3',servant_3_name='角色4')
            self.assertEqual(set(lineup.references(script)),{1,2,3,4})
        with self.assertRaises(RuntimeError):lineup.references(cfg(round1_turn0_skill=[['Start',1,[1]],4]))

    def test_unknown_script_never_guesses(self):
        for change in [dict(specialKeys=['custom']),dict(round1_turn0_skill=[['unknown']]),
                       dict(round1_turn0_strategy='unsupported'),dict(round1_other='unknown'),
                       dict(round1_turn0_np=[True])]:
            with self.assertRaises(RuntimeError):lineup.fixed_slots(cfg(**change),[1,2])

    def test_used_is_not_automatically_a_lock(self):
        self.assertTrue(bridge.same_config(cfg(),cfg(usedServant=[0,1])))
        self.assertFalse(bridge.same_config(cfg(usedServant=[0,1,2,4]),cfg(usedServant=[0,1])))
        self.assertFalse(bridge.same_config(cfg(round1_turn0_skill=[8]),cfg()))
        self.assertEqual(lineup.references(cfg()).keys(),{1,2})

    def test_compatible_with_bbc_python(self):
        ast.parse(bbc_assist.EXTENSION,feature_version=(3,6))

    def test_mismatched_companion_before_mutation(self):
        with patch.object(bridge,'_request',side_effect=RuntimeError('missing')):
            with self.assertRaisesRegex(RuntimeError,'新版 BBC'):bridge.slots_ready()


class Teams(TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.mock(runner,'_names',return_value=NAMES)
        self.mock(runner.ce,'_gallery',return_value=[])

    def mock(self,target,k,**kw):
        return self.stack.enter_context(patch.object(target,k,**kw))

    def test_owned_equipment_keys_exclude_support_and_allow_multiple_regular_four_stars(self):
        root=runner.ce.PLANNER
        first='迦勒底午餐时光'
        family=['英灵肖像：贞德','英灵肖像：阿蒂拉']
        cards=json.JSONDecoder().raw_decode((root/'catalog.js').read_text('utf-8-sig').split('=',1)[1].lstrip())[0]['ces']
        lower=next(c['name'] for c in cards if c['cost']==9 and '英灵逢魔' not in c['name'] and c['id']>0)
        with patch.object(runner.ce,'_gallery',return_value=[(s,0,None) for s in [first,lower,*family]]):
            test=row(1)
            a,b,c=test['slots'][:3]
            a['ce']=b['ce']=first+runner.MLB
            runner.targets(test,cfg())
            c['grand']=first+runner.MLB
            with self.assertRaisesRegex(RuntimeError,'自有礼装重复'):runner.targets(test,cfg())
            b['ce']=c['grand']=lower+runner.MLB
            runner.targets(test,cfg())
            b['ce'],c['grand']=[name+runner.MLB for name in family]
            with self.assertRaisesRegex(RuntimeError,'自有礼装重复'):runner.targets(test,cfg())

    def test_legacy(self):
        with self.assertRaisesRegex(RuntimeError,'第 3 位未填写'):runner.targets(row(1,fixed=None),cfg())
        self.assertEqual(runner.targets(row(1,fixed=None),cfg(servant_2_name='角色3'))[1],{0:'@support',1:'2',2:'3'})

    def test_only_two_locks(self):
        slots,locked,s=runner.targets(row(1),cfg())
        self.assertEqual(locked,{0:'@support',1:'2'})
        self.assertEqual(runner.sync_names(row(1),cfg(),slots),{'servant_2_name':'角色3'})
        self.assertEqual(s,1)
        self.assertEqual(runner.sync_names(row(1),cfg(servant_2_name='角色4'),slots),{'servant_2_name':'角色3'})

    def test_mash_keeps_bbc_form_on_fixed_and_fill_slots(self):
        with patch.dict(NAMES,{'玛修':'800100','奥特瑙斯':'800101','圣骑士':'800102'}):
            for form in ('圣骑士','奥特瑙斯','玛修'):
                config=cfg(servant_2_name=form)
                for fixed in ([1,2],[1,2,3],None):
                    step=row(1,(0,2,800100,4,5,6),fixed)
                    slots,locked,_=runner.targets(step,config)
                    self.assertEqual(slots[2]['id'],'800100')
                    self.assertEqual(runner.sync_names(step,config,slots),{})
            step=row(1,(0,2,800100,4,5,6))
            step['slots'][2]['form']='圣骑士'
            self.assertEqual(runner.sync_names(step,cfg()),{'servant_2_name':'圣骑士'})
            self.assertEqual(runner.sync_names(row(1),cfg(servant_2_name='圣骑士')),{'servant_2_name':'角色3'})

    def test_swap_filler_validates_across_stages_manual_and_auto(self):
        import scriptbank
        base=cfg(assistIdx=2,servant_2_name='角色3',servant_3_name='角色4',
                 usedServant=[3,0,1],round1_turn0_skill=[1,2,3,[12,2,4],4,[5,1],[6,1]])
        initial=deepcopy(base)
        steps=[row(n,(1,s,0,4,5,6)) for n,s in [(1,2),(86,7)]]
        for step in steps:step.pop('_fixed')
        self.assertEqual(scriptbank.matching_starts(base,steps,NAMES),[1,86])
        for fixed in ([1,4],None):
            bundle=dict(steps=steps,_own_only=True,_fixed=fixed,_auto_slots=True,_strict_slots=True)
            locked,sync=runner.validate_range(bundle,base,1,86)
            self.assertEqual(locked,[1,3,4])
            self.assertTrue(sync)
            self.assertEqual(runner.sync_names(dict(steps[1],_fixed=[1,4]),base,steps[1]['slots']),{'servant_1_name':'角色7'})
        self.assertEqual(base,initial)

    def test_automatic_support_and_front(self):
        a=cfg(assistIdx=1,round1_turn0_skill=[1],servant_0_name='角色2',servant_1_name='角色1')
        slots,locks,s=runner.targets(row(1,fixed=[1]),a)
        self.assertEqual(s,2)
        self.assertEqual(locks,{0:'2',1:'@support'})
        self.assertEqual([x['id'] for x in slots],['2','','3','4','5','6'])

    def test_reject_unknown_or_missing_front_id_before_changes(self):
        with self.assertRaisesRegex(RuntimeError,'图库'):runner.targets(row(1,(0,2,15,4,5,6)),cfg())
        with self.assertRaisesRegex(RuntimeError,'助战'):runner.targets(row(1),cfg(servant_0_name=None))
        with self.assertRaisesRegex(RuntimeError,'空缺'):runner.targets(row(1,(0,2,3,4,5,0)),cfg())
        with self.assertRaisesRegex(RuntimeError,'重复'):runner.targets(row(1,(0,2,3,4,5,5)),cfg())

    def test_slot_frozen_without_bbc_name(self):
        b=plan()
        b['_fixed']=[2,4]
        self.assertEqual(runner.validate_range(b,cfg(),1,1),([1,2,4],True))
        with self.assertRaisesRegex(RuntimeError,'第 2 局.*第 4 位'):runner.validate_range(b,cfg(),1,2)

    def test_cannot_replace_locked_or_support(self):
        d=device.Device(Mock(),lambda:False)
        d.support=2
        d.mutable=(2,3,4,5,6)
        with patch.object(device,'roster') as scan:
            for n in [1,2,7,0,False]:
                with self.assertRaises(RuntimeError):d.servant((None,None,'edit'),n,'5')
            scan.assert_not_called()

    def test_never_silently_swap_rows(self):
        slots,locked,s=runner.targets(row(1),cfg())
        ids=['@support','2','4','3','5','6']
        target=runner._resolve(slots,locked,s,ids)
        self.assertEqual(target,['@support','2','3','4','5','6'])
        self.assertEqual(runner.position_plan(ids,target,[3,4,5,6],s),([(4,3)],[]))

    def test_temporary_restores_on_error(self):
        prev=cfg()
        dev=SimpleNamespace(expected=prev,cancelled=lambda:False,log=Mock())
        changes={'servant_2_name':'角色3'}
        call=self.mock(bridge,'_request',return_value=dict(version=1,capable=True,idle=True))
        self.mock(bridge,'bbc_idle',side_effect=[prev,dict(prev,**changes),prev])
        with self.assertRaisesRegex(RuntimeError,'cancel'):
            with bridge.temporary_team(dev,prev,changes):
                self.assertEqual(dev.expected,dict(prev,**changes))
                raise RuntimeError('cancel')
        self.assertIs(dev.expected,prev)
        self.assertEqual([c.args[0] for c in call.call_args_list],['bond_slots_status','bond_slots_bind','bond_slots_release'])
        self.assertEqual(call.call_args_list[1].args[1]['token'],call.call_args_list[-1].args[1]['token'])

    def test_rejected_bind_preserves_reason_only_after_verified_idle(self):
        ready=dict(version=1,idle=True,capable=True)
        prev=cfg()
        dev=SimpleNamespace(expected=prev,cancelled=lambda:False,log=Mock())
        read=self.mock(bridge,'bbc_idle',return_value=prev)
        req=self.mock(bridge,'_request')
        for idle,msg in [(True,'拒绝编成'),(False,'未能确认 BBC 已还原')]:
            req.side_effect=[ready,RuntimeError('拒绝编成'),RuntimeError('未绑定'),dict(ready,idle=idle)]
            with self.assertRaisesRegex(RuntimeError,msg):
                with bridge.temporary_team(dev,prev,dict(servant_2_name='角色3')):self.fail('unexpected binding')
            self.assertIs(dev.expected,prev)
        self.assertEqual(read.call_count,3)
        dev.log.assert_not_called()

    def test_front_one_two_and_three(self):
        for idx in (0,1,2):
            support=3 if idx!=2 else 1
            d=device.Device(Mock(),lambda:False)
            d.mutable=(idx+1,)
            d.support=support
            before=['1','2','3','4','5','6']
            after=before[:]
            after[idx]='7'
            d.act=Mock(side_effect=[(None,None,'sv'),(None,None,'edit')])
            d.find_servant=Mock(return_value=((None,None,'sv'),(120,270)))
            with patch.object(device,'roster',side_effect=[before[:],after[:]]):
                d.servant((None,None,'confirm'),idx+1,'7')
            self.assertEqual(d.act.call_args_list[0].args[1],(device.CENTERS[idx],287))

    def test_script_changes_before_submission(self):
        dev=SimpleNamespace(expected=cfg(),cancelled=lambda:False,log=Mock())
        call=self.mock(bridge,'_request',return_value=dict(version=1,capable=True,idle=True))
        self.mock(bridge,'bbc_idle',return_value=cfg(round1_turn0_skill=[7]))
        with self.assertRaisesRegex(RuntimeError,'脚本已变化'):
            with bridge.temporary_team(dev,cfg(),dict(servant_2_name='角色3')):self.fail('unexpected binding')
        call.assert_called_once_with('bond_slots_status')

    def test_preflight_plan_key_and_full_range(self):
        folder=Path(self.stack.enter_context(TemporaryDirectory()))
        self.stack.enter_context(patch.object(engine,'STORE',folder/'progress'))
        self.stack.enter_context(patch.object(rotation_host.pd,'DATA',folder/'data'))
        self.mock(rotation_host.dc,'configure')
        self.mock(bridge,'bbc_idle',return_value=cfg())
        self.mock(bridge,'slots_ready')
        jobs=rotation_host.Jobs()
        b=plan()
        key=engine.key(b)
        jobs.plans[key]=(b,'')
        d=dict(key=key,first=1,last=2,mode='auto',serial=ADDRESS,fixedSlots=[2])
        result=jobs.preflight(d)
        self.assertEqual(result['locked'],[1,2])
        self.assertEqual(result['supportSlot'],1)
        self.assertEqual(engine.key(jobs.ticket[3]),key)
        with self.assertRaisesRegex(RuntimeError,'第 2 局'):jobs.preflight(dict(d,fixedSlots=[1,2,3]))

    def test_two_batches_offline(self):
        folder=Path(self.stack.enter_context(TemporaryDirectory()))
        self.stack.enter_context(patch.object(engine,'STORE',folder/'save'))
        self.mock(engine,'exclusive',return_value=nullcontext())
        self.mock(engine,'verify_launch')
        self.mock(engine,'validate',return_value='gold')
        self.mock(navigation,'assist_page',return_value=False)
        self.mock(navigation,'back_to_team')
        self.mock(bridge,'assist_ready')
        self.mock(bridge,'select_device')
        self.mock(bridge,'settings',return_value={'apple_type':'gold'})
        self.mock(bridge,'set_count')
        self.mock(bridge,'state',return_value={'device_running':False})
        initial=cfg()
        active=deepcopy(initial)
        history=[]
        def dispatch(cmd,args=None):
            if cmd=='bond_slots_status':return dict(version=1,idle=True,capable=True)
            if cmd=='bond_slots_bind':
                self.assertEqual(args['expected'],bridge.config_id(initial))
                active.update(args['values'])
            elif cmd=='bond_slots_release':active.update(initial)
            else:self.fail(cmd)
            return dict(success=True)
        self.mock(bridge,'_request',side_effect=dispatch)
        self.mock(bridge,'bbc_idle',side_effect=lambda:deepcopy(active))
        self.mock(device.Device,'guard',side_effect=lambda:deepcopy(active))
        self.mock(device.Device,'snap',return_value=(None,None,'confirm'))
        self.mock(device.Device,'wait',return_value=(None,None,'confirm'))
        current=['@support','2','11','12','13','14']
        def roster(*args):return current[:]
        self.mock(runner,'roster',side_effect=roster)
        self.mock(device,'roster',side_effect=roster)
        self.mock(runner,'_crowns',return_value=set())
        self.mock(runner,'faces')
        self.mock(device.Device,'find_servant',side_effect=lambda page,sid:(page,(101,int(sid))))
        def touch(frame,point,expect,target=None,save=False,**kw):
            if save:return (None,None,'confirm')
            if target:
                current[position[0]]=target
                return (None,None,'edit')
            self.assertEqual(point[1],287)
            position[0]=device.CENTERS.index(point[0])
            self.assertIn(position[0],[2,3,4,5])
            touched.append(position[0]+1)
            return (None,None,'sv')
        position=[None]
        touched=[]
        self.mock(device.Device,'act',side_effect=touch)
        def read(dev,frame,ids,*args,**kw):return frame,{(i,'ce'):'' for i in range(2,7)},set()
        self.mock(runner,'read_editor',side_effect=read)
        self.mock(runner,'read_cards',side_effect=read)
        def launch(dev,n,log,commit,*args,**kw):
            self.assertEqual(n,1)
            self.assertEqual(active,dev.expected)
            self.assertEqual(NAMES[active['servant_2_name']],current[2])
            self.assertEqual(kw['order'],[0,1,2,3,4])
            history.append((current[:],touched[:]))
            touched.clear()
            commit(1,'offline')
            return SimpleNamespace(won=1,capped=False)
        self.mock(watch,'launch',side_effect=launch)
        b=plan()
        updates=[]
        engine.run('auto',b,1,2,ADDRESS,Mock(),lambda:False,lambda n:updates.append(n))
        self.assertEqual(updates,[2,3])
        self.assertEqual(history,[(['@support','2','3','4','5','6'],[6,5,4,3]),(['@support','2','7','8','9','10'],[6,5,4,3])])
        self.assertEqual(active,initial)
        self.assertEqual(engine.resume_info(b)['state'],'done')

class Reorder(TestCase):
    def test_every_permutation_and_partial_replacements(self):
        from itertools import permutations
        for support in range(1,7):
            ids=list('abcde')
            ids.insert(support-1,'a') # 助战与自有从者同名
            free=[i for i in range(1,7) if i!=support]
            for own in permutations('abcdef',5):
                target=list(own)
                target.insert(support-1,'a')
                swaps,changes=runner.position_plan(ids,target,free,support)
                cur=ids[:]
                for src,dst in swaps:
                    self.assertIn(src,free)
                    self.assertIn(dst,free)
                    cur[src-1],cur[dst-1]=cur[dst-1],cur[src-1]
                for dst,sid in changes:
                    self.assertIn(dst,free)
                    self.assertNotIn(sid,[cur[i-1] for i in free])
                    cur[dst-1]=sid
                self.assertEqual(cur,target)
                self.assertEqual(len(changes),int('f' in target))

    def test_guard_positions(self):
        ids=list('abcdef')
        for free in ([2,3,4,6],[1,2,3,4,5,6]):
            with self.assertRaises(RuntimeError):runner.position_plan(ids,list('aecdbf'),free,1)
        d=device.Device(Mock(),lambda:False)
        d.support=1
        d.mutable=(2,3,4,6)
        d.act=Mock()
        for swaps in ([(1,3)],[(2,4),(5,6)],[(3,3)]):
            with self.assertRaises(RuntimeError):d.reorder((None,None,'confirm'),ids,swaps)
        d.act.assert_not_called()

    def test_wrong_drag_not_saved(self):
        d=device.Device(Mock(),lambda:False)
        d.support=1
        d.mutable=(2,3,4,5,6)
        ids=list('abcdef')
        frame=(None,None,'arrange')
        d.guard=d.run=Mock()
        d.peek=d.wait=d.act=Mock(return_value=frame)
        d.stable_home=Mock()
        with patch('device.roster',return_value=ids),patch('device.time.sleep'),self.assertRaisesRegex(RuntimeError,'不符'):
            d.reorder((None,None,'confirm'),ids,[(5,2)])
        self.assertFalse(any(c.kwargs.get('save') for c in d.act.call_args_list))

    def test_switch_cycle_rechecks_moved_cards_and_readonly_never_drags(self):
        before=['@support','2','3','4','5','6']
        after=['@support','5','3','2','4','6']
        step=row(8,(0,5,3,2,4,6))
        step['_switch']=True
        slots=step['slots']
        cards={(n,'ce'):'' for n in range(2,7)}
        for apply in (False,True):
            d=Mock()
            d.wait.return_value=(None,'before','confirm')
            d.reorder.return_value=((None,'after','confirm'),after)
            with patch.object(runner,'Device',return_value=d),patch.object(runner,'roster',return_value=before), \
                 patch.object(runner,'targets',return_value=(slots,{0:'@support',1:'5'},1)), \
                 patch.object(runner,'_crowns',return_value=set()), \
                 patch.object(runner,'read_cards',side_effect=lambda dev,frame,ids,s:(frame,cards,set())) as read:
                result=runner.prepare(step,cfg(),Mock(),lambda:False,apply)
                self.assertEqual(result['changed'],apply)
                self.assertEqual(result['same'],apply)
                self.assertEqual(read.call_args.args[2],after if apply else before)
                self.assertEqual(read.call_args.args[1][1],'after' if apply else 'before')
                if apply:d.reorder.assert_called_once_with(d.wait.return_value,before,[(5,2),(5,4)])
                else:d.reorder.assert_not_called()
                d.servant.assert_not_called()
