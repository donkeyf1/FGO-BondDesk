"""按导出的羁绊规划核验或调整确认页的队伍，不负责关卡导航与出击。"""
from copy import deepcopy
from functools import lru_cache
import json
import time
import cv2
import filters
import cevision as ce
import vision
import paladin
from device import CENTERS, HOME, Device, faces, require, roster, scroll_thumb
from planlib import project

MLB = ' · 满破'


def label(key):
    return f'{key[0]} 号位' + ('报酬提升礼装' if key[1] == 'grand' else '通常礼装')


def read_card(info):
    if not info.get('recognized'):
        return None
    if info['empty']:
        return ''
    return info['name'] + MLB if info.get('mlb') else None


@lru_cache(maxsize=2)
def _names(root):
    data = json.loads((root / 'BBchannel/servant_info_CH.json').read_text(encoding='utf-8-sig'))
    ans = {name: str(s['SN']) for name, s in data.items() if s.get('SN')}
    # BBC 的存档使用正式名称。不要按相似名或昵称猜测角色。
    return ans


def targets(step, config):
    """BBC 已指定的人物和助战不参与轮换，其余位置沿用规划中的相对顺序。"""
    require(config.get('server') == 'CH', '仅支持 BBC 国服配置。')
    index = config.get('assistIdx')
    require(type(index) is int and 0 <= index < 6, 'BBC 未指定唯一的助战位置。')
    slots = project(step, index + 1)
    require(slots[index]['name'] == '助战' and not slots[index]['id'],
            '规划中需要单独的助战位。')
    own_only=step.get('_own_only') is True
    if own_only:
        slots[index]=dict(slots[index],ce='',grand='',form='',condition='')
    require(all(s['id'] for i, s in enumerate(slots) if i != index),
            '暂不支持空缺的自有从者位置。')
    require(not step.get('tea'), '本段指定了茶壶，请先核对出击道具。')
    for n,s in enumerate(slots,1):
        require(step.get('_forms_ok') is True or paladin.supported(s) and not s.get('condition'),
                f"本段第 {n} 位 {s['name']} 有形象要求「{s.get('condition') or s.get('form')}」，请手动核实。")
    names = _names(ce.MAA)
    locked = {}
    for i in range(6):
        name = config.get(f'servant_{i}_name')
        if i==index and own_only:
            locked[i]='@support'
            continue
        if not name and i >= 3 and i != index:
            continue
        require(isinstance(name, str) and name in names,
                f'BBC 第 {i+1} 位未指定可核验的正式从者名称，请检查脚本。')
        locked[i] = names[name]
    used = config.get('usedServant') or []
    require(isinstance(used, (tuple, list)) and all(type(i) is int and i in locked for i in used),
            'BBC 操作序列引用了未固定或无法确认的出战角色。')
    result = [None] * 6
    result[index] = slots[index]
    pool = [s for i, s in enumerate(slots) if i != index]
    for i, sid in locked.items():
        if i == index:
            continue
        found = next((s for s in pool if s['id'] == sid), None)
        require(found is not None, f'规划中缺少 BBC 第 {i+1} 位固定从者，请切换匹配的战斗脚本。')
        result[i] = found
        pool.remove(found)
    for i in range(6):
        if result[i] is None:
            result[i] = pool.pop(0)
    known = {n + MLB for n, _, _ in ce._gallery(ce.PLANNER, 119)}
    owned = []
    for i, s in enumerate(result):
        for k in ('ce', 'grand'):
            value = s[k]
            if value:
                require(value in known, f'第 {i+1} 位礼装「{value}」缺少满破标记或识别模板。')
                if i != index:
                    owned.append(value)
    require(len(owned) == len(set(owned)), '自有礼装同名重复，无法唯一核验。')
    return result, locked, index + 1


def _resolve(slots, locked, support, ids):
    """保持所有固定槽位。无可用空位时仅对无操作指令的替补重排。"""
    for i, sid in locked.items():
        require(ids[i] == sid, f'游戏内第 {i+1} 位与 BBC 当前固定角色不符，已停止。')
    mutable = [i for i in range(6) if i not in locked]
    planned = [s['id'] for s in slots]
    planned[support - 1] = ids[support - 1]
    # 普通的先出后进顺序优先。只在纯位置互换导致死循环时调整后备顺序。
    if replacements(ids, planned, mutable, support) is None:
        remaining = [slots[i] for i in mutable]
        for i in mutable:
            s = next((s for s in remaining if s['id'] == ids[i]), None)
            slots[i] = s
            if s:
                remaining.remove(s)
        for i in mutable:
            slots[i] = slots[i] or remaining.pop(0)
            planned[i] = slots[i]['id']
    return planned


