"""周回小窗的盾牌收获。只读本方案收益，动效不参与结算或游戏控制。"""
from functools import lru_cache
from math import pi, sin
from typing import NamedTuple

from PIL import Image, ImageDraw


MINING = ('running', 'loading', 'slow_load')
# 坐标沿用周回人物稿（1822 × 863），从前排向上堆。礼装从中间向两边展开。
_STONES = (
    (1100, 554, 5), (1016, 558, -10), (1181, 548, 9),
    (1055, 485, -7), (1143, 477, 13), (974, 489, 5),
    (1101, 410, -5), (1015, 412, 13), (1181, 405, 18),
    (1056, 342, -7), (1142, 337, 14), (1097, 269, 8),
)
_CARDS = (
    (1261, 531, -4), (1314, 518, -18), (1205, 512, 15),
    (1285, 462, -8), (1362, 486, -31), (1224, 436, 17),
)


def _pyramid(start, bottom, pitch, rise, sides):
    """每次从一侧添一个底座，沿该斜面填到顶。上层的落点在下方两件的正中。"""
    cells = [(start, bottom)]
    left = right = start
    for height, side in enumerate(sides, 1):
        if side < 0:
            left -= pitch
        else:
            right += pitch
        edge = left if side < 0 else right
        for row in range(height + 1):
            x = edge - side * row * pitch // 2
            # 最底两排留出更多间距，少量收获时也能看出三角轮廓。
            y = bottom - row * rise - (16 if row else 0)
            cells.append((x, y))
    return tuple(cells)


def _stone_ridge():
    """盆底向两边铺开，整座石堆都由圣晶石填满，不为礼装预留空位。"""
    center, bottom = 1070, 799
    rows = (17, 14, 11, 8, 5, 3, 1)
    cells = [(center + (2*i+1-count)*36, bottom-row*41)
             for row, count in enumerate(rows) for i in range(count)]
    # 从中心交替向两侧、向上生长。先放好支撑，再填它上方的石头。
    return tuple(sorted(cells, key=lambda p: (abs(p[0]-center)+2*(bottom-p[1]), p[0])))


# 礼装溢出后单独堆在右坡的前方。
_SURFACE = (
    _stone_ridge(),
    _pyramid(1322, 789, 62, 28, (1, -1, 1, -1, 1, 1)),
)
_FIRST_TILTS = ((-14, 12, -3), (-46, 32, -6))
_MAX_TILT = (23, 40)
_DEPTHS = 6
_SIZES = (98, 86)
_STONE_IMPACT = .68
_STONE_REBOUND = .73
_STONE_BEND = .16
_STONE_REACH = 1.40
_RELEASE_CLEARANCE = 72
_RELEASE_SLOPE = .82
_RELEASE_BIAS = .16
_SWAY_HEIGHT = 185
_SWAY_BIAS = .65


@lru_cache(maxsize=2 * _DEPTHS)
def _tier(kind, depth):
    """按山顶中线向两侧等量展开，底部贴地，深层叠放在同一轮廓内。"""
    cells = _SURFACE[kind]
    center, floor = min(cells, key=lambda p: p[1])[0], cells[0][1]
    spread, lift = (85, 51) if kind else (86, 51)
    return tuple((x + round((x-center)*depth/spread),
                  y - round((floor-y)*depth/lift)) for x,y in cells)


_CAP = (len(_STONES), len(_CARDS))
_SOLO_SHIFT = 97
_CARD_SHIFT = -62
# 石头从盆里落地，礼装较轻，慢一点飘落。每种收获单独计时。
_FALL = (.74, 1.04)
_STAGGER = (.12, .19)
_TICK = .032
_BURST = 1.12


def totals(state):
    return tuple(n if type(n) is int and n >= 0 else 0
                 for n in (state.get('quartz'), state.get('cards')))


def tray(amounts):
    """只有盆内的格子固定。完整数值传给地面堆叠和悬停详情。"""
    return tuple(min(n, cap) for n, cap in zip(amounts, _CAP))


