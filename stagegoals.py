"""Per-stage bond caps. Planned run numbers and actual victories are distinct."""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import cv2
import frameio
import numpy as np
from device import require
import resultvision as rv


def validate(bundle, items):
    """Only the plan's own members can supply evidence. Never create a feed."""
    steps = {s['end']: s for s in bundle['steps']}
    require(type(items) is list and len(items) <= len(steps), '分段满绊目标无效。')
    due = {}
    for f in bundle['feeds']:
        due.setdefault(f['afterRun'], {})[f['id']] = (f.get('level') or 0) - 1
        if f.get('filledAfter'):
            due.setdefault(f['filledAfter'], {})[f['id']] = f.get('level')
    goals = {}
    for row in items:
        require(type(row) is dict and set(row) == {'end', 'targets'}, '分段目标格式无效。')
        end = row['end']
        require(type(end) is int and end in steps and end not in goals, '满绊目标的段末不匹配。')
        own = {s['id'] for s in steps[end]['slots'] if s['id']}
        entries = row['targets']
        require(type(entries) is list and 1 <= len(entries) <= 5, '目标数量异常。')
        target = {}
        for pair in entries:
            require(type(pair) is list and len(pair) == 2, '缺少满绊目标。')
            sid, level = pair
            require(type(sid) is int and str(sid) in own and sid not in target
                    and type(level) is int and 10 <= level <= 15, '满绊目标与本段自有编队不符。')
            target[sid] = level
        require(all(target.get(sid) == lv for sid, lv in due.get(end, {}).items()),
                '段末的梦火时点和满绊目标不一致。')
        goals[end] = target
    return goals


def columns(step, team):
    """Map result order back to planner order, including BBC locks and bench swaps."""
    planned = [s['id'] for s in step['slots'] if s['id']]
    actual = [str(sid) for i, sid in enumerate(team['target_ids'], 1) if i != team['support']]
    require(len(set(planned)) == len(actual) == 5 and set(planned) == set(actual),
            '无法对应实际编队与规划中的五个自有位置，未启动。')
    return [actual.index(sid) for sid in planned]


@lru_cache(maxsize=8)
def templates(root, name):
    # Match the two CN scales used by the existing battle-result detector.
    path = root / 'BBchannel/assets/battle/CH' / (name + '.png')
    im = frameio.template(path,'BBC 羁绊模板')
    require(im is not None, 'BBC 的羁绊结算模板无法读取。')
    return tuple(cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
                 for s in (2/3, .66, .72, 1.0))


def matches(area, refs, limit=.88):
    for ref in refs:
        h, w = ref.shape[:2]
        if area.shape[0] < h or area.shape[1] < w:
            continue
        _, value, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, ref, cv2.TM_CCOEFF_NORMED))
        if value >= limit and cv2.absdiff(area[y:y+h, x:x+w], ref).mean() < 35:
            return True
    return False


def bond_page(frame):
    # Used only after the blue battle-result heading has been verified.
    if frame.shape != (720, 1280, 3):return False
    area=frame[139:225, 52:225]
    refs=templates(rv.MAA, 'jbup')
    return matches(area, refs, .85) or any(rv._letter_score(area,t,'gold') for t in refs)


def _reward_owner(line,step):
    import lantern, re, unicodedata
    text,scores=line
    if len(text)!=len(scores):return None
    name=re.fullmatch(r'从者币\s*\((.+)\)\s*[×xX✕]\s*\d+\s*获得',unicodedata.normalize('NFKC',text).strip())
    if not name:return None
    key=lantern.normal_name(name[1])
    confidence=[v for c,v in zip(text,scores) if c.isalnum()]
    if not key or min(confidence or [0])<.85:return None
    owners={int(s['id']) for s in step['slots'] if s.get('id') and
            any(lantern.normal_name(n)==key for n in (s['name'],*lantern.stage_names(s)))}
    if len(owners)==1:return owners.pop()


