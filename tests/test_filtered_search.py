from unittest import TestCase
from unittest.mock import Mock,patch
import device
import filters


class Search(TestCase):
    def setUp(self):
        self.d=device.Device(Mock(),lambda:False)
        self.d.act=Mock()
        self.hit=self.enterContext(patch.object(device,'locate',return_value=None))
        self.filter=self.enterContext(patch.object(filters,'servants',return_value=(None,1,'sv')))
        self.active=self.enterContext(patch.object(filters,'button',return_value=True))
        self.thumb=self.enterContext(patch.object(device,'scroll_thumb',return_value=(17,87)))

    def find(self):
        return self.d.find_servant((None,0,'sv'),'1100300')

    def test_visible_skips_filter(self):
        self.hit.return_value=(160,230)
        self.assertEqual(self.find()[1],(160,230))
        self.filter.assert_not_called()
        self.d.act.assert_not_called()

    def test_lost_filter_never_drags(self):
        self.active.return_value=False
        with self.assertRaisesRegex(RuntimeError,'失效'):self.find()
        self.d.act.assert_not_called()

    def test_wrong_direction_stops(self):
        self.thumb.side_effect=lambda a: (110,170) if a==1 else (180,240)
        self.d.act.return_value=(None,2,'sv')
        with self.assertRaisesRegex(RuntimeError,'方向'):self.find()
        self.d.act.assert_called_once()

    def test_no_movement_one_swipe_per_filter(self):
        self.d.act.return_value=(None,1,'sv')
        with self.assertRaisesRegex(RuntimeError,'未找到'):self.find()
        self.assertEqual(self.d.act.call_count,2)
        self.assertEqual([c.args[-1] for c in self.filter.call_args_list],[True,False])

    def test_class_only_not_duplicated(self):
        self.d.sv_group_only=True
        self.thumb.return_value=None
        with self.assertRaisesRegex(RuntimeError,'未找到'):self.find()
        self.filter.assert_called_once()
        self.d.act.assert_not_called()

    def test_turnaround_skips_identical_frame_but_checks_fresh_page(self):
        self.d.act.return_value=(None,2,'sv')
        self.thumb.side_effect=lambda a:(17,87) if a==1 else (119,189)
        self.hit.side_effect=lambda a,sid:(124,344) if a==2 else None
        self.assertEqual(self.find()[1],(124,344))
        self.assertEqual([c.args[0] for c in self.hit.call_args_list],[0,1,2])
        self.assertIn('累计扫描 3 帧',self.d.log.call_args.args[0])