def empty_tray(art):
    """将原稿中的固定收获区作为独立图层绘制，保留原有角色、盾面和手部。"""
    if art.size != (1822, 863):
        return
    pen = ImageDraw.Draw(art)
    clear = (0, 0, 0, 0)
    ink = '#260e13'
    # 空盘时去掉原本的两道提示光和内嵌的物品，盘沿与人物的外轮廓相接。
    pen.polygon([(928,350),(1070,350),(1070,429),(1119,429),(1152,497),
                 (1164,542),(1030,562),(1000,603),(930,602)], clear)
    pen.polygon([(1135,447),(1159,458),(1191,470),(1277,472),(1346,483),
                 (1345,556),(1150,555)], '#ffe7d7')
    pen.polygon([(1118,425),(1130,432),(1149,427),(1165,439),(1196,466),
                 (1184,492),(1164,511),(1146,481)], '#ad6688')
    pen.line([(1118,425),(1139,467),(1161,503),(1194,465)],ink,10,'curve')
    pen.line([(1154,422),(1175,452),(1193,466)],ink,9,'curve')
    pen.polygon([(1155,490),(1180,505),(1265,522),(1347,523),(1350,559),
                 (1162,551)], '#62354c')
    pen.polygon([(1102,458),(1134,467),(1157,492),(1161,538),(1090,542)], clear)
    pen.line([(1136,464),(1157,493),(1162,542)], ink,10,'curve')
    pen.line([(1156,491),(1218,514),(1297,525),(1346,526)], ink,10,'curve')
    pen.chord((999,531,1390,635), 168, 372, '#a5738d')
    pen.arc((999,531,1390,635), 168, 372, ink, 10)
    pen.polygon([(1009,584),(1379,584),(1347,601),(1280,608),(1202,614),
                 (1040,617),(1010,617)], '#a5738d')
    pen.ellipse((1023,546,1365,613), '#725168', ink, 9)
    pen.line([(1004,583),(1004,615),(1006,626)],ink,11)


@lru_cache(maxsize=768)
def _piece(asset, kind, width, angle):
    # 图标与悬停详情共用，连同旋转缓存。每次只为可见的物品绘制小图。
    image = asset('item-cards' if kind else 'item-quartz')
    icon = image.resize((width, round(image.height * width / image.width)), Image.Resampling.LANCZOS)
    return icon.rotate(angle, Image.Resampling.BICUBIC, expand=True)


def _place(canvas, asset, kind, center, width, scale, dy):
    x, y, angle = center
    icon = _piece(asset, kind, max(2, round(width*scale)), round(angle))
    canvas.alpha_composite(icon, (round(x*scale - icon.width/2), round(y*scale+dy - icon.height/2)))


def _show_sweat(quartz, cards):
    """一张礼装占两颗石头的空间。合计装满一份时显示原画的汗珠。"""
    return quartz*_CAP[1] + cards*_CAP[0] >= _CAP[0]*_CAP[1]


def fill_tray(art, amounts, asset):
    """按统计值排布两种收获，单一品种居中，混合时石头在前、礼装在后。"""
    quartz, cards = amounts
    canvas = art.copy()
    s = canvas.width / 1822
    pen = ImageDraw.Draw(canvas)
    if not _show_sweat(quartz, cards):
        # 轻载表情只在周回图层覆盖汗珠，原画及其他状态始终不变。
        pen.rounded_rectangle(tuple(round(v*s) for v in (1467,423,1516,478)),
                              radius=round(12*s), fill='#fce4da')
    if not (quartz or cards):
        return canvas
    shift = min(86, max(0, quartz-4)*28)
    for path in (((943,427),(970,400),(1011,446),(986,469)),
                 ((1009,368),(1047,362),(1053,429),(1027,435))):
        points = [(round((x-shift)*s), round((y-shift)*s)) for x,y in path]
        pen.polygon(points, '#ffe891')
        pen.line(points+points[:1], '#341611', round(11*s),'curve')
    for x, y, tilt in reversed(_CARDS[:cards]):
        _place(canvas, asset, 1, (x+(0 if quartz else _CARD_SHIFT), y, tilt), 112, s, 0)
    stones = _STONES[:quartz]
    if quartz == 2:
        stones = ((1058,551,-11),(1147,554,9))
    for x, y, tilt in reversed(stones):
        _place(canvas, asset, 0, (x+(0 if cards else _SOLO_SHIFT), y, tilt), 133 if quartz == 1 else 115, s, 0)
    return canvas


