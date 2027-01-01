"""Update packaging, handover and rollback tests. No user installations or child processes."""
import hashlib
import io
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import zipfile

import desktop
import release_update
import update_install as install
import update_worker as worker


def manifest(value):
    files={s:value for s in worker.ENTRIES if s not in ('runtime','notices')}
    files.update({name:value for name in ('runtime/build-id.txt','runtime/web/index.html',
                                          'runtime/'+worker.HELPER,'notices/readme.txt')})
    index={k:hashlib.sha256(v).hexdigest() for k,v in files.items()}
    files[install.INDEX]=json.dumps(index).encode()
    return files


def write_files(folder, data):
    for name,body in data.items():
        target=folder/name
        target.parent.mkdir(exist_ok=True,parents=True)
        target.write_bytes(body)


def make_zip(files, extra=()):
    raw=io.BytesIO()
    with zipfile.ZipFile(raw,'w',zipfile.ZIP_DEFLATED) as dest:
        for key,value in files.items():
            dest.writestr('BondDesk/'+key,value)
        for name,body in extra:
            dest.writestr(name,body)
    return raw.getvalue()


class Upgrade(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name).resolve()
        self.root=self.base/'羁绊 手帐'
        self.stage=self.root/(worker.PREFIX+'a'*32)
        self.path=self.base/'update.zip'
        self.incoming=self.stage/'new'
        self.stage.mkdir(parents=True)
        self.old=manifest(b'old')
        self.new=manifest(b'new')
        write_files(self.root,self.old)
        self.extras={'BBchannel/settings/sample.json':b'user','my-team.json':b'book'}
        write_files(self.root,self.extras)

    def unpack(self,raw):
        self.path.write_bytes(raw)
        install.unpack(self.path,hashlib.sha256(raw).hexdigest(),len(raw),self.incoming)

    def check_install(self,files):
        for key,expected in (files|self.extras).items():
            self.assertEqual((self.root/key).read_bytes(),expected,key)

    def test_only_verified_newer_stable_can_be_installed(self):
        handler=release_update.Updates('1.2.0-beta',self.base)
        release={'latest':'1.2.0','available':True,'name':'BondDesk-1.2.0-win-x64.zip','size':100}
        handler.release=release
        handler.verified_digest='a'*64
        for phase in ('idle','checking','downloading','verifying','cancelled','error'):
            handler.phase=phase
            self.assertRaises(RuntimeError,handler.installation,'1.2.0')
        handler.phase='ready'
        self.assertEqual(handler.installation('1.2.0'),(handler.root/release['name'],'a'*64,100))
        for version in ('1.2.1','v1.2.0','../other',None):
            self.assertRaises(RuntimeError,handler.installation,version)
        handler.current='1.2.0'
        self.assertRaises(RuntimeError,handler.installation,'1.2.0')
        handler.current='1.0.0'
        handler.close()
        self.assertRaises(RuntimeError,handler.installation,'1.2.0')

    def test_archive_and_file_hash_checked_again(self):
        raw=make_zip(self.new)
        self.path.write_bytes(raw)
        for digest,size in [('0'*64,len(raw)),(hashlib.sha256(raw).hexdigest(),len(raw)-1)]:
            with self.assertRaises(install.InstallError):
                install.unpack(self.path,digest,size,self.incoming)
            self.assertFalse(self.incoming.exists())
        self.new['runtime/build-id.txt']=b'changed'
        self.assertRaises(install.InstallError,self.unpack,make_zip(self.new))
        self.check_install(self.old)

    def test_unexpected_names_cannot_modify_the_installation(self):
        link=zipfile.ZipInfo('BondDesk/runtime/link')
        link.create_system=3
        link.external_attr=(stat.S_IFLNK|0o777)<<16
        for path in ('../user','BondDesk/runtime/../../x','BondDesk/runtime/..\\x','BondDesk/BBchannel/a',
                     '/absolute','BondDesk/runtime/extra:stream','BondDesk/runtime/web/INDEX.HTML',
                     'BondDesk/runtime/NUL.txt','BondDesk/runtime/x.','BondDesk/runtime//x',link):
            with self.subTest(path=path):
                self.assertRaises(install.InstallError,self.unpack,make_zip(self.new,[(path,b'other')]))
        self.assertFalse(self.incoming.exists())
        self.check_install(self.old)

    def test_preflight_rejects_missing_components_and_low_space(self):
        for key in (worker.EXE,'runtime/'+worker.HELPER,install.INDEX,'notices/readme.txt'):
            bad=dict(self.new)
            del bad[key]
            self.assertRaises(install.InstallError,self.unpack,make_zip(bad))
        with patch.object(install.shutil,'disk_usage',return_value=Mock(free=1)):
            self.assertRaises(install.InstallError,self.unpack,make_zip(self.new))
        self.assertFalse(self.incoming.exists())

    def test_restart_only_replaces_the_shipped_files(self):
        self.unpack(make_zip(self.new))
        self.assertTrue(install._stock(self.incoming))
        started=[]
        def launch(status):
            self.check_install(self.new)
            started.append(status)
            return True
        self.assertEqual(worker.switch_files(self.root,self.stage,launch),'updated')
        self.assertEqual(started,['updated'])
        self.assertTrue(install._stock(self.stage/'old'))
        install._discard(self.stage,self.root)
        self.assertTrue(self.stage.exists())
        (self.stage/'finished').touch()
        install._discard(self.stage,self.root)
        self.assertFalse(self.stage.exists())
        self.check_install(self.new)

    def test_old_modified_files_and_unknown_folders_are_never_deleted(self):
        self.unpack(make_zip(self.new))
        (self.root/'runtime/user.txt').write_bytes(b'mine')
        worker.switch_files(self.root,self.stage,lambda status:True)
        (self.stage/'finished').touch()
        install._discard(self.stage,self.root)
        self.assertEqual((self.stage/'old/runtime/user.txt').read_bytes(),b'mine')
        install._discard(self.root,self.base)
        self.check_install(self.new)

    def test_failed_new_boot_recovers_old_version_before_starting_it(self):
        self.unpack(make_zip(self.new))
        order=[]
        def start(status):
            order.append(status)
            self.check_install(self.new if status=='updated' else self.old)
            return status=='restored'
        self.assertEqual(worker.switch_files(self.root,self.stage,start),'restored')
        self.assertEqual(order,['updated','restored'])
        self.check_install(self.old)

    def test_interrupted_rename_restores_every_file(self):
        real=worker.move
        for key in (worker.EXE,'runtime','notices'):
            write_files(self.incoming,self.new)
            def fail(src,dst):
                if src==self.incoming/key:raise PermissionError('in use')
                return real(src,dst)
            start=Mock(return_value=True)
            with patch.object(worker,'move',side_effect=fail):
                self.assertEqual(worker.switch_files(self.root,self.stage,start),'restored')
            start.assert_called_once_with('restored')
            self.check_install(self.old)
            (self.stage/'old').rmdir()

    def test_restart_context_is_scoped_and_consumed_once(self):
        token='a'*32+':'+'e'*64+':updated'
        with patch.dict(os.environ,{worker.CONTEXT:token,worker.PARENT:'123','_PYI_SAMPLE':'x'}), \
             patch.object(install.sys,'executable',str(self.root/worker.EXE)), \
             patch.object(install.sys,'frozen',True,create=True):
            env=worker.child_env()
            self.assertFalse({worker.CONTEXT,worker.PARENT,'_PYI_SAMPLE'} & set(env))
            self.assertIsNone(install.take_restart())
            os.environ[worker.CONTEXT]=token
            (self.stage/'commit').touch()
            self.assertEqual(install.take_restart(),(self.stage,'a'*32,'e'*64,'updated'))
            self.assertIsNone(install.take_restart())


