"""本局先结算，沿用现有监控画面的迟到羁绊读数只能补本局。"""
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np
import local_data
import rotation_host as host
import widget_events
from settlement import Evidence, Settlement, confirms_gap
from widget_status import RunDisplay

if __package__:
    from .test_bondscore_widths import render
else:
    from test_bondscore_widths import render


def photo(index, need=4561):
    frame = np.zeros((720,1280,3),np.uint8)
    x = 85 + int(222.6*index)
    frame[484:524,x:x+220] = render('+715(+614)',wide=True,connect=True)
    frame[523:563,x:x+220] = render(f'NEXT{need:,}',wide=True)
    return frame


class LateReading(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(local_data,'DATA',self.root))
        self.key = '9'*24
        self.tracker = Evidence(3)
        self.log = Mock()
        self.dev = Mock()
        self.commit = Mock(side_effect=lambda n,reason,rows: host.save_run(self.key,n,n,rows))
        self.update = Mock(side_effect=lambda n,rows: host.update_rows(self.key,n,rows))
        self.batch = Settlement(self.tracker,self.commit,score_base=715,order=[2,0,4,1,3],update_scores=self.update)
        self.no = np.zeros((720,1280,3),np.uint8)

    def sample(self,kind,at,image=None):
        frame = dict(kind=kind,proof=kind in ('victory','loot','repeat'),evidence=kind)
        return self.batch.sample(self.dev,image if image is not None else self.no,frame,at,
                                 armed=True,active=True,cancelled=lambda:False,log=self.log)

    def win(self):
        self.assertFalse(self.sample('battle',0))
        self.assertFalse(self.sample('victory',1))
        self.assertTrue(self.sample('victory',2))
        self.assertEqual(host.history(self.key)['intervals'],[[1,1]])

    def test_first_frames_are_read_only_after_credit(self):
        seen = []
        def check(im,base):
            seen.append((self.commit.call_count,host.history(self.key)['intervals']))
            return [None,[900,123],None,None,None]
        with patch('bondscore.scan',side_effect=check):
            self.win()
        self.assertEqual(seen,[(1,[[1,1]]),(1,[[1,1]])])
        self.assertEqual(host.history(self.key)['scores']['1'][3],[900,123])
        self.assertEqual(self.dev.mock_calls,[])

    def test_late_independent_columns_conflict_and_boundary(self):
        self.win()
        h0=host.history(self.key)
        self.assertFalse(self.sample('unknown',6,photo(2)))
        self.assertFalse(self.sample('victory',9,photo(0)))
        self.assertFalse(self.sample('victory',10,photo(0)))
        h=host.history(self.key)
        self.assertEqual(h['scoreRevision'],2)
        self.assertEqual(h['scores']['1'],[[1329,4561],[1329,4561],None,None,None])
        self.sample('victory',11,photo(2,4999))
        self.sample('bond',12,photo(2))
        self.sample('loot',13)
        self.sample('victory',14,photo(1))
        self.assertEqual(host.history(self.key)['scores']['1'],[None,[1329,4561],None,None,None])
        self.assertEqual(self.commit.call_count,1)
        for k in ('modified','settledAt','intervals'):
            self.assertEqual(h0[k],host.history(self.key)[k])
        self.sample('battle',17)
        self.sample('victory',19,photo(3))
        self.sample('victory',20)
        self.assertEqual(self.commit.call_count,2)
        self.assertEqual(host.history(self.key)['scores']['2'],[None,None,None,None,[1329,4561]])
        self.assertFalse(host.update_rows(self.key,1,None))
        self.assertEqual(self.dev.mock_calls,[])

    def test_no_score_evidence_for_extra_credit(self):
        rows=[[10,50],None,None,None,None]
        self.assertFalse(confirms_gap({1:[[10,70],None,None,None,None]},2,rows))
        self.win()
        self.sample('victory',3,photo(0))
        self.sample('victory',4,photo(0,2000))
        self.assertNotIn('1',host.history(self.key)['scores'])
        self.assertEqual(self.tracker.won,1)

    def test_summary_beyond_first_delay_and_unknown_expiry(self):
        self.win()
        self.sample('victory',58,photo(1))
        self.assertEqual(host.history(self.key)['scores']['1'][3],[1329,4561])
        self.sample('unknown',61,photo(2))
        self.assertFalse(self.batch.reading)
        self.assertIsNone(host.history(self.key)['scores']['1'][0])

    def test_failures_do_not_replay_commit_or_abort(self):
        with patch('bondscore.scan',side_effect=ValueError('no frame')):
            self.win()
        self.update.side_effect=OSError('disk')
        self.sample('victory',7,photo(4))
        self.assertNotIn('scores',host.history(self.key))
        self.update.side_effect=lambda n,rows:host.update_rows(self.key,n,rows)
        self.sample('victory',8)
        self.assertEqual(host.history(self.key)['scores']['1'][2],[1329,4561])
        self.assertEqual(self.commit.call_count,1)

    def test_extra_order_and_data_ownership(self):
        self.win()
        k=self.key
        rows=[[10,70],None,None,None,None]
        host.save_level(k,1,2,11)
        host.save_extra(k,1,1,None,2)
        h=host.history(k)
        for ordinal,sid in ((0,None),(1,4),(2,2)):
            self.assertFalse(host.update_rows(k,1,rows,ordinal,sid))
        self.assertTrue(host.update_rows(k,1,rows,1,2))
        self.assertFalse(host.update_rows(k,1,rows,1,2))
        newer=host.history(k)
        h['extras']['1'][0]['rows']=rows
        self.assertEqual(newer.pop('scoreRevision'),1)
        self.assertEqual(h,newer)
        host.save_extra(k,1,2,None,2)
        self.assertFalse(host.update_rows(k,1,None,1,2))
        self.assertFalse(host.update_rows(k,1,[[0,0]]*5,2,2))

    def test_widget_wake_and_health_are_observation_only(self):
        t=[0]
        d=RunDisplay(self.root,clock=lambda:t[0])
        seed=dict(completed=0,cards=0,quartz=0,lanterns=0)
        d.begin('job',self.key,3,{},1,3,seed)
        before=d.state()['dataRevision']
        self.assertFalse(d.wait('job',0,0,data_revision=before))
        with widget_events.bind(d):
            local_data.record('8'*24,5,11,'done',self.key,0)
            self.assertTrue(d.wait('job',0,0,data_revision=before))
            self.assertFalse(d.update_rewards(dict(job='job',key=self.key,**seed,dataRevision=before)))
            widget_events.observe(team=(1,2,3))
            widget_events.observe(team=(1,2,3))
            widget_events.observe(team=(1,4,3))
            widget_events.observe(bbc='已连接',device='已连接',event='ai')
            self.assertEqual(d.state()['deviceStatus'],'已连接')
            t[0]+=50
            self.assertEqual(d.state()['deviceStatus'],'待更新')
            widget_events.observe(event='resolved')
            d.advance(number=1)
            d.finish(False,False,'完成')
        report=d.state()['report']
        self.assertEqual([report[k] for k in ('runs','switches','aiCalls','aiResolved')],[1,1,1,1])
        self.assertEqual(report['elapsedMs'],50000)
        self.assertEqual(d.state()['completed'],1)

    def test_corrected_estimate_drops_unearned_badge(self):
        d=RunDisplay(self.root)
        seed=dict(completed=0,cards=0,quartz=0,lanterns=0)
        d.begin('job',self.key,3,{},1,3,seed)
        d.advance(number=1)
        values=dict(job='job',key=self.key,completed=1,cards=1,quartz=0)
        self.assertTrue(d.update_rewards(values))
        self.assertEqual(d.snapshot()['phase'],'cards')
        d.touch()
        self.assertTrue(d.update_rewards(dict(values,cards=0)))
        self.assertEqual(d.snapshot()['phase'],'running')