class Launch(NamedTuple):
    start: float
    paired: bool
    index: int


class Drop(NamedTuple):
    resting: tuple
    launches: tuple
    elapsed: float
    order: tuple = ()

    @property
    def falling(self):
        return tuple(map(len, self.launches))


def _landing(kind, index):
    """给定序号的落点固定。少量错位和倾角保留自然堆叠感。"""
    layer, cell = divmod(index, len(_SURFACE[kind]))
    x, y = _tier(kind, min(_DEPTHS-1, layer))[cell]
    seed = (index+1)*0x9e3779b1 & 0xffffffff
    if not kind:
        # 错开相邻石头的朝向，最底行贴地，避免形成规则斜纹。
        seed ^= seed >> 13
        if index:
            base = _SURFACE[kind][cell][1] == _SURFACE[kind][0][1]
            x += (seed >> 10) % (13 if base else 25) - (6 if base else 12)
            y += (seed >> 20) % (7 if base else 17) - (3 if base else 8)
    elif index:
        x += (seed >> 12) % 17 - 8
        y += (seed >> 5) % 13 - 6
    limit = _MAX_TILT[kind]
    a = (seed >> 18 if kind else seed) % (2*limit + 1) - limit
    if index < len(_FIRST_TILTS[kind]):
        a = _FIRST_TILTS[kind][index]
    return x, y, a, _SIZES[kind] - min(4, layer)*(3 if kind else 4)


def _origin(kind, index, paired):
    """优先取盆内靠近落点的物品，落点较远时改从较高处出发。"""
    x, y, _, _ = _landing(kind, index)
    shift = 0 if paired else (_CARD_SHIFT if kind else _SOLO_SHIFT)

    def cost(slot):
        distance = abs(x - slot[0] - shift)
        height = y - slot[1]
        # 优先保证有足够的下落距离，再挑最靠近落点的盆沿位置。
        shortfall = max(0, _RELEASE_CLEARANCE - height, distance - _RELEASE_SLOPE * height)
        return shortfall, distance + _RELEASE_BIAS * height

    sx, sy, tilt = min(_CARDS if kind else _STONES, key=cost)
    return sx + shift, sy, tilt, 112 if kind else 115


def _smooth(t):
    t = min(1., max(0., t))
    return t*t*(3-2*t)


def _profile(kind, t):
    """按下落进度决定横移，返回水平、竖直、倾角、横摆、转动和缩放。"""
    shrink = _smooth(t*2)
    if kind:
        # 纸片有空气阻力。轻摆跟随下降距离，起止处横摆速度归零。
        down = t*t*(2-t)
        swing = 28 * sin(pi*down) * sin(2*pi*down)
        turn = min(1., t/.94)
        roll = 14 * sin(pi*turn) * sin(2*pi*turn + pi/3)
        return down, down, _smooth(turn), swing, roll, shrink

    # 石头加速下落，触地时已经到达最终横坐标，随后只在原地轻弹。
    fall = min(1., t/_STONE_IMPACT)
    down = fall*fall
    # 触地与回弹相隔约一帧，低帧率下也能看见石头已在原地停稳。
    bounce = max(0., (t-_STONE_REBOUND)/(1-_STONE_REBOUND))
    return down, down - .12*bounce*(1-bounce), _smooth(fall), 0., 0., shrink


def _pose(kind, launch, floor, t):
    x, _, angle, width = _landing(kind, launch.index)
    sx, sy, tilt, size = _origin(kind, launch.index, launch.paired)
    across, down, turn, swing, roll, shrink = _profile(kind, t)
    dx, dy = x-sx, floor-sy
    if not kind:
        # 远处的落点需要更多下坠空间，缩小横向弧度。轻弹时横坐标不动。
        bend = min(_STONE_BEND, max(0., _STONE_REACH-abs(dx)/max(1.,dy)))
        across += bend*across*(1-across)
    direction = 1 if launch.index%2 == 0 else -1
    # 落差小、路程偏斜时减小礼装横摆，仍保留轻微的摇晃。
    sway = min(1., max(0., (dy - _SWAY_BIAS*abs(dx))/_SWAY_HEIGHT))
    return (sx + dx*across + direction*swing*sway,
            sy + dy*down,
            tilt + (angle-tilt)*turn + direction*roll,
            size + (width-size)*shrink)