class HandoverGate(unittest.TestCase):
    def setUp(self):
        self.app=self.enterContext(desktop.App(0))
        self.prepare=self.enterContext(patch.object(install,'prepare'))
        self.handoff=Mock()
        self.prepare.return_value=self.handoff

    def test_never_interrupt_automation_or_another_window(self):
        for key in ('busy','picking','launching','pause_dialogs'):
            with patch.object(self.app.jobs,key,True):
                self.assertRaises(RuntimeError,self.app.prepare_update,'1.2.0')
        with patch.dict(desktop.cfg.installer.state,{'busy':True}):
            self.assertRaises(RuntimeError,self.app.prepare_update,'1.2.0')
        self.app.window_event('a'*32,True)
        self.app.window_event('b'*32,True)
        self.assertRaises(RuntimeError,self.app.prepare_update,'1.2.0')
        self.prepare.assert_not_called()
        self.app.window_event('b'*32,False)
        self.assertTrue(self.app.enter())
        self.assertRaises(RuntimeError,self.app.prepare_update,'1.2.0')
        self.app.leave()
        self.assertTrue(self.app.idle())
        self.assertTrue(self.app.alive())

    def test_only_one_update_can_be_prepared_and_committed(self):
        def prep(*_):
            self.assertFalse(self.app.enter())
            self.assertFalse(self.app.retire(desktop.cfg.VERSION))
            self.assertTrue(self.app.alive())
            self.assertRaises(RuntimeError,self.app.prepare_update,'1.2.0')
            return self.handoff
        self.prepare.side_effect=prep
        self.assertIs(self.app.prepare_update('1.2.0'),self.handoff)
        self.handoff.commit.assert_called_once()
        self.handoff.abort.assert_not_called()
        self.assertTrue(self.app.retiring)
        self.assertFalse(self.app.enter())
        self.assertTrue(self.app.alive())
        self.app.stopped.set()
        self.assertFalse(self.app.alive())

    def test_window_closed_while_checking_cancels_the_handoff(self):
        self.app.window_event('a'*32,True)
        def close(*_):
            self.app.window_event('a'*32,False)
            return self.handoff
        self.prepare.side_effect=close
        self.assertRaises(RuntimeError,self.app.prepare_update,'1.2.0')
        self.handoff.abort.assert_called_once()
        self.handoff.commit.assert_not_called()
        self.assertFalse(self.app.updating)

    def test_failed_staging_or_commit_reopens_request_gate(self):
        self.prepare.side_effect=install.InstallError('test')
        self.assertRaises(install.InstallError,self.app.prepare_update,'1.2.0')
        self.assertTrue(self.app.idle())
        self.prepare.side_effect=None
        self.handoff.commit.side_effect=OSError('test')
        self.assertRaises(OSError,self.app.prepare_update,'1.2.0')
        self.handoff.abort.assert_called_once()
        self.assertTrue(self.app.idle())
        self.assertTrue(self.app.enter())
        self.app.leave()


if __name__=='__main__':
    unittest.main()
