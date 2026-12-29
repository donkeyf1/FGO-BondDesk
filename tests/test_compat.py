"""Isolated compatibility tests. No controller, real device or player file required."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch,Mock
import io, zipfile
import numpy as np
import components as c
import bbc_assist as ba
import bridge, deskcfg as dc, emulators as em, filters as f

ONE='127.0.0.1:16384'
OLD='127.0.0.1:7555'
TWO='127.0.0.1:16416'
LD='emulator-5554'
A='1fcb6226-6431-421f-b8ef-7e7aa7cc7d0a'
B='f298d906-9345-446f-a510-b2a8bd974396'

def endpoints(a,b):
    def ep(z):return z if isinstance(z,dict) else dict(kind='Android',serial=z)
    return dict(snapshot=ep(a),operate=ep(b))

class BondReward(TestCase):
    def test_multiple_cards_and_bbc_grace(self):
        import navigation as n
        def frame(kind,color):
            a=np.full((720,1280,3),color,np.uint8)
            for key,x,y in ([('ceTouch',505,672),('ceFrame',548,48),('ceType',595,597)]
                    if kind==n.CE_SHOW else [('ceBack',3,10),('ceInfo',708,106),('ceSkill',518,471),('ceLabel',1162,62)]):
                t=n.REF[key]
                a[y:y+len(t),x:x+len(t[0])]=t
            return a
        dev=Mock()
        dev.cancelled.return_value=False
        cards=n.BondCardTask()
        def handle(a,active=False):
            dev.snap.return_value=(None,a,None)
            return cards.step(dev,a,n.bond_card_action(a),active=active)
        with patch('time.sleep'),patch('time.monotonic',return_value=10) as now, \
                patch('bridge.state',return_value={'device_running':True}):
            a=frame(n.CE_SHOW,80)
            self.assertFalse(handle(a,True))
            now.return_value=15
            self.assertFalse(handle(a,True))
            now.return_value=16
            self.assertTrue(handle(a,True))
            self.assertFalse(handle(a,True))
            for c in [110,160,205,250]:
                now.return_value+=1
                self.assertTrue(handle(frame(n.CE_SHOW,c)))
                if c>=160:self.assertTrue(handle(frame(n.CE_INFO,c)))
            self.assertEqual([c.args[-2:] for c in dev.run.call_args_list],
                    [(640,688)]*2+[(640,688),(35,40)]*3)
            dev.snap.return_value=(None,frame(n.CE_INFO,20),None)
            self.assertFalse(cards.step(dev,a,n.bond_card_action(a),active=True))
            now.return_value+=7
            self.assertFalse(cards.step(dev,a,n.bond_card_action(a),active=True))
            self.assertEqual(dev.run.call_count,8)

    def test_unplayed_raid_only_before_initial_feed(self):
        import lantern as l,navigation as n
        a=np.zeros((720,1280,3),np.uint8)
        a[172:238,710:1233,2]=245
        q=dict(name='漩涡·剃刀 追忆战α',ap=40)
        b=dict(quest=q,feeds=[dict(afterRun=0)])
        dev=Mock(first_raid=False)
        dev.snap.return_value=(None,a,None)
        with patch.object(l,'ispage',return_value=True),patch.object(n,'last_quest',return_value=None), \
                patch.object(l,'read',return_value=[('新！',.91),('AP40',.99),('旋涡·剃刀追忆战α',.8)]) as read,patch('time.sleep'):
            self.assertIsNone(l.first_location(dev,dict(quest=q,feeds=[dict(afterRun=1)]),a))
            read.assert_not_called()
            hit=l.first_location(dev,b,a)
            self.assertEqual(hit,(894,220))
            self.assertEqual(n.checked_card(dev,q,a,hit)[1],hit)
            self.assertIsNone(l.new_raid(a,dict(q,name='漩涡·剃刀 追忆战β')))
            self.assertIsNone(l.new_raid(a,dict(q,ap=30)))
            read.return_value[0]=('已完成',.98)
            with self.assertRaises(RuntimeError):n.checked_card(dev,q,a,hit)
            dev.run.assert_not_called()

    def test_advance_each_reward_immediately(self):
        import navigation as n
        dev=Mock()
        dev.cancelled.return_value=False
        def frame(*anchors):
            a=np.zeros((720,1280,3),np.uint8)
            for key,x,y in anchors:
                t=n.REF[key]
                a[y:y+len(t),x:x+len(t[0])]=t
            return None,a,None
        show=frame(('ceTouch',505,672),('ceFrame',548,48),('ceType',595,597))
        detail=frame(('ceBack',3,10),('ceInfo',708,106),('ceSkill',518,471),('ceLabel',1162,62))
        dev.snap.side_effect=[show,detail,(None,frame()[1],'confirm')]
        with patch.object(n,'targets'),patch.object(n,'_check_capacity'),patch.object(n,'assist_page',return_value=False),patch.object(n.apguard,'panel',return_value=None),patch('time.sleep'):
            n.back_to_team(dev,{}, {}, {})
        self.assertEqual([c.args[-2:] for c in dev.run.call_args_list],[(640,688),(35,40)])


    def test_show_and_detail_require_independent_anchors(self):
        import navigation as n
        for action,anchors in [
          ((n.CE_SHOW,(640,688)),[('ceTouch',505,672),('ceFrame',548,48),('ceType',595,597)]),
          ((n.CE_INFO,(35,40)),[('ceBack',3,10),('ceInfo',708,106),('ceSkill',518,471),('ceLabel',1162,62)])]:
            frame=np.zeros((720,1280,3),np.uint8)
            for key,x,y in anchors:
                t=n.REF[key]
                h,w=t.shape[:2]
                self.assertIsNone(n.bond_card_action(frame))
                frame[y:y+h,x:x+w]=t
            self.assertEqual(n._action(frame,{}),action)
            frame[:100]=0
            if action[0]==n.CE_SHOW:
                self.assertEqual(n.bond_card_action(frame),action)
                frame[590:630]=0
            self.assertIsNone(n.bond_card_action(frame))

class Preview(TestCase):
    def test_occluded_card(self):
        import runner as r
        dev=Mock()
        h=dict(x=807,y=608,remove_y=683,id='1',name='甲',mlb=True,current=False)
        page=(b'',None)
        with patch.object(r.ce,'preview_ce',return_value=dict(recognized=False)) as preview, \
             patch.object(r.ce,'find_ce',return_value=[]), \
             patch.object(r,'_preview_title',return_value=True) as title, \
             patch.object(r.ce,'remove_button',return_value=h) as button:
            r.confirm_selection(dev,page,h,'甲'+r.MLB,False)
            button.assert_called_once_with(None,medium=True)
            dev.act.assert_called_once()
            dev.reset_mock()
            for bad in (dict(x=647),dict(remove_y=510),dict(mlb=None),dict(name='乙')):
                with self.assertRaises(RuntimeError):r.confirm_selection(dev,page,dict(h,**bad),'甲'+r.MLB,False)
            title.return_value=False
            with self.assertRaises(RuntimeError):r.confirm_selection(dev,page,h,'甲'+r.MLB,False)
            title.return_value=True
            preview.return_value=dict(recognized=True,name='乙')
            with self.assertRaises(RuntimeError):r.confirm_selection(dev,page,h,'甲'+r.MLB,False)
            dev.act.assert_not_called()

class Address(TestCase):
    def setUp(self):
        self.ids={ONE:A,OLD:A,TWO:B,LD:A}
        def run(cmd,*_):
            if cmd[1]=='devices':
                return ''.join(s+'\tdevice\n' for s in self.ids)+'emulator-7890\toffline\n10.0.0.2:5555\tdevice\n'
            if cmd[1]=='list2':return '0,phone,11,22,1,111,222\n1,phone,0,0,0,-1,-1'
            if cmd[1]=='adb' and cmd[3]=='0':return A
            if cmd[1]=='-s':return self.ids[cmd[2]]
            raise AssertionError('unexpected operation')
        self.devices=em.Devices('adb',run,lambda:[('adb',Path('MuMuManager.exe')),('adb',Path('ldconsole.exe'))],
                                lambda m:{ONE:0,TWO:1})

    def test_routing_syntax(self):
        self.assertEqual(em.serial('LOCALHOST:16384'),ONE)
        self.assertEqual(em.address('{"host":"localhost","port":7555}'),OLD)
        self.assertEqual(em.address('{"host":"emulator-5554"}'),LD)
        for bad in ('localhost:0','127.0.0.1:65536','localhost:7555 xyz','10.0.0.1:7555',
                    'emulator-0','-s emulator-5554',[],None,'127.0.0.1:1\nshell'):
            self.assertFalse(em.serial(bad))

    def test_alias_verified(self):
        self.assertEqual(self.devices.verify(endpoints('localhost:7555',ONE),LD),OLD)
        self.assertEqual(set(self.devices.ports),set(self.ids))
        self.assertEqual(self.devices.pick(lambda x: x==TWO),TWO)
        self.assertFalse(self.devices.pick(lambda x:True))

    def test_never_treat_well_known_ports_as_identical_without_evidence(self):
        self.ids[OLD]=B
        with self.assertRaises(RuntimeError):self.devices.verify(endpoints(OLD,ONE))
        with self.assertRaises(RuntimeError):self.devices.verify(endpoints(OLD,OLD),ONE)

    def test_unreadable_identity(self):
        self.ids[OLD]=self.ids[ONE]='permission denied'
        with self.assertRaises(RuntimeError):self.devices.verify(endpoints(ONE,OLD))
        self.assertFalse(em.marker('00000000-0000-0000-0000-000000000000'))

    def test_mumu_fast_and_two_instances(self):
        fast=dict(kind='Mumudevice',index='1',app='0')
        self.assertEqual(self.devices.verify(endpoints(fast,TWO),TWO),TWO)
        with self.assertRaises(RuntimeError):self.devices.verify(endpoints(fast,OLD))
        with self.assertRaises(RuntimeError):self.devices.verify(endpoints(dict(fast,app=1),TWO))

    def test_ld_console_index_requires_same_boot(self):
        fast=dict(kind='LDdevice',index=0)
        self.assertTrue(self.devices.verify(endpoints(fast,LD),LD))
        with self.assertRaises(RuntimeError):self.devices.verify(endpoints(dict(fast,index=1),LD))
        with self.assertRaises(RuntimeError):self.devices.verify(endpoints(fast,TWO))
        with self.assertRaises(RuntimeError):self.devices.verify(endpoints(fast,dict(kind='Windows')))

    def test_bridge_uses_actual_endpoints_even_with_stale_preferences(self):
        cfg=dict(server='CH',assistIdx=0,servant_0_name='a',servant_1_name='b',servant_2_name='c',
                 snapshotDevice=['normal',ONE],operateDevice=['normal',ONE])
        replies={'get_config':{'config':cfg},'get_status':dict(ready=True,device_available=True,device_running=False,popup_queue_size=0),
                 'bond_devices':endpoints(ONE,TWO)}
        with patch.object(bridge,'_request',side_effect=lambda cmd:replies[cmd]),patch.object(dc,'devices',return_value=self.devices):
            with self.assertRaises(RuntimeError):bridge.bbc_idle(ONE)
            replies['bond_devices']=endpoints(OLD,ONE)
            self.assertEqual(bridge.bbc_idle(ONE),cfg)
            replies['bond_devices']={}
            with self.assertRaises(RuntimeError):bridge.bbc_idle(ONE)

class Filter(TestCase):
    def frame(self,dx,dy,active):
        img=np.zeros((720,1280,3),np.uint8)
        for name,x,y in [('rare',587+dx,116+dy),('svclass',606+dx,272+dy),('top',1125,113),
                         ('header',569,47),('decide',990,614),('reset',129,614)]:
            a=f.REF[name]
            h,w=a.shape[:2]
            img[y:y+h,x:x+w]=a if a.ndim==3 else a[:,:,None]
        for i,(x,y) in enumerate(f.CELLS):
            for start in (-74,61):
                img[y-17+dy:y+17+dy,x+start+dx:x+start+13+dx]=[220,230,250] if i in active else [155,70,50]
        return img

    def test_jitter(self):
        for dx,dy in [(-3,-8),(0,1),(4,6),(0,0)]:
            a=self.frame(dx,dy,{0,14})
            self.assertTrue(f.dialog(a))
            self.assertEqual(f.offset(a),(dx,dy))
            self.assertEqual(f.selected(a),{0,14})

    def test_missing_group_scrollbar_and_dialog(self):
        a=self.frame(0,0,set())
        a[250:312,590:690]=0
        self.assertFalse(f.at_top(a))
        a=self.frame(0,0,set())
        a[110:171,1120:1155]=0
        self.assertFalse(f.at_top(a))
        a[610:665,980:1128]=0
        self.assertFalse(f.dialog(a))

    def test_unstable_group_never_taps_a_class(self):
        menu=Mock()
        menu.active=False
        menu.a=np.zeros((720,1280,3),np.uint8)
        with patch.object(f,'Menu',return_value=menu),patch.object(f,'options',return_value=({1,5},'test')):
            with self.assertRaisesRegex(RuntimeError,'未进入全列表'):f.servants(Mock(),None,'id')
        menu.tap.assert_called_once_with((222,635))
        menu.apply.assert_not_called()
        menu.scroll.assert_not_called()

    def test_extra_intro_row_moves_class_and_star_buttons(self):
        menu=Mock(active=False,kind='sv')
        menu.a=self.frame(0,41,set())
        def tap(point,*,refresh=True):
            choices={(828,400):{8},(265,244):{0,8}}
            menu.a=self.frame(0,41,choices[point])
        menu.tap.side_effect=tap
        menu.apply.side_effect=lambda active,check:active and check(menu.a)
        with patch.object(f,'Menu',return_value=menu),patch.object(f,'options',return_value=({0,8},'骑兵 ★5')):
            self.assertTrue(f.servants(Mock(),None,'id'))
        menu.scroll.assert_not_called()
        self.assertEqual(f.selected(menu.a),{0,8})

    def test_small_scrollbar_displacement_requires_return_to_top(self):
        for pos in (107,115,116):
            with self.subTest(top=pos):
                menu=Mock(active=False,kind='sv')
                menu.a=self.frame(0,0,set())
                menu.a[94:175,525:1160]=0
                menu.a[pos:pos+44,1128:1145]=255
                menu.a[245:317,582:682]=0
                self.assertEqual(f._sv_thumb(menu.a),pos)
                def scroll(top):
                    self.assertTrue(top)
                    menu.a=self.frame(0,0,set())
                menu.scroll.side_effect=scroll
                f._top(menu)
                menu.scroll.assert_called_once_with(True)
                self.assertEqual(f._sv_state(menu.a),((0,0),set()))
                menu.tap.assert_not_called()

    def test_wrong_dialog_or_persistent_missing_titles_cannot_apply(self):
        menu=Mock(active=False,kind='sv')
        menu.a=self.frame(0,0,set())
        menu.a[95:159,540:771]=0
        menu.a[251:318,540:771]=0
        with patch.object(f,'Menu',return_value=menu),patch.object(f,'options',return_value=({8},'骑兵')):
            with self.assertRaisesRegex(RuntimeError,'匹配|未进入全列表'):
                f.servants(Mock(),None,'id')
        self.assertEqual(menu.scroll.call_count,2)
        menu.tap.assert_called_once_with((222,635))
        menu.apply.assert_not_called()
        menu.a[610:665,980:1128]=0
        menu.scroll.reset_mock()
        f._top(menu)
        menu.scroll.assert_not_called()

    def test_grid_text_can_replace_both_missing_titles(self):
        for dy in (0,41,-50):
            a=self.frame(0,dy,{0,8})
            a[116+dy:153+dy,587:692]=0
            a[272+dy:311+dy,606:674]=0
            if dy==-50:
                header=f.REF['header']
                h,w=header.shape[:2]
                a[47:47+h,569:569+w]=header if header.ndim==3 else header[:,:,None]
            for i in f.SV_LABELS:
                x,y=f.CELLS[i]
                label=f.REF['svLabel'+str(i)]
                h,w=label.shape
                a[y+dy-h//2:y+dy+h//2,x-w//2:x+w//2]=label[:,:,None]
            self.assertEqual(f._sv_state(a),((0,dy),{0,8}))
            a[182+dy:221+dy,160:1112]=0
            self.assertIsNone(f._sv_grid(a))

    def test_shifted_grid_and_short_thumb(self):
        for dx,dy in [(8,15),(-6,-13)]:
            a=self.frame(dx,dy,{1,10})
            a[143:170,1120:1155]=0
            self.assertEqual(f._sv_state(a),((dx,dy),{1,10}))
            x,y=f.CELLS[10]
            a[y+dy-12:y+dy+12,x+dx+61:x+dx+74]=0
            with self.assertRaisesRegex(RuntimeError,'颜色'):f._sv_state(a)

    def test_class_star_no_capture_between_taps(self):
        menu=object.__new__(f.Menu)
        menu.a=self.frame(0,0,set())
        menu.kind='sv'
        menu.valid=Mock(return_value=True)
        events=[]
        menu.dev=Mock()
        menu.dev.run.side_effect=lambda *a:events.append(a[3:])
        menu.refresh=lambda delay:events.append('refresh')
        f._tap_filters(menu,{0,8},(0,41))
        self.assertEqual(events,[(828,400),(265,244),'refresh'])

    def test_class_star_repair_only_missing_condition(self):
        for seen,need in [({0},8),({8},0)]:
            menu=Mock()
            menu.a=self.frame(0,0,seen)
            def tap(pt):
                self.assertEqual(pt,f.CELLS[need])
                menu.a=self.frame(0,0,{0,8})
            menu.tap.side_effect=tap
            self.assertEqual(f._settle(menu,{0,8},repair=True),(0,0))
            menu.tap.assert_called_once_with(f.CELLS[need])

    def test_no_repair_for_late_state_or_unexpected_selection(self):
        menu=Mock()
        menu.a=self.frame(0,0,{8})
        menu.refresh.side_effect=lambda _:setattr(menu,'a',self.frame(0,0,{0,8}))
        self.assertEqual(f._settle(menu,{0,8},repair=True),(0,0))
        menu.tap.assert_not_called()
        menu.a=self.frame(0,0,{0,8,9})
        menu.refresh.side_effect=None
        with self.assertRaises(f._Unstable):f._settle(menu,{0,8},repair=True)
        menu.tap.assert_not_called()

    def test_class_only_after_star_failed_twice(self):
        dev=Mock()
        menu=Mock(active=False)
        menu.a=self.frame(0,0,set())
        def tap(pt,*,refresh=True):
            menu.a=self.frame(0,0,set() if pt==(222,635) else {14})
        menu.tap.side_effect=tap
        menu.apply.side_effect=lambda active,check:active and check(menu.a)
        with patch.object(f,'Menu',return_value=menu):
            self.assertTrue(f.servants(dev,None,'1100300'))
        self.assertIs(dev.sv_group_only,True)
        self.assertEqual([c.args[0] for c in menu.tap.call_args_list],
                         [(1015,440),(265,203),(265,203),(222,635),(1015,440),(265,203)])
        menu.apply.assert_called_once()

    def test_transient_failure_retries_then_applies_target(self):
        dev=Mock()
        menu=Mock(active=False)
        menu.a=self.frame(0,0,set())
        menu.a[265:314,586:713]=0
        def tap(pt,*,refresh=True):
            menu.a=self.frame(0,0,{(222,635):set(),(1015,440):{14},(265,203):{0,14}}[pt])
        menu.tap.side_effect=tap
        menu.apply.side_effect=lambda active,check:active and check(menu.a)
        with patch.object(f,'Menu',return_value=menu):
            self.assertTrue(f.servants(dev,None,'1100300'))
        menu.scroll.assert_not_called()
        self.assertEqual(f.selected(menu.a),{0,14})

    def test_do_not_commit_if_dialog_was_lost(self):
        m=object.__new__(f.Menu)
        m.dev=Mock()
        m.dev.peek.return_value=(None,np.zeros((720,1280,3),np.uint8),None)
        with self.assertRaises(RuntimeError):m.apply(False,lambda a:True)
        m.dev.run.assert_not_called()

class Resources(TestCase):
    def test_split_and_migration(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            old=root/'原版'
            b=old/'BBchannel'
            exe=b/'dist/BBchannel64/BBchannel.exe'
            exe.parent.mkdir(parents=True)
            exe.touch()
            self.assertEqual(c.bbc_home(exe.parent),b)
            self.assertEqual(c.bbc_home(old),b)
            new=root/'识别组件'
            with patch.object(dc,'cfg',dict(maa=str(old),adb='keep',folder='keep2')):
                migrated=dc._resources(dc.cfg.copy(),new)
            layout=c.layout(migrated,root)
            self.assertEqual(layout/'BBchannel/dist/BBchannel64/BBchannel.exe',exe)
            self.assertEqual(layout/'resource/cn',new/'resource/cn')
            self.assertEqual((migrated['adb'],migrated['folder']),('keep','keep2'))

    def test_known_kit_extracts_only_needed_files(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            z=root/'fixture.zip'
            paths=['agent/custom/servant_list.json','python/python.exe','resource/base/model/OCR/keys.txt',
                   'resource/base/model/OCR/rec.onnx','bbcdll/bbc_tcp_server.py','resource/cn/image/AP_replenishment_UI.png',
                   'resource/cn/image/grand/grand_ap_insufficient.png','other/private.txt','BBchannel/script.txt']
            paths.extend('resource/base/image/'+n+'/fixture.png' for n in c.BASE_DIRS)
            paths.extend('resource/cn/image/'+n+'.png' for n in c.CN_IMAGES)
            with zipfile.ZipFile(z,'w') as out:
                for name in paths:out.writestr(name,b'fixture')
            with self.assertRaises(ValueError):c.import_zip(z,root,Mock())
            with patch.object(c,'ZIP_SIZE',z.stat().st_size),patch.object(c,'ZIP_SHA',c.file_hash(z)):
                kit=c.import_zip(z,root,Mock())
                self.assertTrue(c.has_ocr(kit))
                self.assertFalse(c.missing_resources(kit))
                self.assertFalse((kit/'other').exists())
                self.assertFalse((kit/'BBchannel').exists())
                def stop(msg,percent):
                    if percent>=80:raise ValueError('cancel')
                with self.assertRaises(ValueError):c.import_zip(z,root,stop)
                self.assertEqual(len(list(root.iterdir())),2)

    def test_resumable_download(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            partial=root/(c.ZIP_NAME+'.part')
            partial.write_bytes(b'abc')
            stream=io.BytesIO(b'def')
            stream.status=206
            stream.headers={'Content-Range':'bytes 3-5/6'}
            with patch.object(c,'ZIP_SIZE',6),patch.object(c,'ZIP_SHA',hashlib.sha256(b'abcdef').hexdigest()), \
                 patch('urllib.request.urlopen',return_value=stream) as fetch:
                self.assertEqual(c.download(root,Mock()).read_bytes(),b'abcdef')
                self.assertEqual(fetch.call_args.args[0].get_header('Range'),'bytes=3-')

    def test_adapter_must_be_complete(self):
        with TemporaryDirectory() as folder:
            base=Path(folder)
            layout=c.Layout(base/'kit',base/'bbc')
            exe=layout.bbc/'dist/BBchannel64/BBchannel.exe'
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b'executable')
            server=layout.resources/'bbcdll/bbc_tcp_server.py'
            server.parent.mkdir(parents=True)
            server.write_bytes(b'server')
            adapter=exe.parent/'_ctypes.pyd'
            adapter.write_bytes(b'test')
            with patch.object(ba,'VERSIONS',{c.file_hash(exe):'test'}),patch.object(ba,'SERVERS',{c.file_hash(server):'kit'}), \
                 patch.object(ba,'ADAPTER',{adapter.name:c.file_hash(adapter)}):
                with self.assertRaises(ValueError):ba.resolve(layout)
                other=server.with_name(adapter.name)
                other.write_bytes(b'test')
                self.assertEqual(ba.resolve(layout)[2],server.parent)
                other.write_bytes(b'changed')
                with self.assertRaises(ValueError):ba.resolve(layout)

    def test_sanitized_report(self):
        secret='private player-FOLDER-script'
        info=dict(items={k:dict(ok=True,label=secret) for k in ('maa','adb','resources','bbc')},
                  bbcVersion='3.96',comm='新版接口',ocr=True,device=dict(serial=ONE))
        with patch.object(dc,'status',return_value=info),patch.object(bridge,'_request',side_effect=RuntimeError(secret)):
            result=dc.diagnose(ONE)
        self.assertFalse(result['ok'])
        self.assertNotIn(secret,result['report'])
        self.assertNotIn(ONE,result['report'])
        self.assertIn(dc.VERSION,result['report'])

    def test_clean_machine_lists_missing_files_first(self):
        with TemporaryDirectory() as folder, patch.object(dc,'cfg',{}), patch.object(dc,'auto_path',None), \
             patch.object(dc,'USER',Path(folder)),patch.object(dc,'mumu_tools',return_value=[]), \
             patch.object(bridge,'_request',side_effect=RuntimeError('unavailable')):
            result=dc.diagnose()
        self.assertFalse(result['ok'])
        self.assertIn('BBC 完整包、识别资源、模拟器 ADB',result['report'])
        self.assertIn('请依次检查',result['note'])