def _paint_item(frame, asset, kind, index, scale, dy, panel_y, launch=None, t=1.):
    x,y,angle,width = _landing(kind,index)
    icon = _piece(asset, kind, max(2,round(width*scale)), angle)
    if launch:
        floor = min(y, (panel_y - dy - icon.getbbox()[3] + icon.height/2) / scale)
        x,y,angle,width = _pose(kind, launch, floor, t)
        icon = _piece(asset, kind, max(2,round(width*scale)), round(angle))
    frame.alpha_composite(icon, (round(x*scale-icon.width/2),
                          min(panel_y-icon.getbbox()[3], round(y*scale+dy-icon.height/2))))


def _strata(kind, count):
    """近处逐件绘制，深埋的整层按倍数合并。任何数量都保留最新一件。"""
    span = len(_SURFACE[kind])
    layers = count//span
    # 初始向外扩展的各层构成永久的堆底，后续交错遮盖，保留表面和深度轮廓。
    if layers <= _DEPTHS+2:
        return (),0
    buried = layers-2
    levels = list(range(_DEPTHS))
    i = _DEPTHS
    while i < buried:
        levels.append(i)
        i *= 2
    return tuple(levels), buried*span


def _overflow(amounts):
    return tuple(max(0,n-cap) for n,cap in zip(amounts,_CAP))


def _arrival(kind, launch):
    # 以落稳时间排序。若同时落稳，先飞出的在下，避免两种物品交换前后。
    return round(launch.start+_FALL[kind], 6), launch.start, kind


def _stack(order, resting, launches=()):
    """记录各批落稳时的累计数。连着的同类只记一次，回退只撤走对应的末几件。"""
    result = []
    ends = [0,0]

    def append(k, end):
        if end <= ends[k]:
            return
        if result and result[-1][0] == k:
            result.pop()
        result.append((k,end))
        ends[k] = end

    for k,end in order:
        append(k,min(end,resting[k]))
    # 首次同步只有累计数，没有历史顺序。仅补齐未知部分。
    for k,end in enumerate(resting):
        append(k,end)
    pending = [(_arrival(k,item),k,item.index+1)
               for k,queue in enumerate(launches) for item in queue]
    for _,k,end in sorted(pending):
        append(k,end)
    return tuple(result)


def _visible_indices(kind, count):
    levels,start = _strata(kind,count)
    span = len(_SURFACE[kind])
    for level in levels:
        yield from range(level*span,(level+1)*span)
    yield from range(start,count)


def _visible_items(order, counts):
    """在各自可见的层中，按两种收获共同的先后顺序取物品。"""
    indices = [_visible_indices(k,n) for k,n in enumerate(counts)]
    current = [next(it,n) for it,n in zip(indices,counts)]
    for k,end in order:
        while current[k] < end:
            yield k,current[k]
            current[k] = next(indices[k],counts[k])


@lru_cache(maxsize=4)
def _bed(asset, items, scale, dy, panel_y):
    layer = Image.new('RGBA',(round(1822*scale),panel_y))
    for kind,index in items:
        _paint_item(layer,asset,kind,index,scale,dy,panel_y)
    return layer


@lru_cache(maxsize=6)
def _settled(asset, order, counts, scale, dy, panel_y):
    # 两种物品共用一张地面缓存。按整批复用堆底，重画时保持交错顺序。
    items = tuple(_visible_items(_stack(order,counts),counts))
    cut = len(items)//96*96
    layer = _bed(asset,items[:cut],scale,dy,panel_y).copy()
    for kind,index in items[cut:]:
        _paint_item(layer,asset,kind,index,scale,dy,panel_y)
    return layer