def _reward_readings(frame,step,*,calibrate):
    """分别返回原满绊检查的证据和可用于校准的 (id, level)。"""
    import lantern
    try:
        if not rv.bond_reward(frame):return None,None
        boxes=[[905,386,981,441],[1063,378,1191,447],[700,497,1231,550]]
        if calibrate:
            # 从者币行透出底层的金色 NEXT，白字版放到空闲区域，与原图一次送入 OCR。
            frame=frame.copy()
            coins=frame[497:550,700:1248]
            frame[:53,:548]=np.where(coins.min(axis=2,keepdims=True)>=100,coins,0)
            # 长名会贴近右侧，收窄上下留白能保留罗马数字等细笔画。两框只用于校准。
            boxes.extend([[0,0,531,53],[0,7,548,46]])
        old,new,line,*clean=lantern.read(frame,boxes,details=True)
        if not all(txt.isdigit() and len(txt)==len(scores) and min(scores)>=.9 for txt,scores in (old,new)):return None,None
        level=int(new[0])
        if level not in range(11,16) or int(old[0])+1!=level:return None,None
        sid=_reward_owner(line,step)
        if sid:return (sid,level),(sid,level)
        # 白字版补读不能新增提前满绊、收段或梦火触发条件。
        matches={sid for row in clean if (sid:=_reward_owner(row,step))}
        if len(matches)==1:return None,(matches.pop(),level)
    except (RuntimeError,ValueError,TypeError,KeyError,IndexError,AttributeError,cv2.error):
        pass
    return None,None


def reward_level(frame,step):
    """从升绊奖励中读取本队唯一对应的自有从者和实际等级。"""
    return _reward_readings(frame,step,calibrate=True)[1]


def reward_target(frame,step,goals):
    """只有原有的满绊目标才可提供提前收段证据。"""
    reading=_reward_readings(frame,step,calibrate=False)[0] if goals else None
    if reading and goals.get(reading[0])==reading[1]:return reading[0]


class LevelRecorder:
    """单批、单线程的离线读图任务。记录校准点，不接触设备或修改结算计数。"""
    def __init__(self, step, start, extra, record, log):
        self.step, self.start, self.extra = step, start, extra
        self.record, self.log = record, log
        self.seen = set()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='bond-level')

    def capture(self, won, frame):
        # 战斗线程可能已经进入下一局。提交时固定局号和图像，补刷始终归前一局。
        number = self.start-1 if self.extra else self.start+won-1
        return self.pool.submit(self._read, number, frame.copy())

    def _read(self, number, frame):
        try:
            strict, reading = _reward_readings(frame, self.step, calibrate=True)
        except Exception:
            self.log('升绊奖励识别失败，保留原进度。')
            return None
        if reading and (number, reading) not in self.seen:
            sid, level = reading
            try:
                saved = self.record(number, sid, level)
            except Exception as exc:
                self.log(f'第 {number} 局升绊校准记录写入失败（{type(exc).__name__}），保留原进度。')
            else:
                self.seen.add((number, reading))
                if saved is not False:
                    self.log(f'第 {number} 局升绊校准 · 从者 {sid} 已达 Lv.{level}。')
        return strict

    def close(self):
        self.pool.shutdown(wait=True)


class CapDetector:
    """Each target needs two consecutive MAX readings in a single victory."""
    def __init__(self, step, order, goals):
        own = [s for s in step['slots'] if s['id']]
        self.by_column = {order[i]:int(s['id']) for i,s in enumerate(own) if int(s['id']) in goals}
        self.step,self.goals=step,goals
        self.indices = list(self.by_column)
        self.confirmed = set()
        self.streaks = {i:0 for i in self.indices}
        require(goals and len(self.indices) == len(goals), '本段满绊目标无法定位。')
        self.refs = templates(rv.MAA, 'jbMax')
        templates(rv.MAA, 'jbup')
        self.hits = 0

    def reward(self,frame,log,*,reading=None):
        if len(self.confirmed)<len(self.indices):
            if reading is None:
                sid=reward_target(frame,self.step,self.goals)
            else:
                # 旧流程此处会同步识别。与后台校准共享同一帧的读数，不重复调用 OCR。
                pair=reading.result()
                sid=pair[0] if pair and self.goals.get(pair[0])==pair[1] else None
            if sid and sid not in self.confirmed:
                self.confirmed.add(sid)
                member=next(s for s in self.step['slots'] if s.get('id') and int(s['id'])==sid)
                log(f"{member['name']} 升至 Lv.{self.goals[sid]}，升绊奖励已确认满绊。")
        return len(self.confirmed)==len(self.indices)

    def see(self, frame):
        if self.hits==0:
            for i in self.indices:self.streaks[i]=0
        if not bond_page(frame):
            self.hits = 0
            return False
        self.hits += 1
        for i in self.indices:
            x = 85 + int(222.6*i)
            hit=matches(frame[481:567, x+3:x+217], self.refs)
            self.streaks[i]=self.streaks[i]+1 if hit else 0
            if self.streaks[i]>=2:self.confirmed.add(self.by_column[i])
        return len(self.confirmed)==len(self.indices)

