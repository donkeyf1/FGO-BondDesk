"""编队礼装的保留、冲突、转移与补装规则。操作由调用方提供，模块不打开设备。"""
from collections.abc import Callable
from enum import Enum

import cevision as ce
import transfer
from device import require


def label(key):
    return f'{key[0]} 号位' + ('报酬提升礼装' if key[1] == 'grand' else '通常礼装')


class Pending(Enum):
    REMOVE='无法核验的原礼装'
    def __str__(self):return self.value


REMOVE=Pending.REMOVE


class Conflict(str):
    pass


def require_clear(cards):
    for key,value in cards.items():
        require(value is not REMOVE,f'{label(key)}仍无法核验，未确认编队。')
        require(not isinstance(value,Conflict),f'{label(key)}仍有感叹号，请检查礼装重复或关卡限制。')
        require(not isinstance(value,ce.ExistingCard),f'{label(key)}仍为无法核实名称的原卡，未完成更换。')


PLACEHOLDERS={'其它'+s+'星' for s in '一二三四五'}


def keep_cards(current,slots):
    """星级占位只预留 COST。空位保持空，冲突或需让给实名栏的卡保留实际值供后续处理。"""
    if not slots:return current
    named={s.get(k) for s in slots if s.get('name')!='助战' for k in ('ce','grand')
           if s.get(k) and s.get(k) not in PLACEHOLDERS}
    for key,value in list(current.items()):
        n,k=key
        wanted=slots[n-1].get(k)
        if k!='ce' or wanted not in PLACEHOLDERS:continue
        if not value or isinstance(value,Conflict) or (isinstance(value,str) and value in named):continue
        current[key]=wanted
    return current


def desired_cards(slots, support, crowns, current, log):
    desired={(n, k): slots[n-1][k] for n in range(1, 7) if n != support
             for k in ('ce', 'grand') if k == 'ce' or n in crowns or slots[n-1]['grand']}
    for key,wanted in desired.items():
        if key[1]!='ce' or wanted not in PLACEHOLDERS:continue
        actual=current[key]
        if actual==wanted:
            action='保留原礼装'
        else:
            # “其它五星”等占位名从不送入游戏搜索。空位和让出的栏位都不补装。
            desired[key]=''
            if actual=='':action='通常礼装为空，保持空栏'
            elif isinstance(actual,Conflict):action='原礼装冲突，换队时卸下并留空'
            else:action='原礼装优先给已指定卡名的栏位，本栏留空'
        log(f'第 {key[0]} 位「{wanted}」只计算 COST，{action}。')
    return desired


def sequence(current, target):
    """常规卸装顺序。直接转移不可用时，先卸下一张打破交换环。"""
    require(current.keys() == target.keys(), '规划和实际可用的礼装栏不一致。')
    cur = current.copy()
    moves = []
    # 未知原卡和需要换下的冲突卡可能正占用后面的目标礼装。先卸，再排补装顺序。
    require(all(isinstance(v,str) for v in target.values()),'规划中的目标礼装不明确。')
    # 图标在交替闪烁。若同一张礼装有一栏出现警告，两栏均先拆下，再按目标补回。
    conflicts={str(v) for v in current.values() if isinstance(v,Conflict)}
    for k,v in current.items():
        if isinstance(v,str) and v in conflicts:v=Conflict(v)
        if v is REMOVE or isinstance(v,(ce.ExistingCard,Conflict)):
            moves.append((k,v,''))
            cur[k]=''
    for _ in range(len(target) * 2 + 1):
        todo = [k for k in target if cur[k] != target[k]]
        if not todo:
            return moves
        # 已在目标位置的副本不参与让位。另一份同名四星可直接从库存选择。
        occupied={cur[k] for k in todo if cur[k]}
        free = [k for k in todo if not target[k] or target[k] not in occupied]
        if free:
            k = min(free, key=lambda key: (bool(target[key]), not bool(cur[key])))
            value = target[k]
        else:
            k = next(key for key in todo if cur[key])
            value = ''
        moves.append((k, cur[k], value))
        cur[k] = value
    raise RuntimeError('礼装换位未能排出可行顺序。')


