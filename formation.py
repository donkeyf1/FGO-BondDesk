"""单段编队任务。由 runner 绑定识别和点击接口，独立执行调位、换人、配装、保存。"""
from collections.abc import Callable
from dataclasses import dataclass
from time import perf_counter
import diagnostics

from device import Device, UnclearPortrait, require
from formation_cards import Conflict, REMOVE, desired_cards, label, require_clear


def resolve(slots, locked, support, ids, *,switch=False):
    """保持规划及脚本的站位，不在后台重排前后排或礼装。"""
    for i,sid in locked.items():
        require((switch and i!=support-1) or ids[i]==sid,
                f'游戏内第 {i+1} 位与 BBC 当前固定角色不符，已停止。')
    planned=[s['id'] for s in slots]
    planned[support-1]=ids[support-1]
    return planned


def position_plan(ids,target,mutable,support):
    """先把队内已有从者归位（含循环交换），再从列表换入缺少的从者。站位从 1 开始。"""
    free=sorted(set(mutable))
    require(len(ids)==len(target)==6 and support in range(1,7) and support not in free
            and all(n in range(1,7) for n in free)
            and all(ids[i]==target[i] for i in range(6) if i+1 not in free),
            '调位会改变助战或受保护的站位，未操作。')
    for row in (ids,target):
        own=row[:support-1]+row[support:]
        require(all(own) and len(set(own))==5,'调位需要五位可唯一核实的自有从者。')
    cur=list(ids)
    swaps=[]
    for dst in free:
        sid=target[dst-1]
        if cur[dst-1]==sid:continue
        src=next((n for n in free if cur[n-1]==sid),None)
        if src is None:continue
        swaps.append((src,dst))
        cur[src-1],cur[dst-1]=cur[dst-1],cur[src-1]
    changes=[(n,target[n-1]) for n in reversed(free) if cur[n-1]!=target[n-1]]
    return swaps,changes


Frame = tuple[bytes | None, object, str]
Cards = dict[tuple[int, str], object]


@dataclass(frozen=True)
class FormationIO:
    """按本次运行绑定，测试时可独立替换各项识别或执行动作。"""
    roster: Callable[[object, int, bool], list[str]]
    faces: Callable[[str], object]
    crowns: Callable[[object], set[int]]
    read_cards: Callable[..., tuple[Frame, Cards, set[int]]]
    read_editor: Callable[..., tuple[Frame, Cards, set[int]]]
    equip_plan: Callable[..., Frame]
    verify_form: Callable[[object, list[dict]], None] | None = None
    fit_grand: Callable[..., tuple[Frame, Cards, set[int]]] | None = None


@dataclass(frozen=True)
class Positions:
    frame: Frame
    ids: list[str]
    target: list[str]
    replacements: list[tuple[int, str]]
    reordered: bool


@dataclass(frozen=True)
class Equipment:
    frame: Frame
    current: Cards
    crowns: set[int]
    desired: Cards
    repairs: int = 0


