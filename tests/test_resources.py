import unittest
import local_data as pd

class Resources(unittest.TestCase):
    def test_recovery_time_whitelist(self):
        def read(v):
            return pd.resource_fields(dict(userGame=[dict(userId=1,actMax=150,actRecoverAt=v,other='omit')]),'1')['userGame'][0]
        for value in ('1800000900',1800000900):
            self.assertEqual(read(value),dict(actMax=150,actRecoverAt=1800000900))
        for value in (0,True,{},-1,1800000900.0,'1800000900 ','1900000000000','invalid'):
            self.assertEqual(read(value),dict(actMax=150))

    def test_script_hints_only_query_ready_bbc_and_never_forward_other_settings(self):
        import rotation_host as host
        from unittest.mock import patch
        jobs=host.Jobs()
        with patch.object(host.scriptbank,'catalog',return_value=[]),patch.object(host.dc,'bbc_open') as opened, \
                patch.object(host.bridge,'_request') as request:
            def read():return jobs.api(dict(op='script-catalog',key='a'*24))
            opened.return_value=False
            self.assertEqual(read(),{'scripts':[]})
            request.assert_not_called()
            opened.return_value=True
            for kind in ('gold','silver','blue','copper','stone',None):
                request.return_value=dict(ready=True,battle_settings=dict(apple_type=kind,private='omit'))
                self.assertEqual(read(),dict(scripts=[],apple=kind if kind!='stone' else None))
            request.side_effect=RuntimeError('BBC 未开启')
            self.assertEqual(read(),dict(scripts=[]))
            self.assertTrue(all(c.args==('get_status',) for c in request.call_args_list))

    def test_folder_source_returns_only_metadata(self):
        from unittest.mock import patch
        import rotation_host as host
        jobs=host.Jobs()
        meta=dict(latestStamp=200,latestName='toplogin-2.json',captureName='toplogin-1.txt')
        with patch.object(host.captures,'source',return_value=meta) as read:
            for profile,stamp in (('x',123),('a'*24,True),('a'*24,-1)):
                with self.assertRaises((ValueError,RuntimeError)):
                    jobs.api(dict(op='folder-source',profile=profile,stamp=stamp))
            read.assert_not_called()
            self.assertEqual(jobs.api(dict(op='folder-source',profile='a'*24,stamp=100)),meta)
            read.assert_called_once_with('a'*24,100)

    def test_restricted(self):
        data=pd.resource_fields(dict(userGame=[dict(lv="55",actMax="90",stone=0,userId=1,secret="omit")],
            userItem=[dict(userId=1,itemId="104",num="0",secret="omit"),dict(userId=1,itemId=103,num=48),
                      dict(userId=2,itemId=100,num=555)]),'1')
        self.assertEqual(data,dict(userGame=[dict(lv=55,actMax=90,stone=0)],userItem=[dict(itemId=104,num=0)]))

    def test_invalid_optional(self):
        self.assertEqual(pd.resource_fields(dict(userGame=[dict(userId=2)]),'1'),{})
        self.assertEqual(pd.resource_fields(dict(userGame=[dict(lv=True,actMax='xyz')],userItem=1),'1'),
            dict(userGame=[dict(lv=None,actMax=None)],userItem=[]))

    def test_lantern_count_is_scoped_to_current_account(self):
        rows=[dict(userId='1',itemId='1000',num='0',secret='omit'),
              dict(userId=2,itemId=1000,num=30),dict(userId=1,itemId=1001,num=999)]
        self.assertEqual(pd.resource_fields(dict(userGame=[dict(userId=1)],userItem=rows),'1')['userItem'],
                         [dict(itemId=1000,num=0)])
        rows[0]['num']='7'
        self.assertEqual(pd.resource_fields(dict(userGame=[dict(userId=1)],userItem=rows),'1')['userItem'],
                         [dict(itemId=1000,num=7)])


    def test_copied_older_file_does_not_replace_newer_login(self):
        from unittest.mock import patch
        import json, tempfile, os, time
        from pathlib import Path
        now=int(time.time())
        with tempfile.TemporaryDirectory() as tmp, patch.object(pd,'capture_roots',return_value=[Path(tmp).resolve()]):
            def write(name,stamp,mtime):
                file=Path(tmp)/('toplogin-'+name+'.json')
                payload={'userGame':[{'lasttime':stamp,'userId':'1'}],
                         'userSvtCollection':[{'friendship':'50'}], 'userSvt':[{'lv':1}]}
                file.write_text(json.dumps(payload),encoding='utf8')
                os.utime(file,(mtime,mtime))
            write('new',now-40,now-39)
            write('copy',now-400,now-4)
            reader=pd.Captures()
            self.assertEqual(reader.latest()['stamp'],now-40)
            with patch.object(pd,'clean_capture',side_effect=AssertionError('相同目录无需重新解析')):
                self.assertEqual(reader.latest()['stamp'],now-40)
            self.assertEqual(reader.latest(reader.index()[0]['key'])['stamp'],now-400)
            self.assertEqual(reader.latest()['stamp'],now-40)
            write('next',now-10,now-7)
            self.assertEqual(reader.latest()['stamp'],now-10)

    def test_capture_source_by_account_and_login_time(self):
        from unittest.mock import patch
        import json, tempfile, os, time
        from pathlib import Path
        now=int(time.time())
        with tempfile.TemporaryDirectory() as tmp, patch.object(pd,'capture_roots',return_value=[Path(tmp).resolve()]), \
                patch.object(pd,'confirmed',return_value=[]):
            def write(name,user,age,modified):
                path=Path(tmp)/('toplogin-'+name+'.json')
                payload={'userGame':[{'lasttime':now-age,'userId':user,'secret':'omit'}],
                         'userSvtCollection':[{'friendship':'50'}],'userSvt':[{'lv':1}]}
                path.write_text(json.dumps(payload),encoding='utf8')
                os.utime(path,(now-modified,now-modified))
                return path
            old=write('old','1',400,6)
            new=write('new','1',100,90)
            other=write('other','2',40,4)
            reader=pd.Captures()
            self.assertEqual(reader.latest()['captureName'],other.name)
            entry=next(k for _,k,p in reader.files() if p==old)
            snap=reader.summary(file=entry)
            self.assertEqual(snap['captureName'],old.name)
            self.assertNotIn('data',snap)
            self.assertNotIn(tmp,json.dumps(snap))
            profile=snap['profile']
            self.assertEqual(reader.source(profile,now-400),
                             dict(latestStamp=now-100,latestName=new.name,captureName=old.name))
            with patch.object(pd,'clean_capture',side_effect=AssertionError('无需重读')) as parse:
                self.assertEqual(reader.source(profile,now-40),
                                 dict(latestStamp=now-100,latestName=new.name,captureName=''))
                self.assertEqual(reader.source('f'*24,now-400),
                                 dict(latestStamp=0,latestName='',captureName=''))
                self.assertEqual(reader.source(profile)['captureName'],'')
                parse.assert_not_called()
            self.assertEqual(reader.summary(full=True,file=entry)['captureName'],old.name)
            newer=write('newer','1',20,10)
            with patch.object(pd,'clean_capture',wraps=pd.clean_capture) as parse:
                self.assertEqual(reader.source(profile,now-20),
                                 dict(latestStamp=now-20,latestName=newer.name,captureName=newer.name))
                parse.assert_called_once_with(newer)

    def test_capture_source_ignores_invalid_or_unfinished_files(self):
        from unittest.mock import patch
        import tempfile, os, time
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp, patch.object(pd,'capture_roots',return_value=[Path(tmp).resolve()]):
            old=time.time()-30
            path=Path(tmp)/'toplogin-broken.txt'
            path.write_text('bad data',encoding='utf8')
            os.utime(path,(old,old))
            (Path(tmp)/'toplogin-writing.json').write_text('{}',encoding='utf8')
            reader=pd.Captures()
            with patch.object(pd,'clean_capture',wraps=pd.clean_capture) as parse:
                self.assertEqual(reader.source('a'*24),dict(latestStamp=0,latestName='',captureName=''))
                parse.assert_called_once_with(path)
