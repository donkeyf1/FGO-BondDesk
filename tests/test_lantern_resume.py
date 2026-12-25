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