def ground(frame, amounts, asset, scale, dy, panel_y, drop=None):
    """已落地的堆叠复用缓存，运动中的物品始终从实际盆内位置出发。"""
    active = []
    counts = []
    for kind,n in enumerate(_overflow(amounts)):
        landed = drop.resting[kind] if drop else n
        if drop:
            for launch in drop.launches[kind]:
                if launch.index >= n:
                    continue
                t = (drop.elapsed-launch.start)/_FALL[kind]
                if t >= 1.:
                    landed = launch.index+1
                elif t > 0.:
                    active.append((kind,launch,t))
        counts.append(min(landed,n))
    if any(counts):
        order = drop.order if drop else ()
        frame.alpha_composite(_settled(asset,order,tuple(counts),scale,dy,panel_y),(0,0))
    for kind,launch,t in sorted(active,key=lambda item:_arrival(item[0],item[1])):
        _paint_item(frame,asset,kind,launch.index,scale,dy,panel_y,launch,t)


def _schedule(kind, before, after, paired, prior):
    """把同帧的大额结算分批画完，每一批落地都推进到真实累计数。"""
    cap = _CAP[kind]
    old, new = max(0,before-cap), max(0,after-cap)
    landed = min(old,new)
    queue = []
    if prior and after >= before:
        landed = prior.resting[kind]
        for item in prior.launches[kind]:
            start = item.start-prior.elapsed
            if start <= -_FALL[kind]:
                landed = item.index+1
            else:
                queue.append(Launch(start,item.paired,item.index))
    if new > old:
        # 一次更新的排期不超过一秒多，避免上千件排队和大量循环。
        first = max(0., queue[-1].start+_STAGGER[kind]) if queue else 0.
        if first > _BURST:
            queue[-1] = queue[-1]._replace(index=new-1)
        else:
            steps = min(new-old, 1+int((_BURST-first)/_TICK))
            gap = min(_STAGGER[kind], (_BURST-first)/max(1,steps-1))
            for j in range(steps):
                target = old+(new-old)*(j+1)//steps
                queue.append(Launch(first+j*gap,paired,target-1))
    return landed,tuple(queue)


class Spill:
    """按小窗实例记录上一次显示的数值。重开、换方案和首次同步不补播。"""
    def __init__(self):
        self.reset()

    def reset(self):
        self.job = None
        self.order = ()
        self.suspend()

    def suspend(self):
        """临时隐藏、暂停时不补播，当前方案已观察到的落地顺序仍保留。"""
        self.previous = self.active = None

    def observe(self, state, now):
        job = (state.get('job'), state.get('key'))
        current = totals(state)
        if (state.get('characters') is False or state.get('running') is False
                or state.get('quartz') is None or state.get('cards') is None
                or state.get('phase') in ('idle','paused','done','error')):
            self.suspend()
            return
        if state.get('lootDrops') is False:
            # 关掉后立即停表。只记下收获顺序，再打开时静态恢复，不补播旧收获。
            self.order = _stack(self.order if self.job == job else (),_overflow(current))
            self.job = job
            self.suspend()
            return
        if self.job != job or self.previous is None:
            self.order = _stack(self.order if self.job == job else (),_overflow(current))
            self.job, self.previous, self.active = job, current, None
        if state.get('phase') not in MINING or state.get('warning'):
            # 结算可先展示「获得礼装/圣晶石」，切回周回画面后再播放一次。
            self.active = None
            return
        if current == self.previous:
            return
        old, self.previous = self.previous, current
        prior = self.frame(now)
        layers = [_schedule(k,old[k],current[k],bool(current[1-k]),prior) for k in range(2)]
        resting, launches = zip(*layers)
        self.order = _stack(self.order,resting,launches)
        duration = max((q[-1].start+_FALL[k] for k,q in enumerate(launches) if q),default=0.)
        self.active = (resting,launches,now,duration) if duration else None

    def frame(self, now):
        if self.active:
            resting, launches, at, duration = self.active
            if now-at < duration:
                return Drop(resting, launches, now-at, self.order)
            self.active = None

    def scene(self, now):
        """计时器结束后仍把同一份落地顺序交给静态小窗。"""
        moving = self.frame(now)
        if moving or not self.order or self.previous is None:
            return moving
        return Drop(_overflow(self.previous), ((),()), 0., self.order)