def replacements(current, target, mutable, support):
    cur = current[:]
    order = []
    while cur != target:
        occupied = cur[:support-1] + cur[support:]
        i = next((i for i in sorted(mutable, reverse=True)
                  if cur[i] != target[i] and target[i] not in occupied), None)
        if i is None:
            return None
        order.append((i + 1, target[i]))
        cur[i] = target[i]
    return order


def _crowns(a):
    # 国服有多种发光强度。核实左右两侧青色边框的形状，避免单个像素偏亮导致全队漏检。
    result = set()
    for n, x in enumerate(ce._SLOTS, 1):
        strip = a[245:366, x-3:x+1]
        b = strip[:, :, 0].mean(axis=0)
        right=a[245:366,x+187:x+190,0].mean(axis=0)
        if (184<b[0]<220 and min(b[1:])>220 and b[1]-b[0]>19
                and strip[:,1,1].mean()>172 and right[0]>210 and 180<right[1]<222
                and right[2]>217 and right[0]-right[1]>10):
            result.add(n)
    return result


def _card(a, n):
    x = ce._SLOTS[n-1]
    return read_card(ce._inspect_card(a[435:520, x:x+188], n))


def _bond_phase(a, crowns):
    # 牵绊礼装的左上角徽章独立于助战的配装和画面上的技能行。
    tpl=filters.REF['emblem']
    return any(cv2.matchTemplate(a[441:465,x+7:x+29],tpl,cv2.TM_CCOEFF_NORMED)[0,0]>.90
               for x in (ce._SLOTS[n-1] for n in crowns))


def _phase_groups(frames, crowns):
    # 确认同一张图至少连续显示两帧。技能条、羁绊数字和闪光不参与匹配。
    stable=[]
    for left,right in zip(frames,frames[1:]):
        t,(_,a,_),m=left
        u,(_,b,_),n=right
        if m!=n or not 0<u-t<=1.35:
            continue
        if all(cv2.absdiff(a[447:506,x+36:x+156],b[447:506,x+36:x+156]).mean()<3.5
               for x in (ce._SLOTS[i-1] for i in crowns)):
            stable.append((left,right))
    markers=[sample[0] for pair in stable for sample in pair if sample[2]]
    groups={}
    if markers:
        for pair in stable:
            if pair[0][2]:
                continue
            # 只选最靠近稳定牵绊徽章的完整画面，允许从任意轮显位置开始。
            distance,role,frame=min(
                ((abs(t-u),'ce' if u<t else 'grand',frame)
                 for t in markers for u,frame,_ in pair),key=lambda item:item[0])
            if distance<=2.65 and (role not in groups or groups[role][0]>distance):
                groups[role]=(distance,frame)
    return groups


def _read_phases(frames, crowns, support, expected):
    """顺序为通常、牵绊、报酬。只从游戏实测画面定位槽位，丢帧时等待。"""
    groups=_phase_groups(frames,crowns)
    if len(groups)!=2:
        return None
    result={}
    helper={}
    for role in ('ce','grand'):
        _,(_,a,_)=groups[role]
        helper[role]=_card(a,support) if expected is not None else ''
        cards={(n,role if n in crowns else 'ce'):_card(a,n) for n in range(1,7)
               if n!=support and (n in crowns or role=='ce')}
        if helper[role] is None or None in cards.values():
            return None
        result.update(cards)
    if expected is None:
        return result
    want=(expected['ce'], expected['grand'] if support in crowns else expected['ce'])
    actual=(helper['ce'],helper['grand'])
    if actual!=want:
        reason='普通与报酬位置相反' if actual==want[::-1] else '与方案不符'
        raise RuntimeError(f'助战礼装{reason}。实际通常「{actual[0] or "无"}」、报酬「{actual[1] or "无"}」，'
                           f'计划「{want[0] or "无"}」「{want[1] or "无"}」。请重新选择助战。')
    return result


