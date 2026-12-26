"""按导出的羁绊规划核验或调整确认页的队伍，不负责关卡导航与出击。"""
from copy import deepcopy
from enum import Enum
from functools import lru_cache
import json
import time
import cv2
import filters
import gear
import lineup
import batchcfg
import transfer
import components
import cevision as ce
import vision
import paladin
from device import CENTERS, HOME, Device, faces, require, roster, scroll_thumb
from planlib import project

MLB = ' · 满破'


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


def read_card(info,art=None):
    if not info.get('recognized'):
        if (art is not None and info.get('mlb') is True and not info.get('conflict')
                and art.shape==(85,188,3) and art[6:58,12:165].std()>25):
            return ce.ExistingCard(art)
        return None
    if info['empty']:
        return ''
    if not info.get('mlb'):return None
    name=info['name']+MLB
    return Conflict(name) if info.get('conflict') else name


def owned_value(info):
    # 不猜卡名或是否空栏，待进入该栏列表后仅使用「卸除」。助战不走此路径。
    value=read_card(info)
    return REMOVE if value is None else value


def dialog_value(pair,frame,key):
    return owned_value(pair[key])


@lru_cache(maxsize=2)
def _names(root):
    data = json.loads((root / 'BBchannel/servant_info_CH.json').read_text(encoding='utf-8-sig'))
    ans = {name: str(s['SN']) for name, s in data.items() if s.get('SN')}
    # BBC 的存档使用正式名称。不要按相似名或昵称猜测角色。
    return ans


PLACEHOLDERS={'其它'+s+'星' for s in '一二三四五'}


def keep_cards(current,slots):
    """星级占位没有可供搜索的卡名。仅保留该栏已有且无冲突的卡片。"""
    if not slots:return current
    for key,value in list(current.items()):
        n,k=key
        wanted=slots[n-1].get(k)
        if k!='ce' or wanted not in PLACEHOLDERS:continue
        require(bool(value) and not isinstance(value,Conflict),
                f'第 {n} 位「{wanted}」仅指定星级，请先手动装备所需的通常礼装并排除冲突。')
        require(not any(value in (s.get('ce'),s.get('grand')) for s in slots),
                f'第 {n} 位要保留的原礼装也是其他栏的目标，请先调整占位礼装。')
        current[key]=wanted
    return current


def targets(step, config):
    """保留助战与固定从者，轮换位沿用规划中的相对顺序。"""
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
    for n,s in enumerate(slots,1):
        require(step.get('_forms_ok') is True or paladin.supported(s) and not s.get('condition'),
                f"本段第 {n} 位 {s['name']} 有形象要求「{s.get('condition') or s.get('form')}」，请手动核实。")
    names = _names(ce.MAA)
    selected=step.get('_fixed')
    fixed=lineup.fixed_slots(config,selected)
    locked = {}
    for i in range(6):
        if i+1 not in fixed:continue
        name=config.get(f'servant_{i}_name')
        if i==index and own_only:
            require(i>=3 or bool(name),f'BBC 第 {i+1} 位是助战，请先在 BBC 选定助战从者。')
            locked[i]='@support'
            continue
        if not name and i!=index and selected is not None:
            locked[i]=slots[i]['id']
            continue
        if not name and i<3 and i!=index:
            raise RuntimeError(f'BBC 第 {i+1} 位未填写。请填写固定从者，或启用自定义固定站位并取消勾选该位。')
        require(isinstance(name, str) and name in names,
                f'BBC 第 {i+1} 位未指定可核验的正式从者名称，请检查脚本。')
        locked[i] = names[name]
    used = config.get('usedServant') or []
    require(selected is not None or isinstance(used, (tuple, list)) and all(type(i) is int and i in locked for i in used),
            'BBC 操作序列引用了未固定或无法确认的出战角色。')
    require(len(set(s['id'] for j,s in enumerate(slots) if j!=index))==5,'规划中的自有从者不可重复。')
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
    if step.get('_front_bonus'):
        require({s['id'] for s in step['slots'][:3]}=={s['id'] for s in result[:3]},
                '本次按前排加成计算，BBC 脚本会改变前后排成员。请在编成中锁定与脚本相同的前排后重新计算。')
    known = {n + MLB for n, _, _ in ce._gallery(ce.PLANNER, 119)}
    owned = []
    for i, s in enumerate(result):
        for k in ('ce', 'grand'):
            value = s[k]
            if k=='ce' and value in PLACEHOLDERS and i!=index:continue
            if value:
                require(value in known, f'第 {i+1} 位礼装「{value}」缺少满破标记或识别模板。')
                if i != index:
                    owned.append(value)
    require(len(owned) == len(set(owned)), '自有礼装同名重复，无法唯一核验。')
    if selected is not None:
        lineup.bbc_changes(result,config,names)
    return result, locked, index + 1


