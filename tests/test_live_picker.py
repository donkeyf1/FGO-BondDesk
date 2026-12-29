"""离线核对自定义编队卡片筛选，测试不构造窗口。"""
from unittest import TestCase
import live_picker as picker


class TeamPicker(TestCase):

    def test_alias_book_number_and_handbook_id(self):
        self.assertIn(604200,picker._filtered(True,'杀狐'))
        self.assertEqual([4000100],picker._filtered(True,'所长'))
        self.assertEqual([800100],picker._filtered(True,'#１'))
        self.assertEqual([800100],picker._filtered(True,'800100'))
        self.assertEqual([1100100],picker._filtered(True,rank=0))
        self.assertIn(800100,picker._filtered(True,job=8,rank=4))

    def test_beast_category_unified(self):
        rows = picker._cards(True)
        self.assertEqual({33,38,40},{rows[n]['icon'] for n in picker._filtered(True,job=33)})
        self.assertEqual(picker._filtered(True,job=33),picker._filtered(True,job=40))

    def test_inventory_and_sort(self):
        own = {604200:90,800100:50,1100100:0}
        self.assertEqual([800100,604200,1100100],
                         picker._filtered(True,order=picker._LEVEL_SORT,owned=own,only=True))
        self.assertEqual([],picker._filtered(True,'所长',owned=own,only=True))
        self.assertIn(4000100,picker._filtered(True,'所长',owned=own,only=False))
        self.assertEqual([9400970],picker._filtered(False,owned={9400970:1},only=True))

    def test_ce_effect_and_cost(self):
        self.assertIn(9400970,picker._filtered(False,rank=3,effect='flat'))
        self.assertNotIn(9400970,picker._filtered(False,rank=5))
        self.assertIn(9401970,picker._filtered(False,query='午餐',effect='team'))
        self.assertNotIn(9401970,picker._filtered(False,query='午餐',effect='target'))
        cards = picker._cards(False)
        costs = [cards[n]['cost'] for n in picker._filtered(False,order=picker._CE_SORT[2])]
        self.assertEqual(sorted(costs),costs)
        self.assertEqual({'all','target','event'},picker._effects([dict(team=True,groups=[1],event=True)]))

    def test_other_people_and_ce_positions_reserved(self):
        a = dict(servant=800100,ce=9408990,rewardCe=9401970)
        b = dict(servant=604200,ce=None,rewardCe=9409490)
        slots = [a,b,'助战',{}, {}, {}]
        self.assertEqual({604200:2},picker._occupied(slots,0,'servant'))
        self.assertEqual({9408990:1,9401970:1,9409490:2},picker._occupied(slots,1,'ce'))
        self.assertEqual({9408990:1,9401970:1},picker._occupied(slots,1,'rewardCe'))
        self.assertEqual({9401970:1,9409490:2},picker._occupied(slots,0,'ce'))
        places=picker._occupied(slots,0,'rewardCe',details=True)
        self.assertEqual(places[9408990],'第 1 位通常礼装')
        self.assertEqual(places[9409490],'第 2 位冠位报酬提升礼装')
        self.assertNotIn(9401970,places)

    def test_only_known_exhausted_stacks_disabled(self):
        slots = [dict(ce=9405720), dict(rewardCe=9405720), '助战', dict(ce=9401970), {}, {}]
        owned = {'ce': {9405720:2, 9401970:3}}
        self.assertEqual({9401970:4}, picker._occupied(slots,4,'ce'))
        self.assertEqual({9401970:4}, picker._occupied(slots,1,'rewardCe',owned=owned))
        self.assertEqual({9405720:1,9401970:4}, picker._occupied(slots,4,'ce',owned=owned))
        self.assertEqual('第 1 位通常礼装、第 2 位冠位报酬提升礼装',
                         picker._occupied(slots,4,'ce',details=True,owned=owned)[9405720])

    def test_shared_identity_reserves_whole_family_except_slot_being_edited(self):
        for chosen,other in [(9400970,9400980),(9308160,9308100)]:
            slots=[dict(ce=chosen),{},'助战',{}, {}, {}]
            self.assertNotIn(other,picker._occupied(slots,0,'ce'))
            taken=picker._occupied(slots,1,'rewardCe',owned={'ce':{other:3}})
            self.assertEqual((1,1),(taken[chosen],taken[other]))
            self.assertNotIn(9311310,taken)
            self.assertIn('第 1 位通常礼装（同系列）',picker._occupied(slots,0,'rewardCe',details=True)[other])

    def test_assets_and_no_image(self):
        for field,n in [('svt',800100),('ce',9400970)]:
            data = picker._scaled(picker._WEB/f'portraits/{field}-{n}.png',42)
            self.assertTrue(data.startswith(b'\x89PNG'))
        self.assertIsNone(picker.portrait(None,'servant',None,64))
        self.assertIsNone(picker.portrait(None,'ce',-1,64))
        with self.assertRaises(ValueError):picker.pick(None,['助战'],0,'servant')

    def test_full_catalog_does_not_enable_unowned_five_star_mlb(self):
        slots=[{}, {}, '助战', {}, {}, {}]
        owned={'ce':{9401970:0,9408990:1},'ce_unmerged':{9401970:3,9408990:2}}
        self.assertEqual({9401970:0},picker._occupied(slots,0,'ce',owned=owned))
        self.assertEqual([9408990],picker._filtered(False,owned=owned['ce'],only=True))