@dataclass(frozen=True)
class FormationTask:
    dev: Device
    slots: list[dict]
    io: FormationIO
    log: Callable[[str], None]
    cancelled: Callable[[], bool]

    def identify(self, frame: Frame) -> list[str]:
        return self.io.roster(frame[1], self.dev.support, self.dev.own_only)

    def observe(self, frame: Frame) -> tuple[Frame, list[str]]:
        """换人光效偶尔会覆盖邻位。只补读同一页，助战变化或重复身份仍立即报错。"""
        try:
            return frame,self.identify(frame)
        except UnclearPortrait:
            if self.dev.batch_formation is not True:raise
        require(not self.cancelled(),'操作已中止，未保存。')
        self.log('从者卡面暂未看清，重新取帧，不重复换人。')
        self.dev.guard()
        fresh=self.dev.snap()
        require(fresh[2]==frame[2],'复读头像时已离开原编队页，未继续。')
        return fresh,self.identify(fresh)

    def arrange(self, locked: dict, *, switch: bool, apply: bool) -> Positions:
        """先调换队内成员，再返回仍需从列表换入的从者。只读时不拖动。"""
        dev = self.dev
        frame = dev.wait(('confirm',), 3)
        frame,ids = self.observe(frame)
        target = resolve(self.slots, locked, dev.support, ids, switch=switch)
        swaps, changes = position_plan(ids, target, dev.mutable, dev.support)
        for i, (src, dst) in enumerate(swaps, 1):
            self.log(f'调位计划 {i}/{len(swaps)} · 将「{self.slots[dst-1]["name"]}」从第 {src} 位调到第 {dst} 位。')
        if apply:
            for _, sid in changes:
                self.io.faces(sid)
            if swaps:
                frame, ids = dev.reorder(frame, ids, swaps)
        return Positions(frame, ids, target, changes, bool(apply and swaps))

    def check_grand(self, crowns: set[int], ids: list[str], target: list[str]):
        for n, slot in enumerate(self.slots, 1):
            if n == self.dev.support or ids[n-1] != target[n-1]:
                continue
            require(not slot['grand'] or n in crowns,
                    f"第 {n} 位「{slot['name']}」计划有报酬提升礼装，但游戏未识别到冠位框。请核对该从者的冠位资格和关卡限制。")

    def inspect(self, team: Positions) -> Equipment:
        support = self.dev.support
        self.log(f'已核对本段固定位置，保留第 {support} 位助战，正在核对自有礼装。' if self.dev.own_only
                 else f'已核对 BBC 固定位置及第 {support} 位助战，正在核对礼装。')
        if any(s['grand'] for s in self.slots if s['id']):
            self.check_grand(self.io.crowns(team.frame[1]), team.ids, team.target)
        frame, current, crowns = self.io.read_cards(self.dev, team.frame, team.ids, self.slots)
        desired = desired_cards(self.slots, support, crowns, current, self.log)
        for slot, sid in team.replacements:
            self.log(f"第 {slot} 位需换为 {self.slots[slot-1]['name']}（{sid}）。")
        for key, value in desired.items():
            if current.get(key) != value:
                self.log(f"{label(key)}  {current.get(key) or '无'} → {value or '无'}")
        return Equipment(frame, current, crowns, desired)

    def replace(self, team: Positions, equipment: Equipment, *, direct=False) -> Equipment:
        """连续换入缺员。复用返回的编制画面，按换人后实际可用的礼装栏排动作。"""
        require(all(not s['grand'] or n in equipment.crowns or team.ids[n-1] != team.target[n-1]
                    for n, s in enumerate(self.slots, 1)), '固定从者缺少计划所需的冠位礼装槽。')
        frame = equipment.frame
        if team.replacements:
            diagnostics.phase('调位与换人')
        for slot, sid in team.replacements:
            require(not self.cancelled(), '已停止。')
            self.log(f"正在选择第 {slot} 位 {self.slots[slot-1]['name']}…")
            frame = self.dev.servant(frame, slot, sid)
        if not team.replacements and not direct:
            return equipment
        # 留在确认页（例如本次换人未生效）或需要打开冠位栏时，必须先知道
        # 哪些人实际上场。否则读隐藏礼装会把一次漏换报成「阵容发生变化」。
        repairs = 0
        observed = None
        if (direct or frame[2] == 'confirm' or
                (getattr(self.dev, 'single_ce_quest', False) is not True
                 and (self.io.crowns(frame[1]) - {self.dev.support}
                      or any(s.get('grand') for i,s in enumerate(self.slots,1) if i != self.dev.support)))):
            frame,observed = self.observe(frame)
            if observed != team.target:
                frame = self.correct_members(frame, observed, team.target, 1)
                repairs = 1
                observed = None
        diagnostics.phase('礼装调整')
        options = {'observed_ids': observed} if observed is not None else {}
        if direct and not repairs:
            frame, current, crowns = self.io.fit_grand(self.dev,frame,team.target,self.slots)
        else:
            frame, current, crowns = self.io.read_editor(
                self.dev, frame, team.target, equipment.current, team.ids, slots=self.slots, **options)
        self.check_grand(crowns, team.target, team.target)
        desired = desired_cards(self.slots, self.dev.support, crowns, current, self.log)
        return Equipment(frame, current, crowns, desired, repairs)

    def equip(self, target: list[str], equipment: Equipment) -> Frame:
        diagnostics.phase('礼装调整')
        return self.io.equip_plan(self.dev, equipment.frame, equipment.current, equipment.desired,
                                  target, equipment.crowns, self.slots)

    def repair_members(self, frame: Frame, actual: list[str], target: list[str]) -> Frame:
        """只补未到位的自有从者。绝不为进入调位页先提交错误编队。"""
        dev = self.dev
        swaps, changes = position_plan(actual, target, dev.mutable, dev.support)
        if swaps and frame[2] == 'edit':
            # 换人时漏掉某位或选到另一个目标，可先换入队内没有的目标，释放被占用的从者。
            free = set(dev.mutable)
            pending = {n for n in free if actual[n-1] != target[n-1]}
            current = list(actual)
            changes = []
            while pending:
                occupied = {current[n-1] for n in free}
                slot = next((n for n in sorted(pending) if target[n-1] not in occupied), None)
                require(slot is not None, '编制页中从者互相占位，无法直接调位。未保存，请返回队伍确认页重试。')
                changes.append((slot, target[slot-1]))
                current[slot-1] = target[slot-1]
                pending.remove(slot)
        elif swaps:
            frame, _ = dev.reorder(frame, actual, swaps)
        for slot, sid in changes:
            require(not self.cancelled(), '已停止。')
            self.io.faces(sid)
            frame = dev.servant(frame, slot, sid)
        return frame

    def correct_members(self, frame: Frame, actual: list[str], target: list[str], attempt: int) -> Frame:
        places = '、'.join(str(n) for n,(a,b) in enumerate(zip(actual,target),1) if a != b)
        require(attempt <= 2, f'自动纠正后第 {places} 位从者仍不符，未保存。')
        self.dev.batch_formation = False
        self.log(f'第 {places} 位从者不符，仅修正差异位置（{attempt}/2）。')
        diagnostics.incident('批量换队后从者不符', frame[1])
        diagnostics.phase('调位与换人')
        return self.repair_members(frame, actual, target)

    def verify_and_save(self, frame: Frame, target: list[str], desired: Cards, *, repairs=0) -> tuple[list[str], Cards]:
        """统一核对。漏换时按实际差异纠正，保存后仅等待确认页出现。"""
        diagnostics.phase('保存编队')
        self.log('正在统一核对站位、从者和礼装。')
        while True:
            require(not self.cancelled(), '操作已中止，未保存。')
            require(frame[2] in ('edit', 'confirm'), '未识别编制或确认页，未保存。')
            frame,actual = self.observe(frame)
            if actual != target:
                repairs += 1
                frame = self.correct_members(frame, actual, target, repairs)
                diagnostics.phase('保存编队')
                continue
            frame, current, crowns = self.io.read_editor(
                self.dev, frame, actual, slots=self.slots, observed_ids=actual)
            self.check_grand(crowns, actual, target)
            require(current.keys() == desired.keys(), '实际礼装栏与方案不符，未保存。')
            wrong = [k for k,v in current.items() if v != desired[k] or isinstance(v, Conflict)]
            if not wrong:
                break
            names = '、'.join(label(k) for k in wrong)
            if repairs >= 2:
                require_clear(current)
                raise RuntimeError(f'自动纠正后{names}仍与方案不符，未保存。')
            self.dev.batch_formation = False
            repairs += 1
            self.log(f'{names}不符，按最新栏位补装（{repairs}/2）。')
            diagnostics.incident('批量换队后礼装不符', frame[1])
            require(not self.cancelled(), '操作已中止，未保存。')
            frame = self.equip(target, Equipment(frame, current, crowns, desired))
            diagnostics.phase('保存编队')
        require_clear(current)
        if self.io.verify_form:
            self.io.verify_form(frame[1], self.slots)
        require(not self.cancelled(), '操作已中止，未保存。')
        if frame[2] == 'edit':
            self.log('整队核对通过，正在保存编制。')
            final = self.dev.act(frame, (1159, 668), ('confirm',), save=True, delay=1.65)
            require(final[2] == 'confirm', '未返回队伍确认页，未重复保存。')
        else:
            require(frame[2] == 'confirm', '未识别队伍确认页。')
            self.log('整队核对通过，游戏已自动返回确认页。')
        return actual, current

    def run(self, locked: dict, *, switch: bool, apply: bool) -> dict:
        previous = getattr(self.dev, 'batch_formation', False)
        self.dev.batch_formation = apply
        checkpoints = []
        def begin(name):
            checkpoints.append((name,perf_counter()))
        result = None
        try:
            result = self._execute(locked, switch=switch, apply=apply, begin=begin)
            return result
        finally:
            self.dev.batch_formation = previous
            begin('结束')
            outcome = '中断' if result is None else '符合方案' if result['same'] else '发现差异'
            elapsed = checkpoints[-1][1]-checkpoints[0][1]
            parts = [f'{name} {end-start:.2f} 秒' for (name,start),(_,end) in zip(checkpoints,checkpoints[1:])]
            mode = '调整' if apply else '只读'
            self.log(f'编队{mode} · {outcome}，共 {elapsed:.2f} 秒（{"，".join(parts)}）。')

    def _execute(self, locked: dict, *, switch: bool, apply: bool, begin: Callable[[str], None]) -> dict:
        begin('识别与调位')
        diagnostics.phase('调位与换人')
        self.dev.guard()
        team = self.arrange(locked, switch=switch, apply=apply)
        # 先换到规划从者，再打开他的冠位栏。弹窗既用于读取，也用于当场配装。
        can_fit = apply and self.dev.own_only and self.io.fit_grand is not None
        crowns = self.io.crowns(team.frame[1]) if can_fit else set()
        direct = can_fit and bool(crowns-{self.dev.support}
                                  or any(s['grand'] for i,s in enumerate(self.slots,1) if i!=self.dev.support))
        if direct:
            begin('换人与冠位配装')
            self.log('先完成换人，再逐个打开自有冠位栏，按差异配装。')
            equipment=self.replace(team,Equipment(team.frame,{},crowns,{}),direct=True)
        else:
            begin('礼装识别')
            diagnostics.phase('礼装调整')
            equipment = self.inspect(team)
        ids, current = (team.target if direct else team.ids), equipment.current
        same = (ids == team.target and current == equipment.desired
                and not any(isinstance(v, Conflict) for v in current.values()))
        if same:
            require_clear(current)
        if direct and equipment.frame[2]=='edit':same=False
        if ids == team.target and self.io.verify_form and (same or not apply):
            self.io.verify_form(equipment.frame[1], self.slots)
        changed = team.reordered or bool(direct and (team.replacements or getattr(self.dev,'grand_changed',False) is True))
        require(not self.cancelled(), '已停止。')
        if not apply:
            for key, value in current.items():
                if isinstance(value, Conflict):
                    self.log(f'{label(key)}存在冲突。只读检查未卸除，换队时将先卸下再补装。')
                if value is REMOVE:
                    self.log(f'{label(key)}无法核验。只读检查未卸除，换队时将先卸下再按方案补装。')
        elif not same:
            self.log('批量换队 · 连续换人和配装，保存前统一核对。')
            if not direct:
                if team.replacements:
                    begin('换人与读栏')
                equipment = self.replace(team, equipment)
            begin('礼装调整')
            frame = self.equip(team.target, equipment)
            begin('核对与保存')
            ids, current = self.verify_and_save(frame, team.target, equipment.desired, repairs=equipment.repairs)
            same = changed = True
        require(not self.cancelled(), '已停止。')
        self.dev.guard()
        return dict(same=same, changed=changed, ids=ids, support=self.dev.support, slots=self.slots,
                    cards=current, target_ids=team.target, target_cards=equipment.desired, own_only=self.dev.own_only)