def read_cards(dev, initial, ids, slots):
    support=dev.support
    own_only=getattr(dev,'own_only',False)
    expected=None if own_only else slots[support-1]
    crowns=_crowns(initial[1])
    checked=crowns-{support} if own_only else crowns
    require(own_only or not expected['grand'] or support in crowns, '规划指定了冠位助战，实际未识别到冠位标记。')
    history=[]
    deadline=time.monotonic()+25
    frame=initial
    last_attempt=0
    while True:
        # 初始截图可能已经经历了图库加载，不把它用作带时间的轮显样本。
        if checked or history:
            frame=dev.peek() if hasattr(dev,'peek') else dev.snap()
        now=time.monotonic()
        require(not dev.cancelled(),'已停止。')
        _,a,page=frame
        require(page==initial[2] and page in HOME,'核验中队伍界面发生变化。')
        observed=_crowns(a)
        require(vision._support(a,ce.MAA)==support and (observed-{support} if own_only else observed)==checked,
                '助战标记或冠位卡框发生变化，请重新核验。')
        if not checked:
            snap={(n,'ce'):_card(a,n) for n in range(1,7) if n!=support}
            if (not own_only and _card(a,support)!=expected['ce']) or None in snap.values():
                snap=None
            history.append(now)
        else:
            marked=_bond_phase(a,checked)
            history.append((now,frame,marked))
            history=[p for p in history[-34:] if now-p[0]<13.5]
            snap=None
            if now-last_attempt>1.2 and len(_phase_groups(history,checked))==2:
                last_attempt=now
                snap=_read_phases(history,checked,support,expected)
        if snap is not None:
            require(ids==roster(a,support,own_only),'礼装核验时从者发生变化。')
            if frame[0] is None:
                frame=(cv2.imencode('.png',a,[cv2.IMWRITE_PNG_COMPRESSION,1])[1].tobytes(),a,page)
            return frame,snap,crowns
        if now>=deadline or (not checked and len(history)>=3):
            break
        time.sleep(.055 if checked else .24)
    if checked:
        raise RuntimeError('未能稳定识别冠位轮显、牵绊徽章或满破标记。请检查遮挡、礼装和游戏帧率。')
    if own_only:
        raise RuntimeError('未能确认自有礼装，请检查卡面与满破状态。')
    raise RuntimeError('未能确认助战礼装及自有满破礼装。请检查所选助战和卡面。')

def desired_cards(slots, support, crowns):
    return {(n, k): slots[n-1][k] for n in range(1, 7) if n != support
            for k in ('ce', 'grand') if k == 'ce' or n in crowns or slots[n-1]['grand']}


def read_editor(dev, frame, ids, prior=None, previous_ids=None, *, slots=None):
    """编制页只展示通常礼装。已有冠位在换人时保留，保存前逐个点开复核。"""
    if frame[2]=='confirm' and slots is not None:
        return read_cards(dev,frame,ids,slots)
    require(frame[2] == 'edit' and roster(frame[1], dev.support,dev.own_only) == ids,
            '无法在队伍编制页确认从者。')
    crowns = _crowns(frame[1])
    current = {}
    for n in range(1, 7):
        if n == dev.support:
            continue
        if n not in crowns:
            current[n, 'ce'] = _card(frame[1], n)
        elif (prior and previous_ids and ids[n-1] == previous_ids[n-1]
              and (n, 'grand') in prior and _card(frame[1], n) == prior[n, 'ce']):
            current[n, 'ce'] = prior[n, 'ce']
            current[n, 'grand'] = prior[n, 'grand']
        else:
            dialog = dev.act(frame, (CENTERS[n-1], 475), ('dialog',), delay=1)
            pair = ce.inspect_grand(dialog[0])
            require(pair['dialog'], f'未能确认第 {n} 位的冠位礼装弹窗。')
            for k in ('ce', 'grand'):
                current[n, k] = read_card(pair[k])
                require(current[n, k] is not None, f'{label((n,k))}无法核验。')
            frame = dev.act(dialog, (839, 561), HOME if slots is not None else ('edit',), delay=1)
            require(roster(frame[1], dev.support,dev.own_only) == ids and _crowns(frame[1]) == crowns,
                    '冠位礼装核验期间从者发生变化。')
            if frame[2]=='confirm':
                return read_cards(dev,frame,ids,slots)
        require(current[n, 'ce'] is not None, f'第 {n} 位通常礼装无法核验。')
    return frame, current, crowns