def apply_equipment(dev, frame, current, desired, ids, crowns, slots, *,
                    change_card: Callable, reread: Callable,
                    names: Callable[[], dict], has_ocr: Callable[[], bool],
                    source_card: Callable | None = None):
    """批量转移只区分腾空和交换，取消转移后仍要确认状态不变才允许回退卸装。"""
    cur=current.copy()
    # 保留最初全部冲突位置。即使拆掉一张后其余感叹号消失也不漏拆。
    for key,old,new in sequence(cur,desired):
        if type(old) is str:break
        require(not dev.cancelled(),'已停止。')
        frame=change_card(dev,frame,key,old,new,ids,crowns)
        cur[key]=new
    rejected=set()
    while cur!=desired:
        require(not dev.cancelled(),'已停止。')
        pair=transfer.candidate(cur,desired,dev.support,crowns)
        if pair and pair not in rejected and has_ocr():
            src,dst=pair
            parties=transfer.parties(names(),ids,src,dst,dev.support)
            if parties:
                dev.log(f'尝试直接转移「{desired[dst]}」{label(src)} → {label(dst)}。')
                frame,moved=change_card(dev,frame,dst,cur[dst],desired[dst],ids,crowns,moving=parties)
                if moved and getattr(dev,'batch_formation',False) is True:
                    # 目标为空时来源只能腾空。双方都有卡时仅查看原位置，区分
                    # 交换和腾空，免得下一步误找一张已在队内的卡。隐藏栏仍须复读。
                    remaining='' if not cur[dst] else None
                    if remaining is None and src[1]=='ce' and frame[2]=='edit' and source_card:
                        remaining=source_card(frame[1],src[0])
                        if remaining==cur[src] and remaining!=cur[dst]:
                            # 转移已确认但还显示来源原卡。只补取一帧，不重复确认或开弹窗。
                            dev.log('转移后原位尚未刷新，补看一次。')
                            require(not dev.cancelled(),'已停止。')
                            dev.guard()
                            frame=dev.snap()
                            require(frame[2]=='edit','转移后已离开队伍编制页，未重复操作。')
                            remaining=source_card(frame[1],src[0])
                    if type(remaining) is str and remaining in ('',cur[dst]):
                        cur[src],cur[dst]=remaining,desired[dst]
                        dev.log('礼装已转移，保存前统一核对。')
                        continue
                frame,now=reread(dev,frame,ids,crowns,cur,slots,(src[0],dst[0]))
                if moved:
                    expected=dict(cur)
                    expected[dst]=desired[dst]
                    expected[src]=now[src]
                    require(now[src] in ('',cur[dst]) and expected==now,'礼装转移结果不符，已暂停，请核对双方栏位。')
                    cur=now
                    dev.log('已核实礼装转移，按最新栏位继续补装。')
                    continue
                require(now==cur,'取消转移后礼装发生变化，已暂停。')
            rejected.add(pair)
            # 原位的目标卡若未被占用，换上它就能腾出旧卡，无需先卸除再进一次。
            # 互换、占位和目标为空仍按原顺序先卸除，避免再次触发转移弹窗。
            replacement=desired[src]
            if replacement and replacement not in PLACEHOLDERS and replacement not in cur.values():
                dev.log(f'未能直接转移，先给{label(src)}换上「{replacement}」腾出原礼装。')
            else:
                replacement=''
                dev.log('未能直接转移，改为卸下原礼装后按方案补装。')
            require(not dev.cancelled(),'已停止。')
            frame=change_card(dev,frame,src,cur[src],replacement,ids,crowns)
            cur[src]=replacement
            # 本轮已腾出的卡先装到目标，互换场景不再对同一对栏位反向尝试转移。
            require(not dev.cancelled(),'已停止。')
            frame=change_card(dev,frame,dst,cur[dst],desired[dst],ids,crowns)
            cur[dst]=desired[dst]
            continue
        for key,old,new in sequence(cur,desired):
            require(not dev.cancelled(),'已停止。')
            frame=change_card(dev,frame,key,old,new,ids,crowns)
        break
    return frame
