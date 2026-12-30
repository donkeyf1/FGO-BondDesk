"""不访问真实模拟器或操作系统进程的挂起恢复测试。"""
from contextlib import contextmanager
import struct
import unittest
from unittest.mock import Mock, patch

import mumu_wake as wake


BOUND=wake.Binding(16384,25101,1234567890123,r'C:\test\Hypervisor\MuMuVMMHeadless.exe')


def row(threads, *, pid=BOUND.pid, created=BOUND.created,more=False):
    record=bytearray(256+80*len(threads))
    struct.pack_into('<II',record,0,len(record) if more else 0,len(threads))
    struct.pack_into('<Q',record,32,created)
    struct.pack_into('<Q',record,80,pid)
    for i,(state,reason) in enumerate(threads):
        pos=256+80*i
        struct.pack_into('<QQ',record,pos+40,pid,1000+i)
        struct.pack_into('<II',record,pos+68,state,reason)
    return record


class WindowsThreadState(unittest.TestCase):
    def test_driver_wait_must_verify_all_actual_thread_counts(self):
        data=row([(5,5)]*113+[(5,0)])
        for answer in (True,False,None):
            verify=Mock(return_value=answer)
            self.assertIs(wake._parse_state(data,len(data),BOUND,verify_counts=verify),answer)
            verify.assert_called_once_with(BOUND.pid,set(range(1000,1114)))

    def test_all_or_none(self):
        for threads,expected in (
            ([(5,5),(5,12)],True),
            ([(5,5)]*114,True),
            ([(5,5)]*113+[(2,5)],False),
            ([(5,5)]*113+[(5,0)],False),
            ([(5,0)],False),
            ([(99,5)],None),
            ([],None),
        ):
            with self.subTest(threads=len(threads),expected=expected):
                data=row([(2,0)],pid=10,more=True)+row(threads)
                self.assertIs(wake._parse_state(data,len(data),BOUND),expected)

    def test_stale_and_ambiguous_not_valid(self):
        data=row([(5,5),(5,5)])
        damaged=[]
        for offset,value in ((0,8),(4,0xffffffff),(256+40,0),(256+48,0),(336+48,1000)):
            copy=bytearray(data)
            struct.pack_into('<I',copy,offset,value)
            damaged.append(copy)
        for buf in [data[:100],data[:-1],row([(5,5)],pid=2),row([(5,5)],created=3),*damaged]:
            self.assertIsNone(wake._parse_state(buf,len(buf),BOUND))
        self.assertIsNone(wake._parse_state(data,len(data)+1,BOUND))


class WakeTest(unittest.TestCase):
    def setUp(self):
        self.handle=object()
        self.log=Mock()
        self.eligible=Mock(return_value=True)
        self.opens=[]
        self.closed=[]
        @contextmanager
        def verified(port,expected=None,*,resume=False):
            self.assertEqual(port,BOUND.port)
            self.assertIn(expected,(BOUND,None))
            self.opens.append(resume)
            try:yield BOUND,self.handle
            finally:self.closed.append(resume)
        for name,value in (
            ('_verified',verified), ('_state',Mock(return_value=True)),
            ('owner',Mock(return_value=BOUND.pid)), ('_resume',Mock(return_value=True)),
        ):
            p=patch.object(wake,name,value)
            self.addCleanup(p.stop)
            p.start()
        p=patch.object(wake,'time')
        self.addCleanup(p.stop)
        p.start()

    def tearDown(self):
        self.assertEqual(self.opens,self.closed)

    def attempt(self):
        return wake.try_resume(BOUND,eligible=self.eligible,log=self.log)

    def test_bind_from_healthy_only(self):
        for serial in (None,'',123,'127.0.0.1:0','127.0.0.1:70000','host:16384',
                       '192.168.1.1:16384','emulator-5554','127.0.0.1:16384 '):
            self.assertIsNone(wake.bind(serial))
        self.assertFalse(self.opens)
        for status in (True,None,False):
            wake._state.return_value=status
            self.assertEqual(wake.bind('127.0.0.1:16384'),BOUND if status is False else None)
        self.assertEqual(self.opens,[False]*3)
        wake._resume.assert_not_called()

    def test_double_check_before_wake(self):
        self.assertTrue(self.attempt())
        self.assertEqual(self.opens,[False,True])
        wake.time.sleep.assert_called_once_with(.6)
        self.assertEqual(self.eligible.call_count,3)
        self.assertEqual(wake._state.call_count,2)
        wake._resume.assert_called_once_with(self.handle)
        self.log.assert_called_once()
        self.assertIn('等待',self.log.call_args.args[0])

    def test_pause_at_each_boundary(self):
        for count in range(3):
            self.eligible.side_effect=[True]*count+[False]
            self.assertFalse(self.attempt())
        wake._resume.assert_not_called()

    def test_active_or_partially_suspended_and_unknown(self):
        for values in ([False],[None],[True,False],[True,None],[True,OSError()]):
            wake._state.side_effect=values
            self.assertFalse(self.attempt())
        wake._resume.assert_not_called()

    def test_binding_lost_or_port_reassigned(self):
        self.assertIsNone(wake.is_suspended(None))
        self.assertFalse(wake.try_resume(None,eligible=self.eligible,log=self.log))
        with patch.object(wake,'_verified',side_effect=OSError()):
            self.assertIsNone(wake.bind('127.0.0.1:16384'))
            self.assertIsNone(wake.is_suspended(BOUND))
            self.assertFalse(self.attempt())
        wake.owner.return_value=BOUND.pid+1
        self.assertFalse(self.attempt())
        wake._resume.assert_not_called()

    def test_resume_refused_no_escalation(self):
        wake._resume.return_value=False
        self.assertFalse(self.attempt())
        wake._resume.assert_called_once_with(self.handle)
        self.assertIn('未重启',self.log.call_args.args[0])