def sequence(current, target):
    """先释放被占用的礼装。出现交换环时先卸一张，不确认抢占弹窗。"""
    require(current.keys() == target.keys(), '规划和实际可用的礼装栏不一致。')
    cur = current.copy()
    moves = []
    for _ in range(len(target) * 2 + 1):
        todo = [k for k in target if cur[k] != target[k]]
        if not todo:
            return moves
        free = [k for k in todo if not target[k] or target[k] not in cur.values()]
        if free:
            k = min(free, key=lambda key: (bool(target[key]), not bool(cur[key])))
            value = target[k]
        else:
            k = next(key for key in todo if cur[key])
            value = ''
        moves.append((k, cur[k], value))
        cur[k] = value
    raise RuntimeError('礼装换位未能排出可行顺序。')


def find_card(dev,page,before,after):
    name=after or before
    mode='available' if after else 'current'
    def check_page(p):
        previous=ce.preview_ce(p[0])
        require(previous.get('recognized') and previous.get('name')==before.removesuffix(MLB),
                '礼装列表当前预览已变化，已停止。')
        return ce.first_choice(p[0],name,mode)
    hit=check_page(page)
    if hit:
        return page,hit
    page=filters.equips(dev,page)
    hit=check_page(page)
    if hit:
        return page,hit
    for y in (433,588):
        for _ in range(12):
            thumb=scroll_thumb(page[1])
            if thumb is None or (y==433 and thumb[0]<=211):
                break
            page=dev.act(page,(598,y),(page[2],),drag=True,delay=.74)
            hit=check_page(page)
            if hit:
                return page,hit
            if scroll_thumb(page[1])==thumb:
                break
    raise RuntimeError(f'筛选后未找到可选的「{name}」。请检查持有、满破、装备占用和关卡限制。')


def choose_card(dev,page,before,after,crowned):
    raw,_,kind=page
    require(kind in ('ce','reward'),'礼装列表未打开。')
    original=ce.preview_ce(raw)
    require(original.get('recognized') and original.get('name')==before.removesuffix(MLB),
            '当前礼装与计划起点不一致，未改动此槽。')
    page,h=find_card(dev,page,before,after)
    point=(h['x'],h['y'] if after else h['y']+65)
    page=dev.act(page,point,(kind,),card=(after or before,'available' if after else 'current'))
    preview=ce.preview_ce(page[0])
    require(preview.get('recognized') and preview.get('name')==after.removesuffix(MLB),
            '新礼装预览不匹配，未点击礼装决定。')
    if after:
        require(any(t['current'] and t['id']==h['id'] for t in ce.find_ce(page[0],after)),
                '未能核实选中的满破礼装。')
    return dev.act(page,(1129,302),('dialog',) if crowned else HOME,delay=1.18)

def change_card(dev,frame,key,before,after,ids,crowns):
    slot,k=key
    crowned=slot in crowns
    require(slot != dev.support and (k=="ce" or crowned), "不可改动助战或不存在的冠位槽。")
    require(frame[2] in HOME and roster(frame[1],dev.support,dev.own_only)==ids and _crowns(frame[1])==crowns,'当前队伍有变，停止修改。')
    dev.log(f"{label(key)}  {before or '无'} → {after or '无'}")
    point=(CENTERS[slot-1],475)
    if crowned:
        dialog=dev.act(frame,point,('dialog',),delay=1)
        old=ce.inspect_grand(dialog[0])
        require(old['dialog'] and read_card(old[k])==before and all(read_card(old[t]) is not None for t in ('ce','grand')),'冠位槽与轮显核验不一致。')
        page=dev.act(dialog,(890 if k=='grand' else 390,306),
                     ('reward',) if k=='grand' else ('ce',),delay=1.35)
    else:
        require(read_card(ce.inspect_ce(frame[0],slot))==before,'通常礼装与预期不同。')
        page=dev.act(frame,point,('ce',),delay=1.3)
    nxt=choose_card(dev,page,before,after,crowned)
    if crowned:
        updated=ce.inspect_grand(nxt[0])
        other='ce' if k=='grand' else 'grand'
        require(updated['dialog'] and read_card(updated[k])==after and
                read_card(updated[other])==read_card(old[other]),'冠位礼装复核失败，已停在选择框。')
        nxt=dev.act(nxt,(839,561),HOME,delay=1)
    else:
        require(read_card(ce.inspect_ce(nxt[0],slot))==after,'通常礼装未生效，请在编制页复核。')
    return nxt

