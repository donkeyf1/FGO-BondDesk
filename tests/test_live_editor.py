"""测试器专属草稿可中途保存。只有通过校验的完整队伍可供调试。"""
from copy import deepcopy
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import Mock, patch

import live_editor as ed


class Drafts(TestCase):
    def setUp(self):
        self.path=Path(self.enterContext(tempfile.TemporaryDirectory()))/'独立测试'/'team-draft.json'
        self.enterContext(patch.object(ed,'_path',return_value=self.path))
        self.doc=ed.teams.fresh(6)
        people,_,_=ed.live_plan._tables()
        for slot,sid in zip(self.doc['segments'][0]['slots'][:5],list(people.ids)[:5]):
            slot['servant']=sid
        self.doc['segments'][0]['slots'][0].update(ce=9401970,rewardCe=9408990)
        ed.teams.append_segment(self.doc,0)

    def test_empty_and_partial(self):
        self.assertIsNone(ed.read_draft())
        self.doc['segments'][1]['slots'][2]['servant']=None
        self.doc['segments'][1]['start']=0
        ed.save_draft(self.doc,1)
        self.assertEqual(ed.read_draft(),(self.doc,1))
        with self.assertRaises(ValueError):ed.teams.compile_team(self.doc)

    def test_tea_in_only_selected_segment_survives_draft(self):
        ui=Mock(doc=self.doc,idx=1,dirty=False)
        ui.tea.get.return_value=True
        ed.Editor.change_tea(ui)
        self.assertTrue(ui.dirty)
        ed.save_draft(self.doc,1)
        doc,index=ed.read_draft()
        steps=ed.teams.compile_team(doc)
        self.assertEqual([s['tea'] for s in steps],[False,True])
        self.assertEqual(index,1)
        ui.tea.get.return_value=False
        ed.Editor.change_tea(ui)
        self.assertNotIn('tea',self.doc['segments'][1])

    def test_corrupt_draft_preserved(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b'{oops')
        with self.assertRaises(ValueError):ed.read_draft()
        self.assertEqual(self.path.read_bytes(),b'{oops')

    def test_invalid_writes_dont_replace_draft(self):
        ed.save_draft(self.doc,0)
        invalid=deepcopy(self.doc)
        invalid['feeds']=[{}]
        for data,index in [(invalid,0),(self.doc,2),(self.doc,False)]:
            with self.assertRaises(ValueError):ed.save_draft(data,index)
        self.assertEqual(ed.read_draft(),(self.doc,0))

    def test_failed_atomic_replace_preserves_last(self):
        ed.save_draft(self.doc,0)
        with patch.object(Path,'replace',side_effect=OSError('locked')),self.assertRaises(OSError):
            ed.save_draft(self.doc,1)
        self.assertEqual(ed.read_draft(),(self.doc,0))
        self.assertEqual(list(self.path.parent.iterdir()),[self.path])

    def test_duplicate_gear_cannot_replace_valid_draft(self):
        ed.save_draft(self.doc,0)
        bad=deepcopy(self.doc)
        slots=bad['segments'][1]['slots']
        slots[4]['rewardCe']=slots[0]['ce']
        with self.assertRaisesRegex(ValueError,'第 2 段第 5 位报酬提升礼装.*第 1 位通常礼装'):
            ed.save_draft(bad,1)
        self.assertEqual(ed.read_draft(),(self.doc,0))

    def test_occupied_card_does_not_replace_previous_choice(self):
        previous=deepcopy(self.doc)
        ui=Mock(doc=self.doc,idx=0,owned=None,dirty=False)
        card=self.doc['segments'][0]['slots'][0]['rewardCe']
        with patch.object(ed.live_picker,'pick',return_value=(True,card)):
            ed.Editor.edit_slot(ui,0,'ce')
        self.assertIn('第 1 位冠位报酬提升礼装',ui.message.call_args.args[0])
        self.assertEqual(self.doc,previous)
        self.assertFalse(ui.dirty)
        ui.redraw.assert_not_called()

    def test_known_four_star_limit_applies_to_draft_and_compile(self):
        for part in self.doc['segments']:
            part['slots'][1]['ce']=part['slots'][2]['rewardCe']=9405720
        owned={'ce':{9405720:2}}
        ed.save_draft(self.doc,0,owned=owned)
        ed.teams.compile_team(self.doc,owned=owned)
        self.doc['segments'][0]['slots'][3]['ce']=9405720
        with self.assertRaisesRegex(ValueError,'满破可用 2 张'):
            ed.save_draft(self.doc,0,owned=owned)
        with self.assertRaisesRegex(ValueError,'满破可用 2 张'):
            ed.teams.compile_team(self.doc,owned=owned)
        ed.teams.compile_team(self.doc)

    def test_unmerged_five_only_cannot_replace_draft_or_apply(self):
        owned={'ce_unmerged':{9401970:5}}
        with self.assertRaisesRegex(ValueError,'没有可用满破库存'):
            ed.save_draft(self.doc,0,owned=owned)
        with self.assertRaisesRegex(ValueError,'没有可用满破库存'):
            ed.teams.compile_team(self.doc,owned=owned)
        ui=Mock(doc=self.doc,idx=0,owned=owned,dirty=False)
        with patch.object(ed.live_picker,'pick',return_value=(True,9401970)):
            ed.Editor.edit_slot(ui,3,'ce')
        self.assertFalse(ui.dirty)
        self.assertIn('未持有',ui.message.call_args.args[0])

    def test_shared_series_draft_only_reserved_within_same_team(self):
        self.doc['segments'][0]['slots'][1]['ce']=9308100
        self.doc['segments'][1]['slots'][2]['rewardCe']=9308110
        ed.save_draft(self.doc,0)
        bad=deepcopy(self.doc)
        bad['segments'][0]['slots'][3]['rewardCe']=9308120
        with self.assertRaisesRegex(ValueError,'同系列'):
            ed.save_draft(bad,1)
        self.assertEqual(ed.read_draft(),(self.doc,0))

    def test_compile_equal_to_import(self):
        path=self.path.with_name('正式版交换.json')
        ed._write(path,self.doc)
        loaded=ed.live_plan.load(path)
        self.assertEqual(loaded,ed.teams.compile_team(self.doc))
        reconstructed,index=ed.as_draft(loaded,[],1,self.doc['name'])
        self.assertEqual((self.doc,1),(reconstructed,index))
        reconstructed['segments'][1]['slots'][1]['servant']=None
        self.assertTrue(loaded[1]['slots'][1]['id'])
        self.assertFalse(self.path.exists())

    def test_inputs_with_goals_keep_original(self):
        loaded=ed.teams.compile_team(self.doc)
        before=deepcopy(loaded)
        with self.assertRaisesRegex(ValueError,'梦火'):ed.as_draft(loaded,[dict(afterRun=10)],0,'test')
        self.assertEqual(before,loaded)
