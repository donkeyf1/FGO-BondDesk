from unittest import TestCase

from PIL import ImageChops

import widget_render as widget


class WidgetRender(TestCase):
    sample = dict(phase='running', completed=36, total=100, quartz=90, cards=3, elapsed=5481)

    def test_all_phase_art_and_transparency(self):
        characters = set()
        for phase in ('running', 'support', 'team', 'ap', 'ember', 'lantern', 'cards',
                      'quartz', 'recover', 'paused', 'error', 'done'):
            with self.subTest(phase=phase):
                frame = widget.render(dict(self.sample, phase=phase))
                self.assertEqual((frame.mode, frame.size), ('RGBA', (228, 214)))
                self.assertEqual(frame.getpixel((0, 0))[3], 0)
                self.assertEqual(frame.getpixel((100, 200))[3], 255)
                image = frame.crop((0, 0, 228, 108))
                self.assertIsNotNone(image.getbbox())
                characters.add(image.tobytes())
        self.assertEqual(len(characters), 12)

    def test_clock_no_wrap_and_no_other_pixels_changed(self):
        self.assertEqual(widget.elapsed_text(0), '00:00:00')
        self.assertEqual(widget.elapsed_text(100 * 3600 + 65), '100:01:05')
        before = widget.render(self.sample)
        after = widget.render(dict(self.sample, elapsed=self.sample['elapsed'] + 1))
        diff = ImageChops.difference(before, after).convert('RGB').getbbox()
        self.assertIsNotNone(diff)
        self.assertGreaterEqual(diff[0], 97)
        self.assertGreaterEqual(diff[1], 189)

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
        self.assertEqual(expected.size, (456, 428))
        self.assertEqual(expected.getpixel((70, 295))[:3], (10, 121, 105))
        self.assertGreater(expected.getpixel((290, 295))[0], 220)
        long = widget.render(dict(self.sample, phase='error', reason='长提示\n' * 60,
                                  total=2306, completed=1099, quartz=12345), 1.25)
        self.assertEqual(long.size, (285, 268))
        self.assertEqual(widget.render({}).size, (228, 214))