def prepare(step, config, log, cancelled, apply=True):
    """核验或修改队伍。返回最终观察结果；存疑、脚本冲突或中止时抛出中文异常。"""
    require(type(apply) is bool and isinstance(config, dict), '换队参数无效。')
    require(not cancelled(), '已停止。')
    slots, locked, support = targets(step, config)
    dev = Device(log, cancelled)
    dev.support = support
    dev.own_only = step.get('_own_only') is True
    dev.mutable = tuple(i+1 for i in range(6) if i not in locked)
    dev.expected = deepcopy(config)
    dev.guard()
    initial = dev.wait(('confirm',), 3)
    ids = roster(initial[1], support,dev.own_only)
    target = _resolve(slots, locked, support, ids)
    changes = replacements(ids, target, [n-1 for n in dev.mutable], support)
    require(changes is not None, '替补需要手动调整位置。')
    log(f'已核实自有固定从者，保留第 {support} 位助战，正在核对自有礼装。' if dev.own_only
        else f'已核实 BBC 固定从者及第 {support} 位助战，正在核对礼装。')
    frame, current, crowns = read_cards(dev, initial, ids, slots)
    desired = desired_cards(slots, support, crowns)
    for slot, sid in changes:
        log(f"第 {slot} 位需换为 {slots[slot-1]['name']}（{sid}）。")
    for key, value in desired.items():
        if current.get(key) != value:
            log(f"{label(key)}  {current.get(key) or '无'} → {value or '无'}")
    same = ids == target and current == desired
    if ids==target and not step.get('_forms_ok'):paladin.verify(frame[1],slots,ce.MAA)
    changed = False
    require(not cancelled(), '已停止。')
    if apply and not same:
        for slot, sid in changes:
            faces(sid)
        # 固定位置不可能在换人后凭空获得冠位资格，提前拦截。
        require(all(not s['grand'] or n in crowns or ids[n-1] != target[n-1]
                    for n, s in enumerate(slots, 1)),
                '固定从者缺少计划所需的冠位礼装槽。')
        for slot, sid in changes:
            log(f"正在选择第 {slot} 位 {slots[slot-1]['name']}…")
            frame = dev.servant(frame, slot, sid)
        require(roster(frame[1], support,dev.own_only) == target, '替换后的阵容不符，已停止。')
        if changes:
            # 冠位资格随从者切换。替换前的礼装快照不能用于下一个人。
            frame, current, crowns = read_editor(dev, frame, target, current, ids, slots=slots)
            desired = desired_cards(slots, support, crowns)
        for key, old, new in sequence(current, desired):
            frame = change_card(dev, frame, key, old, new, target, crowns)
        frame, before_save, _ = read_editor(dev, frame, target, slots=slots)
        if not step.get('_forms_ok'):paladin.verify(frame[1],slots,ce.MAA)
        require(before_save == desired and not cancelled(), '编制复核未通过或操作已中止，未保存。')
        if frame[2]=='edit':
            log('已逐位核实从者和礼装，正在保存编制。')
            final = dev.act(frame, (1159, 668), ('confirm',), save=True, delay=1.65)
        else:
            require(frame[2]=='confirm','未识别队伍确认页。')
            log('游戏已自动返回确认页，正在复核整队。')
            final=frame
        ids = roster(final[1], support,dev.own_only)
        require(ids == target, '保存后队伍与目标不符。')
        frame, current, _ = read_cards(dev, final, ids, slots)
        if not step.get('_forms_ok'):paladin.verify(frame[1],slots,ce.MAA)
        if current != desired:
            details = [f"{label(k)} 实际为「{current.get(k) or '无'}」，计划为「{desired.get(k) or '无'}」"
                       for k in sorted(current.keys() | desired.keys()) if current.get(k)!=desired.get(k)]
            raise RuntimeError('保存后礼装不符。'+'。'.join(details))
        same = changed = True
    require(not cancelled(), '已停止。')
    dev.guard()
    return dict(same=same, changed=changed, ids=ids, support=support, slots=slots,
                cards=current, target_ids=target, target_cards=desired, own_only=dev.own_only)
