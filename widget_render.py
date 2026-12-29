"""Draw the desktop status window from a read-only snapshot, without a browser."""
from functools import lru_cache
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


WIDTH, HEIGHT = 228, 214
_ART = Path(__file__).with_name('widget_art')
_FONTS = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
_S = 4  # The approved 228 x 108 character layout and SVG symbols are rendered at 4x.
_STATES = {
    'idle': ('待机', 'pause', 'idle'),
    'running': ('周回中', 'play', 'active'),
    'support': ('选择助战', 'swap', 'busy'),
    'team': ('换队中', 'swap', 'busy'),
    'ap': ('补充 AP', 'swap', 'busy'),
    'ember': ('处理种火', 'swap', 'busy'),
    'lantern': ('使用梦火', 'swap', 'busy'),
    'cards': ('获得羁绊礼装', 'gain', 'success'),
    'quartz': ('获得圣晶石', 'gain', 'success'),
    'recover': ('AI 恢复中', 'retry', 'retry'),
    'paused': ('已暂停', 'pause', 'paused'),
    'error': ('需处理', 'alert', 'error'),
    'done': ('已完成', 'check', 'success'),
}
_COLORS = {
    'idle': ('#718194', '#465872'), 'active': ('#0a7969', '#0e6054'),
    'busy': ('#416eb4', '#305a9d'), 'success': ('#25814f', '#176342'),
    'paused': ('#bc8e16', '#886307'), 'retry': ('#cf730c', '#ac5702'),
    'error': ('#cd4039', '#b82d28'),
}
_FONT_NAMES = {
    'label': ('msyhbd.ttc', 'msyh.ttc', 'simhei.ttf', 'simsun.ttc'),
    'plain': ('msyh.ttc', 'simhei.ttf', 'simsun.ttc'),
    'number': ('segoeuib.ttf', 'arialbd.ttf'),
    'medium': ('seguisb.ttf', 'segoeui.ttf', 'arial.ttf'),
}


@lru_cache(maxsize=24)
def _font(kind, size):
    for name in _FONT_NAMES[kind]:
        try:
            return ImageFont.truetype(str(_FONTS / name), size * _S)
        except OSError:
            continue
    return ImageFont.load_default(size * _S)


@lru_cache(maxsize=12)
def _asset(name):
    with Image.open(_ART / (name + '.png')) as image:
        asset = image.convert('RGBA')
    # 高分辨率原画按比例适配小窗上半部，避免超出边界挡住状态和计数。
    if name in _STATES and asset.size != _xy(WIDTH, 108):
        asset.thumbnail(_xy(WIDTH, 108), Image.Resampling.LANCZOS)
    elif name == 'item-quartz':
        asset.thumbnail(_xy(25, 25), Image.Resampling.LANCZOS)
    return asset


def _xy(*values):
    return tuple(round(n * _S) for n in values)


def _text(pen, x, y, text, font, ink):
    # Align the actual text body instead of font baselines across YaHei and Segoe.
    _, top, _, bottom = font.getbbox(text)
    pen.text((round(x * _S), round(y * _S - (top + bottom) / 2)), text,
             fill=ink, font=font)


def _label(pen, phase, reason, limit, ink):
    label = _STATES[phase][0]
    if phase == 'error' and reason:
        label = ' '.join(reason.split()) or label
    for size in (14, 13, 12):
        font = _font('label', size)
        if font.getlength(label) <= limit * _S:
            break
    else:
        while label and font.getlength(label + '…') > limit * _S:
            label = label[:-1]
        label += '…'
    _text(pen, 35, 128.5, label, font, ink)


def _count(n):
    return str(n) if type(n) is int and n >= 0 else '—'


def _runs(pen, completed, total):
    first, last = _count(completed), _count(total)
    gap = 4 if len(first) + len(last) <= 7 else 2
    x = 214
    for text, kind, size, color in (
        ('局', 'plain', 12, '#57697a'), (last, 'medium', 13, '#57697a'),
        ('/', 'medium', 12, '#93a1ac'), (first, 'number', 15, '#203446'),
    ):
        font = _font(kind, size if gap == 4 else min(12, size))
        x -= font.getlength(text) / _S
        _text(pen, x, 129, text, font, color)
        x -= gap
    return x


