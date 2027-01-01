"""Draw the desktop status window from a read-only snapshot, without a browser."""
from functools import lru_cache
import os
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import widget_loot


WIDTH, PANEL_HEIGHT = 228, 70
_ART_HEIGHT = 108
HEIGHT = _ART_HEIGHT + PANEL_HEIGHT
_ART = Path(__file__).with_name('widget_art')
_FONTS = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
_S = 4  # The approved 228 x 108 character layout and SVG symbols are rendered at 4x.
_STATES = {
    'idle': ('待机', 'pause', 'idle'),
    'running': ('周回中', 'play', 'active'),
    'loading': ('关卡加载中', 'play', 'busy'),
    'slow_load': ('加载较慢', 'retry', 'retry'),
    'support': ('选择助战', 'swap', 'busy'),
    'team': ('换队中', 'swap', 'busy'),
    'ap': ('补充 AP', 'swap', 'busy'),
    'ember': ('处理种火', 'swap', 'busy'),
    'train': ('强化从者', 'swap', 'busy'),
    'store': ('存放种火', 'swap', 'busy'),
    'sell': ('变还种火', 'swap', 'busy'),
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


_FRUIT = {
    'gold': ('#ffcb24', '#ed8616'),
    'silver': ('#e0e8f0', '#8a9bae'),
    'blue': ('#45dbff', '#1476ce'),
    'copper': ('#ffb68d', '#c56233'),
    'stones': ('#ffe78a', '#ee78aa'),
}


def _supply_icon(kind):
    """以小窗的逻辑像素绘制图标。描边和实色阴影在高 DPI 下仍清晰。"""
    icon = Image.new('RGBA', _xy(24,24))
    pen = ImageDraw.Draw(icon)
    ink = '#40221e'
    def shape(points, fill, border=True):
        vertices = [_xy(x,y) for x,y in points]
        pen.polygon(vertices, fill)
        if border:
            pen.line(vertices + vertices[:1], ink, width=_S, joint='curve')
    if kind == 'lantern':
        # 梦火，彩色火焰、金色托盏和蓝色底座。
        fire = [(7,11),(5,8),(6,4),(8,6),(10,4),(11,1),(15,4),(16,7),(18,5),(19,8),(17,11)]
        shape(fire, '#ff837c')
        shape([(7,10),(10,6),(11,7),(13,4),(16,8),(17,10)], '#ffe458', False)
        shape([(10,11),(10,9),(13,6),(13,8),(15,9),(14,11)], '#26c5ee', False)
        shape([(10,15),(14,15),(13,19),(17,21),(17,22),(7,22),(7,21),(11,19)], '#ffca43')
        shape([(5,11),(19,11),(16,15),(12,17),(8,15)], '#f1952d')
        pen.rounded_rectangle(_xy(4,10,20,13),_S,'#ffe070',ink,width=_S)
        pen.ellipse(_xy(10,17,14,20),'#51caf4',ink,width=_S)
    elif kind == 'tea':
        # 和苹果共用轮廓色。透明把手、上翘壶嘴和金色壶盖在小尺寸下也能分辨。
        pen.ellipse(_xy(14,6.5,23.6,16.6),'#b397f1',ink,width=_S)
        pen.ellipse(_xy(16.5,9,21.3,14.2),(0,0,0,0),ink,width=_S)
        shape([(8,13),(5,11),(3.7,8.3),(0.6,8),(2,12),(3.7,15),(7,17)],'#c3abff')
        shape([(0.5,7.7),(4,7.7),(4.5,9.5),(1.2,9.5)],'#ffda6a')
        pen.rounded_rectangle(_xy(8,18,16,21),_S,'#ffda6a',ink,width=_S)
        pen.ellipse(_xy(4.1,6.3,20,20),'#9574d9',ink,width=_S)
        pen.ellipse(_xy(5.4,7.4,18.5,17.5),'#d1b0ff')
        pen.ellipse(_xy(7,12,17.2,18.8),'#ff9cce')
        pen.ellipse(_xy(7,10.5,10.5,13.5),'#fff8ff')
        pen.ellipse(_xy(10.1,2,14,6),'#ffce55',ink,width=_S)
        shape([(6.7,8),(8.5,5.6),(12,5),(15.5,5.6),(17.3,8)],'#f1e1ff')
        pen.rounded_rectangle(_xy(6,7.4,18,9.2),_S,'#ffe782',ink,width=_S)
    else:
        base, shade = _FRUIT[kind]
        pen.line([_xy(12,9),_xy(13,4),_xy(15,2)],ink,width=2*_S)
        shape([(12,7),(11,4),(9,3),(6,3),(7,5),(9,7)], '#9ccd51')
        # 两侧果肩和底部果窝共用轮廓，彩苹果以五色切面区别于金苹果。
        half = [(12,8),(9,6.7),(6.7,6.7),(4.5,7.8),(3.1,10),(2.8,13),
                (3.5,16.4),(5.2,19.6),(7,21.4),(9.5,21.8),(12,21)]
        outline = half + [(24-x,y) for x,y in half[-2:0:-1]]
        shape(outline,shade)
        if kind == 'stones':
            shape([(4,10),(7,7.4),(10,8),(12,14),(3.6,14)], '#f85869',False)
            shape([(10,8),(12,9),(16,7.3),(12,14)], '#ae70dc',False)
            shape([(16,7.3),(19,8.8),(20.3,12),(12,14)], '#68c8ff',False)
            shape([(12,14),(20.3,12),(20.2,15),(18,19),(15.5,21)], '#2cb68a',False)
            shape([(12,14),(15.5,21),(12,20),(9,21)], '#ffe23f',False)
            shape([(12,14),(9,21),(6.7,20),(4.3,16),(3.6,14)], '#ff9331',False)
        else:
            pen.ellipse(_xy(4,8,19,18),base)
        pen.ellipse(_xy(6,9,10,12),'#fffced')
    return icon


@lru_cache(maxsize=24)
def _asset(name):
    if name in ('train', 'store', 'sell'):
        return _asset('ember')
    if name in ('loading', 'slow_load'):
        return _asset('running')
    if name in ('item-lantern', 'item-tea') or name.removeprefix('item-') in _FRUIT:
        return _supply_icon(name[5:])
    path = _ART / (name + '.png')
    with Image.open(path) as image:
        asset = image.convert('RGBA')
    if name == 'running':
        widget_loot.empty_tray(asset)
    # 高分辨率原画按比例适配小窗上半部，避免超出边界挡住状态和计数。
    if name in _STATES and asset.size != _xy(WIDTH, _ART_HEIGHT):
        asset.thumbnail(_xy(WIDTH, _ART_HEIGHT), Image.Resampling.LANCZOS)
    elif name == 'item-quartz':
        asset.thumbnail(_xy(25, 25), Image.Resampling.LANCZOS)
    return asset


def _xy(*values):
    return tuple(round(n * _S) for n in values)


@lru_cache(maxsize=16)
def _art_position(phase):
    """按可见轮廓对齐面板。坐姿的鞋尖搭过上沿，跳起庆祝保留原图留白。"""
    art = _asset(phase)
    x = (_S * WIDTH - art.width) // 2
    edge = _ART_HEIGHT * _S
    if phase == 'done':
        return x, edge - art.height
    # 排除缩放产生的近透明像素，各张原画的底部留白不同。
    bounds = art.getchannel('A').point(lambda a: 255 if a >= 128 else 0).getbbox()
    bottom = bounds[3] if bounds else art.height
    overlap = {'paused': 5.5, 'ap': 3, 'team': 2.5, 'running': 2.5}.get(phase, 1.75)
    return x, edge + round(overlap * _S) - bottom


def _text(pen, x, y, text, font, ink):
    # Align the actual text body instead of font baselines across YaHei and Segoe.
    _, top, _, bottom = font.getbbox(text)
    pen.text((round(x * _S), round(y * _S - (top + bottom) / 2)), text,
             fill=ink, font=font)


def _label(pen, phase, reason, limit, ink, pausing):
    label = {'after': '本局后暂停', 'now': '正在暂停'}.get(pausing, _STATES[phase][0])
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


def elapsed_text(seconds):
    hours, rest = divmod(max(0, int(seconds or 0)), 3600)
    mins, secs = divmod(rest, 60)
    return f'{hours:02}:{mins:02}:{secs:02}'


def _tea_counts(state):
    target, used = state.get('teaTarget'), state.get('teaUsed')
    if type(target) is int and target > 0:
        return _count(used), _count(target)


@lru_cache(maxsize=2)
def _frame(phase, reason, completed, total, size, pausing, characters, loot):
    _, glyph, tone = _STATES['paused' if pausing else phase]
    accent, ink = _COLORS[tone]
    canvas = Image.new('RGBA', _xy(WIDTH, HEIGHT))
    pen = ImageDraw.Draw(canvas)
    pen.rounded_rectangle((0, _ART_HEIGHT * _S, canvas.width - 1, canvas.height - 1),
                          13 * _S, '#ffffff', '#c9d7da', _S)
    if characters:
        pose = {'idle': 'paused', 'loading': 'running', 'slow_load': 'running'}.get(phase, phase)
        art = _asset(pose)
        if pose == 'running':
            art = widget_loot.fill_tray(art, loot, _asset)
        canvas.alpha_composite(art, _art_position(pose))
    pen.ellipse(_xy(14, 121, 29, 136), fill=accent)
    canvas.alpha_composite(_asset(glyph), _xy(15, 122))
    x = _runs(pen, completed, total)
    _label(pen, phase, reason, x - 39, ink, pausing)
    pen.rounded_rectangle(_xy(14, 146, 214, 149), 1.5 * _S, fill='#e6edef')
    if completed and total:
        end = 14 + min(1, completed / total) * 200
        pen.rounded_rectangle(_xy(14, 146, end, 149), 1.5 * _S, fill=accent)
    pen.ellipse(_xy(15, 157, 26, 168), outline='#657887', width=5)
    pen.line(_xy(20.5, 159.5, 20.5, 162.5, 23, 164), fill='#657887', width=5)
    _text(pen, 32, 162.5, '本次运行', _font('plain', 12), '#57697a')
    if not characters:
        canvas = canvas.crop((0, _ART_HEIGHT * _S, canvas.width, canvas.height))
    return canvas.resize(size, Image.Resampling.LANCZOS)


def render(snapshot, scale=1.0, *, drop=None):
    """Return a fresh RGBA frame. A ticking clock only redraws its own text."""
    phase = snapshot.get('phase')
    if phase not in _STATES:
        phase = 'idle'
    reason = str(snapshot.get('reason') or '')[:40] if phase == 'error' else ''
    if snapshot.get('warning') and not snapshot.get('pausing') and phase not in ('error','paused','done','idle'):
        if phase == 'loading' and 'BBC 等待关卡加载' in snapshot['warning']:
            phase = 'slow_load'
        else:
            phase, reason = 'error', '等待进展'
    scale = min(4.0, max(0.5, float(scale)))
    characters = snapshot.get('characters') is not False
    height = HEIGHT if characters else PANEL_HEIGHT
    size = round(WIDTH * scale), round(height * scale)
    values = (snapshot.get('planned',snapshot.get('completed')), snapshot.get('total'))
    values = tuple(v if type(v) is int and 0 <= v <= 9999999 else None for v in values)
    mining = characters and phase in widget_loot.MINING
    loot = widget_loot.totals(snapshot) if mining else (0, 0)
    frame = _frame(phase, reason, *values, size, snapshot.get('pausing', ''), characters,
                   widget_loot.tray(loot)).copy()
    if mining and snapshot.get('lootDrops') is not False:
        widget_loot.ground(frame, loot, _asset, frame.width / 1822,
                           _art_position('running')[1] * scale / _S, round(_ART_HEIGHT*scale), drop)
    clock = Image.new('RGBA', _xy(119, 20), 'white')
    time = elapsed_text(snapshot.get('elapsed'))
    font = _font('medium', 14)
    _text(ImageDraw.Draw(clock), 117 - font.getlength(time) / _S, 10, time, font, '#203446')
    area = tuple(round(pos * scale) for pos in (97, height - 25.5, 216, height - 5.5))
    frame.paste(clock.resize((area[2] - area[0], area[3] - area[1]), Image.Resampling.LANCZOS),
                area[:2])
    return frame


def _fit(text, font, width):
    if font.getlength(text) <= width * _S:
        return text
    low, high = 0, len(text)
    while high - low > 1:
        mid = (low + high) // 2
        if font.getlength(text[:mid] + '…') <= width * _S:
            low = mid
        else:
            high = mid
    return text[:low] + '…'


def _lines(text, width, limit):
    remaining = ' '.join(str(text or '')[:600].split())
    lines = []
    font = _font('plain', 12)
    while remaining and len(lines) < limit:
        line = _fit(remaining, font, width)
        if line != remaining and len(lines) + 1 < limit:
            line = line[:-1]
        lines.append(line)
        remaining = remaining[len(line):].lstrip()
    return lines


def detail_text(state):
    return '\n'.join(str(s) for s in (state.get('warning'),state.get('actionNote'),
                                      state.get('detail') or state.get('reason')) if s)


def _monitor_rows(s):
    if 'sessionRuns' not in s:
        return []
    rows = [(f"实刷 {s['completed']} 局", f"含补刷 {s['extra']} 局 · 提前省 {s['skipped']} 局")]
    if s.get('running'):
        avg = elapsed_text(s['average']) if s.get('average') else '待结算'
        rows.extend([(s['module'],f"本局 {elapsed_text(s['roundSeconds'])}"),
                     (f"本次 {s['sessionRuns']} 局",f'平均 {avg}')])
        if s.get('eta'):
            now = time.time()
            end = time.localtime(now+s['eta'])
            fmt = '%H:%M' if end[:3] == time.localtime(now)[:3] else '%m/%d %H:%M'
            rows.append(('预计剩余 '+elapsed_text(s['eta']), time.strftime(fmt,end)+' 完成'))
        rows.append((f"中断恢复 {s['recovered']} 次",f"最近变化 {s['sinceMove']} 秒前"))
        if s.get('bbcStatus'):
            rows.append(('BBC · '+s['bbcStatus'],'模拟器 · '+s['deviceStatus']))
            rows.append((f"换队 {s['switches']} 次",f"AI 介入 {s['aiCalls']} 次 · 恢复 {s['aiResolved']} 次"))
    elif s.get('recovered'):
        rows.append((f"本次 {s['sessionRuns']} 局",f"中断恢复 {s['recovered']} 次"))
    return rows


def _supply_counts(state):
    used = state.get('apples')
    if not isinstance(used,dict):
        return ()
    return tuple((key,used[key]) for key in _FRUIT if type(used.get(key)) is int and used[key]>0)


_DETAIL_WIDTH, _DETAIL_MARGIN = 314, 16


class _TitleStrip:
    """仅移动标题带。按逻辑像素计速，首尾停留，末端的关卡难度多留一会儿。"""
    lead, tail, speed = 1.0, 1.7, 36.

    def __init__(self, title, font, pixels, width, scale):
        strip = Image.new('RGBA', (pixels, 24 * _S), 'white')
        _text(ImageDraw.Draw(strip), 0, 12, title, font, '#1c3044')
        self.position = (round(_DETAIL_MARGIN * scale), round(10 * scale))
        self.width = round(width * scale / _S)
        self.image = strip.resize((max(self.width+1,round(pixels * scale / _S)),
                                   round(24 * scale)), Image.Resampling.LANCZOS)
        self.distance = self.image.width - self.width
        self.travel = max(.5, self.distance / (self.speed * scale))
        self.period = self.lead + 2 * self.travel + self.tail
        # 边缘只淡出还没滚入或已经滚出的部分，完整的首字和末字不淡出。
        fade = max(2, min(round(8 * scale), self.width // 4))
        self.fade = Image.new('L', (fade, 1))
        self.fade.putdata([round(255 * i / (fade-1)) for i in range(fade)])
        self.fade = self.fade.resize((fade,self.image.height))
        self.reverse = self.fade.transpose(Image.Transpose.FLIP_LEFT_RIGHT)

    def offset(self, seconds):
        t = max(0., seconds) % self.period
        return round(self.distance * max(0., min(1., (t-self.lead)/self.travel,
                                                  (self.period-t)/self.travel)))

    def paint(self, panel, x):
        line = self.image.crop((x,0,x+self.width,self.image.height))
        if x:
            line.paste('white',(0,0,self.reverse.width,line.height),self.reverse)
        if x < self.distance:
            line.paste('white',(self.width-self.fade.width,0,self.width,line.height),self.fade)
        panel.paste(line, self.position)


@lru_cache(maxsize=3)
def _title_strip(title, clock_length, scale):
    font, clock = _font('label',15), _font('medium',14)
    # 固定给计时留位，秒数、进度和苹果数量更新时保持原有滚动位置。
    clock_width = clock.getlength('8' * (clock_length - 6) + ':88:88')
    width = int((_DETAIL_WIDTH - 2 * _DETAIL_MARGIN - 10) * _S - clock_width)
    pixels = max(round(font.getlength(title)), font.getbbox(title)[2])
    if pixels <= width:
        return None
    return _TitleStrip(title, font, pixels, width, scale)


def detail_title(state, scale):
    title = ' '.join(str(state.get('title') or '').split()) or '周回详情'
    # 对外部导入的异常长名称限制位图尺寸，保留首尾和难度。
    if len(title) > 512:
        title = title[:384] + '…' + title[-127:]
    return title, _title_strip(title, len(elapsed_text(state.get('elapsed'))), min(4., max(.5, float(scale))))


def render_details(state, scale=1.0, *, title_seconds=0.):
    """悬停时按同一份结算快照显示全方案收益和本次执行范围。"""
    width, margin = _DETAIL_WIDTH, _DETAIL_MARGIN
    edge = width - margin
    notes = _lines(detail_text(state), width - 2 * margin, 5)
    stats = _monitor_rows(state)
    supply = _supply_counts(state)
    unknown = state.get('applesUnknown')
    unknown = unknown if supply and type(unknown) is int and unknown>0 else 0
    tea = _tea_counts(state)
    tea_height = 32 if tea else 0
    supply_height = tea_height + (66 if supply else 0) + (20 if unknown else 0)
    offset = supply_height + 22*len(stats) + (10 if stats else 0)
    height = (216 + len(notes) * 18 if notes else 200) + offset
    canvas = Image.new('RGBA', _xy(width, height))
    pen = ImageDraw.Draw(canvas)
    ink, muted, light = '#1c3044', '#5b6e81', '#dde8eb'
    accent = '#0b7668'
    pen.rounded_rectangle((0, 0, canvas.width-1, canvas.height-1), _S * 13, '#ffffff', '#bdd2d6', _S)

    def right(x, y, value, font, color):
        _text(pen, x - font.getlength(value) / _S, y, value, font, color)

    title, strip = detail_title(state, scale)
    clock = elapsed_text(state.get('elapsed'))
    timefont = _font('medium', 14)
    font = _font('label', 15)
    if strip is None:
        _text(pen, margin, 22, title, font, ink)
    right(edge, 22, clock, timefont, muted)
    first, last = state.get('first'), state.get('last')
    span = f'本次第 {first}–{last} 局' if first and last else '尚未启动周回'
    done, total = state.get('planned',state.get('completed')), state.get('total')
    font = _font('plain', 12)
    runs = ('计划进度' if 'planned' in state else '已结算') + f' {_count(done)} / {_count(total)} 局'
    _text(pen, margin, 47, _fit(span, font, edge - margin - font.getlength(runs)/_S - 6), font, muted)
    right(edge, 47, runs, font, accent)
    pen.rounded_rectangle(_xy(margin, 61, edge, 65), 2*_S, '#e6edef')
    if done and total:
        pen.rounded_rectangle(_xy(margin, 61, margin + min(done/total,1)*(edge-margin), 65), 2*_S, accent)

    _text(pen, margin, 84, '本方案收益', _font('label', 13), ink)
    right(edge, 84, '当前 / 目标', font, muted)
    rows = (
        (111, '圣晶石', 'quartz', 'quartz', '个'),
        (143, '羁绊礼装', 'cards', 'cards', '张'),
        (175, '已用梦火', 'lantern', 'lanterns', '个'),
    )
    # 各行共用同一条分隔轴，单位和数值不因目标位数不同而错开。
    amounts = [(_count(state.get(key)), _count(state.get(key + 'Target'))) for _, _, _, key, _ in rows]
    if tea:
        rows += ((207, '已用茶壶', 'tea', 'teaUsed', '个'),)
        amounts.append(tea)
    for size in (17, 15, 13, 11, 10):
        number, goal = _font('number', size), _font('medium', min(size, 14))
        split = edge - 18 - max(goal.getlength(target) for _, target in amounts) / _S
        if split - 18 - max(number.getlength(value) for value, _ in amounts) / _S >= 113:
            break
    for (y, label, name, _, unit), (current, target) in zip(rows, amounts):
        icon = _asset('item-' + name).copy()
        icon.thumbnail(_xy(24, 24), Image.Resampling.LANCZOS)
        canvas.alpha_composite(icon, (_S * 28 - icon.width//2, _S * y - icon.height//2))
        _text(pen, 47, y, label, _font('plain', 13), ink)
        right(edge, y, unit, font, muted)
        right(edge-18, y, target, goal, muted)
        right(split-6, y, '/', _font('medium', 13), '#94a2ad')
        right(split-18, y, current, number, ink if name in ('lantern','tea') else accent)
    if supply:
        pen.line(_xy(margin,195+tea_height,edge,195+tea_height),fill=light,width=_S)
        _text(pen,margin,212+tea_height,'本次使用苹果',_font('label',13),ink)
        approximate = state.get('applesEstimated') and any(key!='stones' for key,_ in supply)
        total = _count(sum(n for _,n in supply))
        right(edge,212+tea_height,('约 ' if approximate else '共 ')+total+' 个',font,muted)
        step = min(72, (edge-margin+3)/len(supply))
        for i,(key,n) in enumerate(supply):
            x = margin + round(step*i)
            icon = _asset('item-'+key)
            label = '× '+_count(n)
            for size in (13,12,11,10):
                value_font = _font('medium',size)
                if value_font.getlength(label) <= (step-27)*_S:
                    break
            else:
                label = _count(n)
                if value_font.getlength(label) > (step-27)*_S:
                    label = _fit(label,value_font,step-27)
            canvas.alpha_composite(icon,_xy(x,226+tea_height))
            _text(pen,x+26,238+tea_height,label,value_font,ink)
    if unknown:
        _text(pen,margin,182+supply_height,f'另有 {unknown} 次补给未核实',font,muted)
    if stats:
        pen.line(_xy(margin, 195+supply_height, edge, 195+supply_height), fill=light, width=_S)
        for i, (left, value) in enumerate(stats):
            available = width-2*margin-font.getlength(value)/_S-8
            _text(pen, margin, 211+supply_height+22*i, _fit(left, font, available), font, muted)
            right(edge, 211+supply_height+22*i, value, font, ink)
    if notes:
        pen.line(_xy(margin, 195+offset, edge, 195+offset), fill=light, width=_S)
        note_color = '#ac4529' if state.get('phase') == 'error' or state.get('actionNote') or state.get('warning') else muted
        for i, line in enumerate(notes):
            _text(pen, margin, 214+offset+18*i, line, font, note_color)
    scale = min(4., max(.5, float(scale)))
    panel = canvas.resize((round(width * scale), round(height * scale)), Image.Resampling.LANCZOS)
    if strip is not None:
        strip.paint(panel, strip.offset(title_seconds))
    return panel
