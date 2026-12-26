"""Offline coverage for the pre-spend OCR guard, unattended pauses and resuming."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import engine
import lantern
import rotation_host as host


class NameGuard(TestCase):
    def setUp(self):
        self.f=dict(name='终结的伊丽莎白',id='1102200',level=11,afterRun=33)
        self.names=[(self.f['name'],x) for x in (.818,.875)]
        self.extra=[(self.f['name'],x) for x in (.998,.991)]
        self.rest=[('10/10',.999),('10/11',.999),('10,000,000',1),('1',.999),('19',.999),('25,000,000',1)]

    def inspect(self,extra=None):
        with patch.object(lantern,'ispage',return_value=True), \
             patch.object(lantern,'read',side_effect=[self.names+self.rest,extra or self.extra]) as read:
            image=object()
            result=lantern.inspect(image,self.f)
            self.assertIs(read.call_args_list[-1].args[0],image)
            return result,read

    def test_matching_weak_full_names_need_two_strong_new_views(self):
        self.assertFalse(lantern.verified_name(self.f,self.names))
        result,read=self.inspect()
        self.assertEqual(result,(10000000,25000000))
        self.assertEqual(read.call_args_list[1].args[1],[[124,621,268,645],[120,620,272,644]])
        for bad in [('终结的伊丽莎',1),('伊丽莎白',1),(self.f['name'],.879)]:
            with self.assertRaisesRegex(RuntimeError,'开放.*前暂停'):
                self.inspect([self.extra[0],bad])

    def test_initial_mismatch_does_not_retry(self):
        for first in [('伊丽莎白',.99),('',0),('终结的伊丽沙白',.90)]:
            with patch.object(lantern,'read') as read, self.assertRaises(RuntimeError):
                lantern.check_name(None,self.f,[first,self.names[1]])
            read.assert_not_called()

    def test_alias_bound_to_id(self):
        alias=[('雾都弃子',.99)]*2
        f=dict(name='开膛手杰克',id='600500')
        self.assertTrue(lantern.verified_name(f,alias))
        self.assertFalse(lantern.verified_name(dict(f,id='600501'),alias))
        self.assertFalse(lantern.verified_name(f,alias[:1]))

    def test_level_fee_inventory_and_balance_still_required(self):
        self.assertEqual(self.inspect()[0],(10000000,25000000))
        for i,value in [(1,'10/12'),(2,'9,000,000'),(3,'2'),(4,'0'),(5,'2,000,000')]:
            old=self.rest[i]
            self.rest[i]=(value,.999)
            with self.assertRaises(RuntimeError):self.inspect()
            self.rest[i]=old

    def test_already_submitted_never_resends(self):
        dev=Mock()
        with patch.object(lantern.pd,'feed_record',return_value={'state':'sending'}), self.assertRaises(RuntimeError):
            lantern.spend(dev,self.f,'test','plan')
        dev.run.assert_not_called()


class SuccessReceipt(TestCase):
    def test_thin_digits_need_two_matching_recrops(self):
        weak=[('11/11',.529),('11/12',1)]
        good=[('11/11',.987),('11/12',.999)]
        wrong=[('11/11',.98),('11/13',.97)]
        with patch.object(lantern,'ispage',return_value=True):
            with patch.object(lantern,'read',side_effect=[weak,good+good]):
                lantern.completed(None,12)
            for initial,extra in ((weak,good+wrong),(weak,wrong+good),(wrong,good+good),
                                  ([weak[0],wrong[1]],good+good)):
                with patch.object(lantern,'read',side_effect=[initial,extra]),self.assertRaises(RuntimeError):
                    lantern.completed(None,12)

    def test_full_confirmation_only_once_after_animation_and_low_score(self):
        from contextlib import ExitStack
        profile='b'*24
        feed=dict(id=1,name='测试',level=12,afterRun=20)
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.return_value=(None,'stable',None)
        weak=[('11/11',.529),('11/12',1)]
        good=[('11/11',.99),('11/12',.99)]
        with TemporaryDirectory() as folder,ExitStack() as stack:
            def mock(name,**kw):
                return stack.enter_context(patch.object(lantern,name,**kw))
            stack.enter_context(patch.object(lantern.pd,'DATA',Path(folder)))
            stack.enter_context(patch('time.sleep'))
            mock('_prepare_people',return_value='stable')
            mock('_people',return_value=True)
            mock('target',return_value=(135,260))
            mock('same',return_value=True)
            mock('popup')
            mock('inspect',return_value=(12000000,40000000))
            mock('ispage',return_value=True)
            mock('read',side_effect=[weak,good+good,[('28,000,000',.99)]])
            self.assertEqual(lantern.spend(dev,feed,profile,'plan'),12000000)
            self.assertEqual(lantern.pd.feed_record(profile,1,12)['state'],'done')
            with self.assertRaises(RuntimeError):
                lantern.spend(dev,feed,profile,'plan')
            taps=[c.args[-2:] for c in dev.run.call_args_list]
            self.assertEqual(taps,[(180,403),(135,260),(1140,667),(841,590),(639,661)])

    def test_different_receipt_cannot_be_completed(self):
        dev=Mock()
        f=dict(id=1,level=12,afterRun=25)
        for state in ('sending','done'):
            with patch.object(lantern.pd,'feed_record',return_value=dict(state=state,plan='other',afterRun=25)),self.assertRaises(RuntimeError):
                lantern.finish_spend(dev,f,'profile','plan',12000000,50000000)
        dev.run.assert_not_called()
        dev.snap.assert_not_called()


class AnimatedOpen(TestCase):
    def test_pulsing_label_must_still_match_its_own_button(self):
        import numpy as np
        import cv2
        x,y,t=lantern.CONTROLS['open']
        h,w=t.shape[:2]
        for scale in (.94,1.,1.04,1.08):
            a=np.zeros((720,1280,3),np.uint8)
            b=cv2.resize(t,None,fx=scale,fy=scale)
            u,v=b.shape[:2]
            i,j=x+(w-v)//2,y+(h-u)//2
            a[j:j+u,i-250:i-250+v]=b
            self.assertFalse(lantern.ispage(a,'open'))
            a[j:j+u,i:i+v]=b
            self.assertTrue(lantern.ispage(a,'open'))
            self.assertFalse(lantern.ispage(a,'title','select','open','cost'))

    def test_animation_retries_reading_but_only_taps_once(self):
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.side_effect=[(None,x,None) for x in [True,False,True,True]]
        with patch('time.sleep'):
            lantern.press(dev,bool,(1140,667))
        dev.run.assert_called_once_with('shell','input','tap',1140,667)

    def test_changed_target_never_tapped(self):
        dev=Mock()
        dev.cancelled.return_value=False
        dev.snap.side_effect=[(None,True,None),(None,False,None)]
        with self.assertRaises(RuntimeError):
            lantern.press(dev,bool,(1140,667),0)
        dev.run.assert_not_called()


class Overnight(TestCase):
    def test_unattended_dialog_survives_idle_and_resets_deadline(self):
        jobs=host.Jobs()
        jobs.last=0
        with patch.object(host.time,'monotonic',return_value=14400) as clock:
            self.assertFalse(jobs.in_use())
            jobs.pause_dialogs=1
            self.assertTrue(jobs.in_use())
            box=Mock()
            with patch('ctypes.windll',SimpleNamespace(user32=SimpleNamespace(MessageBoxW=box)),create=True):
                jobs.notify_pause('测试')
            box.assert_called_once()
            self.assertTrue(jobs.in_use())
            clock.return_value+=181
            self.assertFalse(jobs.in_use())
            jobs.busy=True
            self.assertTrue(jobs.in_use())

    def test_saved_feeds_must_resume_at_next_unsettled_run(self):
        key='a'*24
        jobs=host.Jobs()
        feed=dict(name='测试',id='123400',level=11,afterRun=33)
        jobs.plans[key]=(dict(runs=250,quest={'name':'测试'},steps=[],feeds=[feed],_manual=True),'b'*24)
        with TemporaryDirectory() as tmp, patch.object(engine,'STORE',Path(tmp)), \
             patch.object(host.pd,'DATA',Path(tmp)/'sync'), patch.object(host.dc,'configure'), \
             patch.object(host.dc,'status',return_value=dict(ocr=True)):
            host.pd.write(Path(tmp)/(key+'.json'),dict(state='feeds',pending=True,next=34,last=250))
            host.save_run(key,1,33)
            req=dict(key=key,mode='auto',serial='127.0.0.1:12345',last=250,autoFeed=True,limit=1)
            for n in (7,33,35):
                with self.assertRaises(RuntimeError):jobs.preflight(dict(req,first=n))
            with self.assertRaisesRegex(RuntimeError,"梦火数"):jobs.preflight(dict(req,first=34,limit=0))
            answer=jobs.preflight(dict(req,first=34))
            self.assertTrue(answer['ack'])
            self.assertEqual(answer['events'],[feed])
            self.assertFalse(jobs.busy)
            self.assertEqual(host.history(key)['intervals'],[[1,33]])