def sync_names(step,config,slots=None):
    if step.get('_fixed') is None:return {}
    if slots is None:slots=targets(step,config)[0]
    return lineup.bbc_changes(slots,config,_names(ce.MAA))


def validate_range(bundle,cfg,first,last):
    frozen={}
    cache={}
    sync=False
    preview=[]
    for row in bundle['steps']:
        if row['end']<first or row['start']>last:continue
        try:
            active=batchcfg.active(bundle,row,cfg,cache)
            step=dict(row,_own_only=bundle['_own_only'],_forms_ok=True,**batchcfg.options(bundle,row,active))
            slots,locked,support=targets(step,active)
            binding=bundle.get('_bindings',{}).get(row['start'])
            prev=frozen.setdefault(binding,locked)
            for i,sid in locked.items():
                require(prev.get(i)==sid,f'第 {i+1} 位为固定站位，但规划中的从者发生变化，请锁定同一从者或取消固定。')
            if prev is locked:
                preview.append(dict(formation=binding[0] if binding else None,name=binding[1] if binding else '',
                                  locked=sorted(i+1 for i in locked),support=support,master=active.get('master_equip'),
                                  masterName=gear.resources(active.get('master_equip'))[0] if bundle.get('_auto_master') else ''))
            sync=bool(sync_names(step,active,slots)) or sync
        except (ValueError,RuntimeError) as e:
            raise RuntimeError(f"第 {row['start']} 局编成不兼容。{e}") from None
    require(preview,'本次范围没有编成。')
    require(bundle.get('_auto_master') or len({item['master'] for item in preview})<=1,'所选脚本需要不同的御主礼装，请开启按 BBC 脚本切换御主服，或分段执行。')
    require(len({item['support'] for item in preview})<=1,'所选脚本的助战站位不一致。请在 BBC 统一助战位置和对应技能顺序，或分段执行。')
    bundle['_preview']=preview
    return preview[0]['locked'],sync


def _resolve(slots, locked, support, ids, *,switch=False):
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


def _card(a, n, *,own=False,reward=False):
    x = ce._SLOTS[n-1]
    art=a[435:520, x:x+188]
    if reward and ce.reward_placeholder(art):return ''
    info=ce._inspect_card(art,n)
    return owned_value(info) if own else read_card(info)


def _bond_emblem(a,x):
    # 蓝色圆章与橙色剑徽都表示中间的牵绊栏。剑徽镂空处随礼装底图变化，
    # 只比较两种不同底图下都不变的像素，避免用橙色卡面或技能图标作依据。
    if cv2.matchTemplate(a[441:465,x+7:x+29],filters.REF['emblem'],cv2.TM_CCOEFF_NORMED)[0,0]>.90:
        return True
    sword=filters.REF['emblem_sword']
    mask=sword.any(axis=2)
    return bool(cv2.absdiff(a[440:469,x+4:x+34],sword)[mask].mean()<16)


