import unittest,tempfile
from pathlib import Path
from unittest.mock import patch,Mock
import numpy as np
import ds_recovery as ds
import resultvision as rv
import navigation as nav

class Recovery(unittest.TestCase):
    def setUp(self):
        self.frame=np.ones((720,1280,3),np.uint8)
        self.quest={'name':'Ｍ·光谱 追忆战α'}

    def test_config(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(ds,'CONFIG',Path(folder)/'test.json'),patch.dict(ds.os.environ,{'DEEPSEEK_API_KEY':''}):
            self.assertFalse(ds.enabled())
            with self.assertRaises(RuntimeError):ds.api(dict(op='ds-save',enabled=True))
            if ds.os.name=='nt':
                key='fake-offline-sample'
                r=ds.api(dict(op='ds-save',enabled=True,token=key))
                self.assertTrue(r['enabled'])
                self.assertNotIn(key,ds.CONFIG.read_text())
                self.assertEqual(ds.secret(ds.settings()),key)
                ds.api(dict(op='ds-clear'))
                self.assertFalse(ds.enabled())

    def test_replay(self):
        with patch.object(rv,'detect_frame',return_value={'kind':'support_lost'}):
            self.assertEqual(ds.local_point(self.frame,dict(action='exit',x=641,y=561),self.quest),(640,561))
        with patch.object(rv,'detect_frame',return_value={'kind':'unknown'}),patch.object(nav,'assist_page',return_value=False),patch.object(nav,'last_quest',return_value=(881,211)):
            self.assertEqual(ds.local_point(self.frame,dict(action='quest',x=926,y=228,name='M·光谱追忆战α'),self.quest),(881,211))
            for value in [dict(action='quest',x=926,y=228,name='其他'),dict(action='quest',x=-9,y=228,name=self.quest['name']),dict(action='buy',x=840,y=640)]:
                with self.assertRaises(RuntimeError):ds.local_point(self.frame,value,self.quest)

    def test_no_unverified_taps(self):
        dev=Mock(ds_quest=self.quest,bbc_active=False)
        dev.cancelled.return_value=False
        dev.snap.return_value=(None,self.frame,None)
        with patch.object(ds,'enabled',return_value=True),patch.object(ds,'incident') as log,patch.object(ds,'decide',return_value=dict(action='buy',x=830,y=660)) as decide:
            self.assertFalse(ds.fallback(dev,self.frame,'种火页面'))
            log.assert_called_once()
            dev.run.assert_not_called()
            dev.bbc_active=True
            self.assertFalse(ds.fallback(dev,self.frame,'种火页面'))
            decide.assert_called_once()

    def test_card_crop(self):
        q=dict(name='Ｍ·光谱 追忆战α')
        for name,want in [('M·光谱 追忆战α','quest'),('其他','stop')]:
            with patch.object(nav,'last_quest',return_value=(881,211)),patch.object(ds,'secret',return_value=''),patch.object(ds,'request',return_value=dict(action='quest',name=name,last=True)):
                self.assertEqual(ds.decide(self.frame,q['name'])['action'],want)

    def test_timeout_cancel_stale_and_bad_response(self):
        for mode in ('timeout','cancel','changed','outside','stop'):
            dev=Mock(ds_quest=self.quest,bbc_active=False)
            dev.cancelled.return_value=mode=='cancel'
            dev.snap.return_value=(None,self.frame*255 if mode=='changed' else self.frame,None)
            result=dict(action='stop' if mode=='stop' else 'next',x=7000 if mode=='outside' else 640,y=650)
            with patch.object(ds,'incident'),patch.object(ds,'enabled',return_value=True),patch.object(ds.time,'sleep'),patch.object(ds,'decide',return_value=result) as decide:
                if mode=='timeout':
                    decide.side_effect=RuntimeError('timeout')
                    with self.assertRaises(RuntimeError):ds.fallback(dev,self.frame,'结算回关')
                    self.assertEqual(decide.call_count,2)
                else:
                    self.assertEqual(ds.fallback(dev,self.frame,'结算回关'),mode=='changed')
                dev.run.assert_not_called()

    def test_mask(self):
        self.assertEqual(ds.sanitized(self.frame)[560,100,0],0)
        self.assertEqual(self.frame[560,100,0],1)

    def test_first_raid_and_pending_lantern_advice_no_direct_click(self):
        dev=Mock(ds_quest=self.quest,bbc_active=False)
        dev.cancelled.return_value=False
        dev.snap.return_value=(None,self.frame,None)
        a=dict(action='new_raid',x=894,y=220,name=self.quest['name'])
        with patch.object(ds,'enabled',return_value=True),patch('lantern.new_raid',return_value=(894,220)):
            self.assertFalse(ds.apply_hint(dev,self.frame,'梦火首战回关',dict(a,x=28)))
            self.assertFalse(ds.apply_hint(dev,self.frame,'梦火首战回关',dict(a,name='错关')))
            self.assertTrue(ds.apply_hint(dev,self.frame,'梦火首战回关',a))
            self.assertTrue(dev.first_raid)
            self.assertTrue(ds.apply_hint(dev,self.frame,'梦火已提交',dict(action='wait')))
            for act in ('close','retry','recheck','next','confirm'):
                self.assertFalse(ds.apply_hint(dev,self.frame,'梦火已提交',dict(action=act,x=400,y=560)))
            dev.run.assert_not_called()


class StallTests(unittest.TestCase):
    def setUp(self):
        self.dev=Mock(ds_quest={'name':'test'},bbc_active=True,expected={})
        self.dev.cancelled.return_value=False
        self.a=np.zeros((720,1280,3),np.uint8)
        self.enterContext(patch.object(ds,'enabled',return_value=True))
        self.enterContext(patch.object(ds,'incident'))

    def test_menu_recovery_only_after_ember_receipt(self):
        dev=self.dev
        dev.bbc_active=False
        stage='种火处理后回关'
        dev.snap.return_value=(None,self.a,None)
        ans=dict(action='back_menu',x=90,y=45)
        with patch('embers.return_menu',return_value='强化') as menu,patch.object(ds,'_checked_tap',return_value=True) as tap:
            self.assertFalse(ds.apply_hint(dev,self.a,'种火页面',ans))
            self.assertFalse(ds.apply_hint(dev,self.a,stage,dict(ans,y=550)))
            menu.return_value=''
            self.assertFalse(ds.apply_hint(dev,self.a,stage,ans))
            menu.side_effect=['强化','', '强化','强化']
            self.assertTrue(ds.apply_hint(dev,self.a,stage,ans))
            tap.assert_not_called()
            self.assertTrue(ds.apply_hint(dev,self.a,stage,ans))
            tap.assert_called_once_with(dev,stage,'back_menu',90,45,self.a)
        dev.run.assert_not_called()

    def test_advice_wait_and_stale_screen_are_distinct(self):
        d=self.dev
        d.bbc_active=False
        d.snap.return_value=(None,self.a,None)
        with patch.object(ds,'decide',return_value=dict(action='wait')) as decide:
            answer=ds.advise(d,self.a,'网络重连',d.ds_quest)
            self.assertTrue(ds.apply_hint(d,self.a,'网络重连',answer))
            self.assertIn('建议等待',d.log.call_args.args[0])
            self.assertNotIn('变化',d.log.call_args.args[0])
            with patch.object(ds.time,'monotonic',return_value=d._ds_last_wait[2]+12):
                ds.advise(d,self.a,'网络重连',d.ds_quest)
            self.assertIn('12 秒，画面仍相同',decide.call_args.kwargs['progress'])
            self.assertEqual(ds._waiting_context(d,self.a,'助战选择',d.ds_quest),'')
        self.assertTrue(ds.apply_hint(d,self.a+50,'网络重连',dict(action='retry',x=650,y=550)))
        self.assertIn('画面已变化',d.log.call_args.args[0])
        d.run.assert_not_called()

    def test_bbc_stall_is_local_even_if_ai_is_on(self):
        import diagnostics
        w=diagnostics.BBCStallWatch()
        with patch.object(ds,'decide') as decide,patch.object(ds,'request') as api,patch('diagnostics.stall') as stall:
            for t in [0,10,12,14,30,60]:
                self.assertIsNone(w.observe(self.a,'k',t,'test',12))
            stall.assert_called_once_with('test',12)
            w.observe(self.a+80,'k',61,'test',12)
            w.observe(self.a+80,'k',74,'test',12)
            self.assertEqual(stall.call_count,2)
            decide.assert_not_called()
            api.assert_not_called()

    def test_close_then_retry_resnap_until_task_ready(self):
        d=self.dev
        d.bbc_active=False
        screens=[self.a,self.a+64,self.a+128]
        state=[0]
        d.snap.side_effect=lambda:(None,screens[state[0]],None)
        def tap(*args):state[0]+=1
        d.run.side_effect=tap
        answers=[dict(action='close',x=615,y=562),dict(action='retry',x=812,y=533)]
        with patch('time.sleep'),patch.object(ds,'decide',side_effect=answers) as decide, \
                patch('lantern.read',side_effect=[[('关闭',1.)],[('重试',1.)]]):
            ok=ds.fallback(d,self.a,'网络重连',ready=lambda frame:frame[1] is screens[2])
        self.assertTrue(ok)
        self.assertEqual([c.args[-2:] for c in d.run.call_args_list],[(615,562),(812,533)])
        self.assertEqual(decide.call_args.kwargs['history'],(('close',615,562),))
        self.assertIs(decide.call_args.args[0],screens[1])
        self.assertFalse(d._ds_in_step)

    def test_fake_done_never_skips_local_readiness(self):
        self.dev.bbc_active=False
        self.dev.snap.return_value=(None,self.a,None)
        with patch.object(ds,'decide',return_value={'action':'done'}):
            self.assertFalse(ds.fallback(self.dev,self.a,'种火页面',ready=lambda frame:False))
        self.dev.run.assert_not_called()

    def test_assist_never_sends_frames_or_stops_active_worker(self):
        import bridge,diagnostics
        d=self.dev
        d.guard.return_value={}
        d.snap.return_value=d.peek.return_value=(None,self.a,'confirm')
        with patch.object(bridge,'assist_ready'),patch.object(nav,'assist_page',return_value=True), \
             patch.object(nav,'_check_capacity'),patch.object(rv,'detect_frame',return_value=dict(kind='unknown')), \
             patch.object(bridge,'state',return_value=dict(device_running=False)),patch('time.sleep'), \
             patch.object(ds,'decide') as ai,patch.object(ds,'fallback') as recovery, \
             patch.object(diagnostics.BBCStallWatch,'observe',return_value='reselect') as watch, \
             patch.object(bridge,'_request',side_effect=[{},dict(state='working'),dict(state='working'),dict(state='done')]) as req:
            self.assertEqual(nav._select_support(d,{},{})[2],'confirm')
            self.assertEqual([c.args[0] for c in req.call_args_list if 'status' not in c.args[0]],['bond_assist_select'])
            watch.assert_called_once()
            ai.assert_not_called()
            recovery.assert_not_called()
            d.run.assert_not_called()

    def test_bbc_becomes_busy_during_model_retry(self):
        d=self.dev
        d.bbc_active=False
        d.guard.side_effect=[{}, RuntimeError('BBC 正在执行')]
        with patch.object(ds,'decide',side_effect=RuntimeError('timeout')) as decide,patch('time.sleep'):
            with self.assertRaisesRegex(RuntimeError,'BBC 正在执行'):
                ds.advise(d,self.a,'礼装预览',d.ds_quest)
            decide.assert_called_once()
            d.run.assert_not_called()

    def test_granted_recheck_never_taps_model_point(self):
        self.dev.bbc_active=False
        self.dev.snap.return_value=(None,self.a,None)
        for stage,act in [('卡片尺寸','recheck'),('从者筛选','reset_filter'),('礼装预览','recheck'),('助战选择','reselect')]:
            with patch('time.sleep'):
                self.assertTrue(ds.apply_hint(self.dev,self.a,stage,dict(action=act,x=35,y=99)))
        self.assertFalse(ds.apply_hint(self.dev,self.a,'梦火页面',dict(action='reselect')))
        self.dev.run.assert_not_called()

    def test_last_round_five_levels_and_card_count_once(self):
        import bridge,watch
        d=self.dev
        def frame(*anchors):
            a=self.a.copy()
            for key,x,y in anchors:
                t=nav.REF[key]
                a[y:y+len(t),x:x+len(t[0])]=t
            return a
        up=frame(('bondMessage',698,324),('resultTitle',526,32))
        show=frame(('ceTouch',505,672),('ceType',595,597))
        info=frame(('ceBack',3,10),('ceInfo',708,106),('ceSkill',518,471),('ceLabel',1162,62))
        active=dict(device_running=True,battle_settings=dict(run_times=1,battle_type_index=0))
        inactive=dict(active,device_running=False)
        frames=[self.a,up,up,up,show,info,up,up,up,up,self.a]
        d.snap.side_effect=[(None,a,None) for a in frames]
        def detect(a):
            if a is up:return dict(kind='victory',proof=True,evidence='reward',bond_reward=True)
            return dict(kind='battle' if d.snap.call_count==1 else 'unknown',proof=False,evidence='')
        wins=[]
        with patch.object(bridge,'start_batch',side_effect=lambda n,c,send:send()),patch.object(bridge,'state',side_effect=[active]*3+[inactive]*20),patch.object(rv,'detect_frame',side_effect=detect),patch('time.sleep'),patch('time.monotonic',side_effect=iter(range(0,500,3))):
            watch.launch(d,1,d.log,lambda n,msg:wins.append(n),d.cancelled)
        self.assertEqual(wins,[1])
        self.assertEqual([c.args[-2:] for c in d.run.call_args_list],[(641,641),(640,688),(35,40)]+[(641,641)]*4)


    def test_center_advice_on_bond_uses_local_target_only(self):
        self.dev.bbc_active=False
        for name,x,y in [('bondMessage',698,324),('resultTitle',526,32)]:
            t=nav.REF[name]
            self.a[y:y+len(t),x:x+len(t[0])]=t
        reply=dict(action='next',x=640,y=360)
        screen=(None,self.a,None)
        self.dev.snap.side_effect=[screen,(None,np.zeros_like(self.a),None),screen,screen]
        with patch('time.sleep'):
            self.assertFalse(ds.apply_hint(self.dev,self.a,'结算回关',reply))
            self.dev.run.assert_not_called()
            self.assertTrue(ds.apply_hint(self.dev,self.a,'结算回关',reply))
            self.dev.run.assert_called_once_with('shell','input','tap',641,641)
