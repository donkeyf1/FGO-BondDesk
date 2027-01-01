from unittest import TestCase
from unittest.mock import patch

from PIL import ImageChops

import widget_render as widget


class WidgetRender(TestCase):
    sample = dict(phase='running', completed=36, total=100, quartz=90, cards=3, elapsed=5481)

    def test_short_title_never_scrolls(self):
        for title in ('剑·骑 极级', '  ', None):
            state = dict(self.sample, title=title)
            self.assertIsNone(widget.detail_title(state, 1.25)[1])
            self.assertEqual(widget.render_details(state).tobytes(),
                             widget.render_details(state,title_seconds=7).tobytes())

    def test_long_title_rest_and_reverse_do_not_move_any_other_content(self):
        title = '【2027年新年】每日替换 搜集种火<剑·骑篇> 极级'
        for scale in (.5,1,1.25,1.5,2,4):
            with self.subTest(scale=scale):
                state = dict(self.sample,title=title,elapsed=360001)
                label, strip = widget.detail_title(state,scale)
                self.assertEqual(label,title)
                self.assertIs(strip,widget.detail_title(dict(state,elapsed=360003,completed=38),scale)[1])
                end = strip.lead+strip.travel
                self.assertEqual([strip.offset(t) for t in (0,strip.lead,end,end+strip.tail,strip.period)],
                                 [0,0,strip.distance,strip.distance,0])
                self.assertAlmostEqual(strip.offset(strip.lead+strip.travel/2),
                                       strip.offset(strip.period-strip.travel/2),delta=1)
                self.assertGreater(strip.offset(strip.period-strip.travel/2),0)
                first = widget.render_details(state,scale)
                last = widget.render_details(state,scale,title_seconds=end+.1)
                bounds = ImageChops.difference(first.convert('RGB'),last.convert('RGB')).getbbox()
                x,y = strip.position
                self.assertIsNotNone(bounds)
                self.assertTrue(x<=bounds[0]<bounds[2]<=x+strip.width)
                self.assertTrue(y<=bounds[1]<bounds[3]<=y+strip.image.height)
                self.assertLessEqual(x+strip.width, first.width - round(26*scale)
                                     - int(widget._font('medium',14).getlength('100:00:01')*scale/widget._S) + 1)
                strip.paint(first,strip.distance)
                self.assertEqual(first.tobytes(),last.tobytes())

    def test_title_normalizes_whitespace_and_retains_quest_difficulty(self):
        title, strip = widget.detail_title(dict(self.sample,title='甲\n乙' * 800+' 极级'),1)
        self.assertNotIn('\n',title)
        self.assertTrue(title.endswith(' 极级'))
        self.assertLessEqual(len(title),512)
        self.assertGreater(strip.distance,0)

    def test_hover_detail_totals_and_unknown_goals(self):
        snapshot = dict(self.sample, title='方案甲', first=31, last=74, quartzTarget=210, cardsTarget=8,
                        lanterns=0, lanternsTarget=2)
        before = widget.render(snapshot)
        with patch.object(widget, '_text', wraps=widget._text) as draws:
            detail = widget.render_details(snapshot, 2)
        values = [args[3] for args, _ in draws.call_args_list]
        for text in ['方案甲', '本次第 31–74 局', '已结算 36 / 100 局', '90', '210', '3', '8', '0', '2']:
            self.assertIn(text, values)
        self.assertNotIn('圣晶石和羁绊礼装按结算估算', values)
        self.assertNotIn('右键操作', values)
        self.assertEqual(detail.size, (628, 400))
        snapshot.update(quartzTarget=None, cardsTarget=None)
        with patch.object(widget, '_text', wraps=widget._text) as draws:
            widget.render_details(snapshot)
        self.assertEqual([args[3] for args, _ in draws.call_args_list].count('—'), 2)
        self.assertEqual(before.tobytes(), widget.render(snapshot).tobytes())
        self.assertNotEqual(before.tobytes(), widget.render(dict(snapshot, pausing='after')).tobytes())

    def test_warning_text_is_bounded_and_pausing_states_differ(self):
        snapshot = dict(self.sample, actionNote='请核对任务', phase='error', detail='长内容'*200)
        self.assertIn('请核对任务', widget.detail_text(snapshot))
        self.assertEqual(widget.render_details(snapshot).size, (314, 306))
        self.assertNotEqual(widget.render(dict(self.sample, pausing='after')).tobytes(),
                            widget.render(dict(self.sample, pausing='now')).tobytes())

    def test_all_phase_art_and_transparency(self):
        characters = set()
        for phase in ('running', 'support', 'team', 'ap', 'ember', 'lantern', 'cards',
                      'quartz', 'recover', 'paused', 'error', 'done'):
            with self.subTest(phase=phase):
                frame = widget.render(dict(self.sample, phase=phase))
                self.assertEqual((frame.mode, frame.size), ('RGBA', (228, 178)))
                self.assertEqual(frame.getpixel((0, 0))[3], 0)
                self.assertEqual(frame.getpixel((100, 163))[3], 255)
                image = frame.crop((0, 0, 228, 108))
                self.assertIsNotNone(image.getbbox())
                characters.add(image.tobytes())
        self.assertEqual(len(characters), 12)

    def test_seated_and_standing_art_touches_panel_but_jump_stays_clear(self):
        for phase in widget._STATES:
            with self.subTest(phase=phase):
                frame = widget.render(dict(self.sample, phase=phase), 2)
                edge = (widget.HEIGHT - widget.PANEL_HEIGHT) * 2
                above = frame.getchannel('A').crop((0,edge-1,frame.width,edge))
                if phase == 'done':
                    self.assertLess(above.getextrema()[1], 60)
                else:
                    self.assertGreater(above.getextrema()[1], 200)
                if phase in ('idle', 'paused', 'support', 'running', 'ap', 'ember', 'recover'):
                    for start in (0, frame.width // 2):
                        self.assertGreater(above.crop((start, 0, start+frame.width//2, 1)).getextrema()[1], 200)

    def test_compact_widget_has_no_empty_space_and_retains_clock_and_hover(self):
        for scale in (1,1.25,1.5,2):
            with self.subTest(scale=scale):
                state = dict(self.sample, phase='paused')
                plain = dict(state, characters=False)
                full, small = widget.render(state,scale), widget.render(plain,scale)
                self.assertEqual(small.size,(round(228*scale),round(70*scale)))
                self.assertEqual(small.getpixel((small.width//2,2))[3],255)
                self.assertEqual(small.getpixel((0,0))[3],0)
                self.assertNotEqual(small.tobytes(),widget.render(dict(plain,elapsed=201),scale).tobytes())
                self.assertEqual(widget.render_details(state,scale).tobytes(),
                                 widget.render_details(plain,scale).tobytes())
                if scale==1:
                    self.assertEqual(full.crop((0,118,228,178)).tobytes(),small.crop((0,10,228,70)).tobytes())
        with patch.object(widget,'_art_position',side_effect=AssertionError('hidden art')):
            for phase in widget._STATES:
                widget.render(dict(self.sample,phase=phase,characters=False))

    def test_clock_no_wrap_and_no_other_pixels_changed(self):
        self.assertEqual(widget.elapsed_text(0), '00:00:00')
        self.assertEqual(widget.elapsed_text(100 * 3600 + 65), '100:01:05')
        before = widget.render(self.sample)
        after = widget.render(dict(self.sample, elapsed=self.sample['elapsed'] + 1))
        diff = ImageChops.difference(before, after).convert('RGB').getbbox()
        self.assertIsNotNone(diff)
        self.assertGreaterEqual(diff[0], 97)
        self.assertGreaterEqual(diff[1], 152)

    def test_targets_and_supply_are_hover_only(self):
        summary = dict(self.sample, apples=dict(gold=1,silver=0,blue=3,copper=14,stones=2),
                       applesEstimated=True,applesUnknown=2,quartz=115,cards=9,quartzTarget=210,cardsTarget=12)
        same_loot = dict(self.sample,quartz=115,cards=9)
        self.assertEqual(widget.render(same_loot).tobytes(),widget.render(summary).tobytes())
        self.assertNotEqual(widget.render(self.sample).tobytes(),widget.render(summary).tobytes())
        with patch.object(widget,'_text', wraps=widget._text) as draws:
            tip = widget.render_details(summary)
        texts = [args[3] for args,_ in draws.call_args_list]
        for value in ('115','9','本次使用苹果','约 20 个','另有 2 次补给未核实',
                      '× 1','× 3','× 14','× 2'):
            self.assertIn(value,texts)
        self.assertNotIn('× 0',texts)
        self.assertNotIn('已用 / 本次预计',texts)
        self.assertEqual(tip.size,(314,286))
        self.assertEqual(widget.render_details(self.sample).size,(314,200))
        empty = dict(self.sample,apples=dict.fromkeys(widget._FRUIT,0))
        self.assertEqual(widget.render_details(empty).tobytes(),widget.render_details(self.sample).tobytes())
        self.assertEqual(widget._supply_counts(summary),(('gold',1),('blue',3),('copper',14),('stones',2)))
        self.assertEqual(widget._asset('item-lantern').size,(96,96))
        self.assertEqual(len({widget._asset('item-'+k).tobytes() for k in widget._FRUIT}),5)

    def test_only_consumed_fruit_in_fixed_order(self):
        for n in range(32):
            keys = [key for i,key in enumerate(widget._FRUIT) if n & (1<<i)]
            snapshot = dict(self.sample,apples={key:int(key in keys) for key in reversed(widget._FRUIT)})
            self.assertEqual(widget._supply_counts(snapshot),tuple((key,1) for key in keys))
        only_quartz = dict(self.sample,apples={'gold':0,'silver':None,'blue':False,'copper':-1,'stones':2},
                           applesEstimated=True)
        with patch.object(widget,'_text',wraps=widget._text) as draws:
            self.assertEqual(widget.render_details(only_quartz).size,(314,266))
        values=[args[3] for args,_ in draws.call_args_list]
        self.assertIn('共 2 个',values)
        self.assertEqual([s for s in values if s.startswith('×')],['× 2'])

    def test_warning_art_fits_above_status_text(self):
        art = widget._asset('error')
        self.assertLessEqual(art.width, widget.WIDTH * widget._S)
        self.assertLessEqual(art.height, 108 * widget._S)
        self.assertGreaterEqual(art.height, 105 * widget._S)
        self.assertEqual(art.getpixel((0,0))[3], 0)

    def test_full_size_assets_cannot_cover_counts(self):
        for phase in widget._STATES:
            if phase=='idle':continue
            with self.subTest(phase=phase):
                img=widget._asset(phase)
                self.assertLessEqual(img.width,widget.WIDTH * widget._S)
                self.assertLessEqual(img.height,108 * widget._S)
                self.assertGreaterEqual(img.height,96 * widget._S)
                self.assertEqual(img.getpixel((0,0))[3],0)
        self.assertEqual(widget._asset('item-quartz').size, (100,100))

    def test_progress_and_scaled_error(self):
        expected = widget.render(self.sample, 2)
        self.assertEqual(expected.size, (456, 356))
        self.assertEqual(expected.getpixel((70, 295))[:3], (10, 121, 105))
        self.assertGreater(expected.getpixel((290, 295))[0], 220)
        long = widget.render(dict(self.sample, phase='error', reason='长提示\n' * 60,
                                  total=2306, completed=1099, quartz=12345), 1.25)
        self.assertEqual(long.size, (285, 222))
        self.assertEqual(widget.render({}).size, (228, 178))