def _reward(canvas, pen, center, name, amount):
    icon = _asset('item-' + name)
    text = _count(amount)
    cross = _font('medium', 14)
    for size in (19, 16, 14, 12, 10):
        number = _font('number', size)
        width = (icon.width + cross.getlength('×') + number.getlength(text)) / _S + 10
        if width <= 98:
            break
    x = center - width / 2
    canvas.alpha_composite(icon, _xy(x, 157))
    x += icon.width / _S + 7
    _text(pen, x, 170.5, '×', cross, '#85909d')
    _text(pen, x + cross.getlength('×') / _S + 3, 170, text, number, '#1c2c3a')


def elapsed_text(seconds):
    hours, rest = divmod(max(0, int(seconds or 0)), 3600)
    mins, secs = divmod(rest, 60)
    return f'{hours:02}:{mins:02}:{secs:02}'


@lru_cache(maxsize=2)
def _frame(phase, reason, completed, total, quartz, cards, size):
    _, glyph, tone = _STATES[phase]
    accent, ink = _COLORS[tone]
    canvas = Image.new('RGBA', _xy(WIDTH, HEIGHT))
    pen = ImageDraw.Draw(canvas)
    pen.rounded_rectangle((0, 108 * _S, canvas.width - 1, canvas.height - 1),
                          13 * _S, '#ffffff', '#c9d7da', _S)
    art = _asset('paused' if phase == 'idle' else phase)
    canvas.alpha_composite(art, ((canvas.width - art.width) // 2, 108 * _S - art.height))
    pen.ellipse(_xy(14, 121, 29, 136), fill=accent)
    canvas.alpha_composite(_asset(glyph), _xy(15, 122))
    x = _runs(pen, completed, total)
    _label(pen, phase, reason, x - 39, ink)
    pen.rounded_rectangle(_xy(14, 146, 214, 149), 1.5 * _S, fill='#e6edef')
    if completed and total:
        end = 14 + min(1, completed / total) * 200
        pen.rounded_rectangle(_xy(14, 146, end, 149), 1.5 * _S, fill=accent)
    _reward(canvas, pen, 64, 'quartz', quartz)
    pen.line(_xy(114, 161, 114, 178), fill='#dae3e8', width=_S)
    _reward(canvas, pen, 164, 'cards', cards)
    pen.line(_xy(14, 187, 214, 187), fill='#e6edef', width=_S)
    pen.ellipse(_xy(15, 194, 26, 205), outline='#657887', width=5)
    pen.line(_xy(20.5, 196.5, 20.5, 199.5, 23, 201), fill='#657887', width=5)
    _text(pen, 32, 199.5, '本次运行', _font('plain', 12), '#57697a')
    return canvas.resize(size, Image.Resampling.LANCZOS)


def render(snapshot, scale=1.0):
    """Return a fresh RGBA frame. A ticking clock only redraws its own text."""
    phase = snapshot.get('phase')
    if phase not in _STATES:
        phase = 'idle'
    reason = str(snapshot.get('reason') or '')[:40] if phase == 'error' else ''
    scale = min(4.0, max(0.5, float(scale)))
    size = round(WIDTH * scale), round(HEIGHT * scale)
    values = (snapshot.get(k) for k in ('completed', 'total', 'quartz', 'cards'))
    values = tuple(v if type(v) is int and 0 <= v <= 9999999 else None for v in values)
    frame = _frame(phase, reason, *values, size).copy()
    clock = Image.new('RGBA', _xy(119, 20), 'white')
    time = elapsed_text(snapshot.get('elapsed'))
    font = _font('medium', 14)
    _text(ImageDraw.Draw(clock), 117 - font.getlength(time) / _S, 10, time, font, '#203446')
    area = tuple(round(pos * scale) for pos in (97, 189.5, 216, 209.5))
    frame.paste(clock.resize((area[2] - area[0], area[3] - area[1]), Image.Resampling.LANCZOS),
                area[:2])
    return frame