def _bond_phase(a, crowns):
    return any(_bond_emblem(a,ce._SLOTS[n-1]) for n in crowns)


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
        reward=role=='grand'
        helper[role]=_card(a,support,reward=reward and support in crowns) if expected is not None else ''
        cards={(n,role if n in crowns else 'ce'):_card(a,n,own=True,reward=reward and n in crowns) for n in range(1,7)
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


def dialog_cards(dev,frame,ids,slots,crowns):
    """确认页的轮播不完整时，逐个打开自有冠位三栏，只点取消返回。"""
    require(dev.own_only and frame[2]=='confirm' and dev.inspect_dialogs,'当前模式不能打开礼装栏。')
    support=dev.support
    require(roster(frame[1],support,True)==ids,'从者已变化，未打开礼装弹窗。')
    result={}
    for n in sorted(crowns-{support}):
        dev.log(f'第 {n} 位改用三栏弹窗核对通常与报酬提升礼装。')
        dialog=dev.act(frame,(CENTERS[n-1],475),('dialog',),delay=.85)
        pair=ce.inspect_grand(dialog[0])
        require(pair['dialog'],f'第 {n} 位未确认三栏礼装弹窗，未作选择。')
        for k in ('ce','grand'):
            result[n,k]=dialog_value(pair,dialog[1],k)
        frame=dev.act(dialog,(439,561),('confirm',),delay=.95)
        require(roster(frame[1],support,True)==ids and _crowns(frame[1])==crowns,
                f'第 {n} 位核实后阵容或冠位发生变化。')
    for n in range(1,7):
        if n!=support and n not in crowns:result[n,'ce']=_card(frame[1],n,own=True)
    return frame,keep_cards(result,slots),crowns


def read_cards(dev, initial, ids, slots):
    support=dev.support
    own_only=getattr(dev,'own_only',False)
    expected=None if own_only else slots[support-1]
    crowns=_crowns(initial[1])
    checked=crowns-{support} if own_only else crowns
    require(own_only or not expected['grand'] or support in crowns, '规划指定了冠位助战，实际未识别到冠位标记。')
    history=[]
    fallback=own_only and initial[2]=='confirm' and getattr(dev,'inspect_dialogs',False) is True
    deadline=time.monotonic()+(10 if fallback else 25)
    samples=markers=attempts=0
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
            snap={(n,'ce'):_card(a,n,own=True) for n in range(1,7) if n!=support}
            if (not own_only and _card(a,support)!=expected['ce']) or None in snap.values():
                snap=None
            history.append(now)
        else:
            marked=_bond_phase(a,checked)
            samples+=1
            markers+=int(marked)
            history.append((now,frame,marked))
            history=[p for p in history[-34:] if now-p[0]<13.5]
            snap=None
            if now-last_attempt>1.2 and len(_phase_groups(history,checked))==2:
                last_attempt=now
                attempts+=1
                snap=_read_phases(history,checked,support,expected)
        if snap is not None:
            require(ids==roster(a,support,own_only),'礼装核验时从者发生变化。')
            if frame[0] is None:
                frame=(cv2.imencode('.png',a,[cv2.IMWRITE_PNG_COMPRESSION,1])[1].tobytes(),a,page)
            return frame,keep_cards(snap,slots),crowns
        if now>=deadline or (not checked and len(history)>=3):
            break
        time.sleep(.055 if checked else .24)
    if checked:
        dev.log(f'冠位轮显核验 · 位置 {sorted(checked)}，采样 {samples} 帧，牵绊徽章 {markers} 帧，完整轮显核验 {attempts} 次。')
        if fallback:
            return dialog_cards(dev,frame,ids,slots,crowns)
        if not markers:
            raise RuntimeError('未识别到冠位牵绊徽章。请检查牵绊礼装栏，保留队伍确认页以便排查。')
        if not attempts:
            raise RuntimeError('已看到牵绊徽章，未采到稳定的通常和报酬礼装画面。请检查游戏是否正常轮显。')
        raise RuntimeError('已识别冠位轮显，未能核实助战礼装或满破标记。请检查助战配装。')
    if own_only:
        raise RuntimeError('未能确认自有礼装，请检查卡面与满破状态。')
    raise RuntimeError('未能确认助战礼装及自有满破礼装。请检查所选助战和卡面。')

def desired_cards(slots, support, crowns):
    return {(n, k): slots[n-1][k] for n in range(1, 7) if n != support
            for k in ('ce', 'grand') if k == 'ce' or n in crowns or slots[n-1]['grand']}


def visible_warnings(image,support):
    return {n for n,x in enumerate(ce._SLOTS,1) if n!=support and ce._warning(image[435:520,x:x+188])}


def read_editor(dev, frame, ids, prior=None, previous_ids=None, *, slots=None):
    """编制页只展示通常礼装。已有冠位在换人时保留，保存前逐个点开复核。"""
    if frame[2]=='confirm' and slots is not None:
        return read_cards(dev,frame,ids,slots)
    require(frame[2] == 'edit' and roster(frame[1], dev.support,dev.own_only) == ids,
            '无法在队伍编制页确认从者。')
    crowns = _crowns(frame[1])
    warned=visible_warnings(frame[1],dev.support)
    current = {}
    for n in range(1, 7):
        if n == dev.support:
            continue
        if n not in crowns:
            current[n, 'ce'] = _card(frame[1], n, own=True)
        elif (prior and previous_ids and ids[n-1] == previous_ids[n-1]
              and (n, 'grand') in prior and _card(frame[1], n) == prior[n, 'ce']
              and n not in warned):
            current[n, 'ce'] = prior[n, 'ce']
            current[n, 'grand'] = prior[n, 'grand']
        else:
            dialog = dev.act(frame, (CENTERS[n-1], 475), ('dialog',), delay=1)
            pair = ce.inspect_grand(dialog[0])
            require(pair['dialog'], f'未能确认第 {n} 位的冠位礼装弹窗。')
            for k in ('ce', 'grand'):
                current[n, k] = dialog_value(pair,dialog[1],k)
                if isinstance(current[n,k],Conflict):
                    dev.log(f'{label((n,k))}有感叹号，已核实卡面，保存前将重新检查。')
            frame = dev.act(dialog, (839, 561), HOME if slots is not None else ('edit',), delay=1)
            require(roster(frame[1], dev.support,dev.own_only) == ids and _crowns(frame[1]) == crowns,
                    '冠位礼装核验期间从者发生变化。')
            if frame[2]=='confirm':
                return read_cards(dev,frame,ids,slots)
            warned.update(visible_warnings(frame[1],dev.support))
    # 复核每个冠位后保留前面帧出现过的警告，避免闪烁令同一冲突漏拆。
    for n in sorted(warned):
        v=current[n,'ce']
        if v and isinstance(v,str):
            current[n,'ce']=Conflict(v)
            if n not in crowns or not isinstance(v,Conflict):
                dev.log(f'第 {n} 位通常礼装有感叹号，保存前将重新检查。')
    return frame, keep_cards(current,slots), crowns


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


def check_preview(page,before):
    if isinstance(before,ce.ExistingCard):
        require(before.matches_preview(page[1]),'图库外原礼装与列表预览不符，未操作。')
    else:
        previous=ce.preview_ce(page[0])
        expected=before.removesuffix(MLB)
        require((previous.get('name')==expected if previous.get('recognized') else
                 bool(expected and _preview_title(page[1],expected))),
                '礼装列表当前预览已变化，已停止。')


def find_card(dev,page,before,after,*,moving=False):
    name=after or before
    mode='transfer' if moving else 'available' if after else 'current'
    def check_page(p):
        check_preview(p,before)
        return ce.first_choice(p[0],name,mode)
    hit=check_page(page)
    if hit:
        return page,hit
    if isinstance(name,ce.ExistingCard):
        raise RuntimeError('未找到与原卡面一致且带「卸除」的满破礼装。请手动卸下此栏后再试。')
    # 转移只在当前列表核对。未显示、同名歧义或筛选隐藏时走常规卸装。
    if moving:return page,None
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


def remove_original(dev,page,crowned):
    # 不依赖原卡名、满破或目标模板。当前栏和列表类型由上层核对。
    raw,a,kind=page
    require(kind in ('ce','reward') and ce._list_page(a),'未打开指定的礼装列表。')
    hit=ce.remove_button(a)
    if hit is None and filters.button(a,kind) is True:
        dev.log('原礼装可能被筛选隐藏，清除礼装筛选后重新查找「卸除」。')
        menu=filters.Menu(dev,page)
        require(menu.active,'礼装筛选已改变，停止卸除。')
        menu.tap((222,635))
        page=menu.apply(False,filters.dialog)
        hit=ce.remove_button(page[1])
    require(hit is not None,'无法唯一确认当前礼装的「卸除」按钮。请检查筛选或遮挡，未点击其他卡片。')
    point=(hit['x'],ce.click_y(hit,True))
    changed=dev.act(page,point,(kind,),card=('', 'remove'))
    preview=ce.preview_ce(changed[0])
    require(preview.get('recognized') and preview.get('empty') is True
            and ce.remove_button(changed[1]) is None,'未确认卸除后的预览为空，未点击礼装决定。')
    return dev.act(changed,(1129,302),('dialog',) if crowned else HOME,delay=1.18)


def choose_card(dev,page,before,after,crowned):
    raw,_,kind=page
    require(kind in ('ce','reward'),'礼装列表未打开。')
    if before is REMOVE or isinstance(before,ce.ExistingCard) or (isinstance(before,Conflict) and not after):
        require(after=='','须先卸下原礼装再补装。')
        return remove_original(dev,page,crowned)
    check_preview(page,before)
    page,h=find_card(dev,page,before,after)
    point=(h['x'],ce.click_y(h,not after))
    page=dev.act(page,point,(kind,),card=(after or before,'available' if after else 'current'))
    return confirm_selection(dev,page,h,after,crowned)


def _preview_title(frame,expected):
    if not expected or not ce._list_page(frame):return False
    import lantern
    words=lantern.read(frame,[[279,183,889,232],[282,190,785,227]])
    return len(words)==2 and all(score>=.90 and text.strip()==expected for text,score in words)


def confirm_selection(dev,page,h,after,crowned):
    preview=ce.preview_ce(page[0])
    import diagnostics
    expected=after.removesuffix(MLB)
    match=preview.get('recognized') and preview.get('name')==expected
    ocr=False
    if not match and after and not preview.get('recognized') and h.get('mlb') is True:
        ocr=_preview_title(page[1],expected)
    diagnostics.detail('preview',expected=int(h.get('id') or 0) if str(h.get('id')).isdigit() else None,
                       actual=int(preview['id']) if str(preview.get('id')).isdigit() else None,
                       x=h.get('x'),y=h.get('y'),score=preview.get('score'),mlb=h.get('mlb'),matched=bool(match),ocr=ocr)
    require(match or ocr,'新礼装预览不匹配，未点击礼装决定。')
    if after:
        current=[t for t in ce.find_ce(page[0],after) if t['current']]
        verified=any(t['id']==h['id'] for t in current)
        if not current and h.get('name')==expected and h.get('mlb') is True and not h.get('current'):
            # 选中后的“卸除”会遮住卡面。沿用点击前的网格，复核同一格的唯一按钮和完整卡名。
            marker=ce.remove_button(page[1],medium='remove_y' in h)
            if marker and abs(marker['x']-h['x'])<=6 and abs(ce.click_y(marker,True)-ce.click_y(h,True))<=8:
                verified=ocr or _preview_title(page[1],expected)
                if verified:dev.log('礼装已按点击前的满破标记、完整卡名及同格卸除按钮复核。')
        diagnostics.detail('preview',step=2,current=len(current),matched=bool(verified),mlb=h.get('mlb'))
        require(verified,'未能核实选中的满破礼装。')
        if ocr and current:dev.log('礼装横幅未识别，已用完整标题复核。')
    return dev.act(page,(1129,302),('dialog',) if crowned else HOME,delay=1.18)

def change_card(dev,frame,key,before,after,ids,crowns,*,moving=None):
    slot,k=key
    crowned=slot in crowns
    require(slot in range(1,7) and slot!=dev.support and (k=='ce' or (k=='grand' and crowned)), "不可改动助战或不存在的冠位槽。")
    require(frame[2] in HOME and roster(frame[1],dev.support,dev.own_only)==ids and _crowns(frame[1])==crowns,'当前队伍有变，停止修改。')
    if before is REMOVE or isinstance(before,Conflict):
        require(not after,'冲突或无法核验的原礼装必须先卸除。')
    if isinstance(before,Conflict):
        dev.log(f'{label(key)}涉及礼装冲突，先卸下后统一补装。')
    if before is REMOVE or isinstance(before,ce.ExistingCard):
        dev.log(f'{label(key)}无法核验，先卸下该栏原礼装，核实空栏后按方案补装。')
    dev.log(f"{label(key)}  {before or '无'} → {after or '无'}")
    point=(CENTERS[slot-1],475)
    if moving:
        require(bool(after) and type(before) is str and type(after) is str,'礼装转移前置条件改变。')
    if crowned:
        dialog=dev.act(frame,point,('dialog',),delay=1)
        old=ce.inspect_grand(dialog[0])
        require(old['dialog'],'未能识别冠位礼装弹窗。')
        actual=dialog_value(old,dialog[1],k)
        if actual=='' and not after:
            return dev.act(dialog,(839,561),HOME,delay=1)
        require(actual==before or (before is REMOVE and actual!='') or (isinstance(before,Conflict) and actual is REMOVE and not after),'冠位槽与轮显核验不一致。')
        page=dev.act(dialog,(890 if k=='grand' else 390,306),
                     ('reward',) if k=='grand' else ('ce',),delay=1.35)
    else:
        actual=_card(frame[1],slot,own=True)
        if actual=='' and not after:return frame
        require(actual==before or (before is REMOVE and actual!='') or (isinstance(before,Conflict) and actual is REMOVE and not after),'通常礼装与预期不同。')
        page=dev.act(frame,point,('ce',),delay=1.3)
    if moving:
        nxt,success=transfer_selection(dev,page,before,after,crowned,moving)
        if not success:return nxt,False
    else:
        nxt=choose_card(dev,page,before,after,crowned)
    if crowned:
        updated=ce.inspect_grand(nxt[0])
        other='ce' if k=='grand' else 'grand'
        require(updated['dialog'] and read_card(updated[k])==after and
                dialog_value(updated,nxt[1],other)==dialog_value(old,dialog[1],other),'冠位礼装复核失败，已停在选择框。')
        nxt=dev.act(nxt,(839,561),HOME,delay=1)
    else:
        require(read_card(ce.inspect_ce(nxt[0],slot))==after,'通常礼装未生效，请在编制页复核。')
    return (nxt,True) if moving else nxt


def transfer_selection(dev,page,before,after,crowned,moving):
    kind=page[2]
    page,h=find_card(dev,page,before,after,moving=True)
    if h:
        page=dev.act(page,(h['x'],h['y']),('transfer',kind),card=(after,'transfer'),delay=1.12)
        if page[2]=='transfer':
            if transfer.matches(page[1],moving,dev.log):
                page=dev.act(page,(839,563),(kind,),delay=1)
                return confirm_selection(dev,page,h,after,crowned),True
            dev.log('未能确认直接转移，点「否」返回。核对原编队后将尝试卸下再装。')
            page=dev.act(page,(439,563),(kind,),delay=1)
    check_preview(page,before)
    returned=dev.act(page,(87,40),('dialog',*HOME) if crowned else HOME,delay=1)
    if crowned and returned[2]=='dialog':
        returned=dev.act(returned,(439,561),HOME,delay=1)
    return returned,False


def reread(dev,frame,ids,crowns,current,slots,positions):
    previous=list(ids)
    for n in positions:
        previous[n-1]=None
    frame,now,seen=read_editor(dev,frame,ids,current,previous,slots=slots)
    require(crowns==seen,'转移后冠位发生变化，已停止。')
    require_clear(now)
    return frame,now


def equip_plan(dev,frame,current,desired,ids,crowns,slots):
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
        if pair and pair not in rejected and components.has_ocr(ce.MAA):
            src,dst=pair
            names=transfer.parties(_names(ce.MAA),ids,src,dst,dev.support)
            if names:
                dev.log(f'尝试直接转移「{desired[dst]}」{label(src)} → {label(dst)}。')
                frame,moved=change_card(dev,frame,dst,cur[dst],desired[dst],ids,crowns,moving=names)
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
            dev.log('未能直接转移，改为卸下原礼装后按方案补装。')
            frame=change_card(dev,frame,src,cur[src],'',ids,crowns)
            cur[src]=''
            continue
        for key,old,new in sequence(cur,desired):
            require(not dev.cancelled(),'已停止。')
            frame=change_card(dev,frame,key,old,new,ids,crowns)
        break
    return frame


def prepare(step, config, log, cancelled, apply=True):
    """核验或修改队伍。返回最终观察结果；存疑、脚本冲突或中止时抛出中文异常。"""
    require(type(apply) is bool and isinstance(config, dict), '换队参数无效。')
    require(not cancelled(), '已停止。')
    slots, locked, support = targets(step, config)
    dev = Device(log, cancelled)
    dev.inspect_dialogs=apply
    dev.support = support
    dev.own_only = step.get('_own_only') is True
    switch=step.get('_switch') is True
    dev.mutable = tuple(i+1 for i in range(6) if i+1!=support and (switch or i not in locked))
    dev.expected = deepcopy(step.get("_guard_cfg",config))
    dev.guard()
    initial = dev.wait(('confirm',), 3)
    ids = roster(initial[1], support,dev.own_only)
    target = _resolve(slots, locked, support, ids,switch=switch)
    swaps,changes=position_plan(ids,target,dev.mutable,support)
    for i,(src,dst) in enumerate(swaps,1):
        log(f'调位计划 {i}/{len(swaps)} · 将「{slots[dst-1]["name"]}」从第 {src} 位调到第 {dst} 位。')
    if apply:
        for _,sid in changes:faces(sid)
        if swaps:
            initial,ids=dev.reorder(initial,ids,swaps)
    log(f'已核对本段固定位置，保留第 {support} 位助战，正在核对自有礼装。' if dev.own_only
        else f'已核对 BBC 固定位置及第 {support} 位助战，正在核对礼装。')
    def check_grand(seen,actual):
        for n,s in enumerate(slots,1):
            if n==support or actual[n-1]!=target[n-1]:continue
            require(not s['grand'] or n in seen,
                    f"第 {n} 位「{s['name']}」计划有报酬提升礼装，但游戏未识别到冠位框。请核对该从者的冠位资格和关卡限制。")
    if any(s['grand'] for s in slots if s['id']):check_grand(_crowns(initial[1]),ids)
    for n,s in enumerate(slots,1):
        if s['ce'] in PLACEHOLDERS:log(f"第 {n} 位「{s['ce']}」仅保留原礼装，请自行核对卡名和星级。")
    frame, current, crowns = read_cards(dev, initial, ids, slots)
    desired = desired_cards(slots, support, crowns)
    for slot, sid in changes:
        log(f"第 {slot} 位需换为 {slots[slot-1]['name']}（{sid}）。")
    for key, value in desired.items():
        if current.get(key) != value:
            log(f"{label(key)}  {current.get(key) or '无'} → {value or '无'}")
    same = ids == target and current == desired and not any(isinstance(v,Conflict) for v in current.values())
    if same:require_clear(current)
    if ids==target and not step.get('_forms_ok'):paladin.verify(frame[1],slots,ce.MAA)
    changed = bool(apply and swaps)
    require(not cancelled(), '已停止。')
    if not apply:
        for key,value in current.items():
            if isinstance(value,Conflict):log(f'{label(key)}存在冲突。只读检查未卸除，换队时将先卸下再补装。')
            if value is REMOVE:log(f'{label(key)}无法核验。只读检查未卸除，换队时将先卸下再按方案补装。')
    if apply and not same:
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
            check_grand(crowns,target)
            desired = desired_cards(slots, support, crowns)
        frame = equip_plan(dev,frame,current,desired,target,crowns,slots)
        frame, before_save, _ = read_editor(dev, frame, target, slots=slots)
        if not step.get('_forms_ok'):paladin.verify(frame[1],slots,ce.MAA)
        require_clear(before_save)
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
        require_clear(current)
        if current != desired:
            details = [f"{label(k)} 实际为「{current.get(k) or '无'}」，计划为「{desired.get(k) or '无'}」"
                       for k in sorted(current.keys() | desired.keys()) if current.get(k)!=desired.get(k)]
            raise RuntimeError('保存后礼装不符。'+'。'.join(details))
        same = changed = True
    require(not cancelled(), '已停止。')
    dev.guard()
    return dict(same=same, changed=changed, ids=ids, support=support, slots=slots,
                cards=current, target_ids=target, target_cards=desired, own_only=dev.own_only)
