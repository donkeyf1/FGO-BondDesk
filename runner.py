"""按导出的羁绊规划核验或调整确认页的队伍，不负责关卡导航与出击。"""
from copy import deepcopy
from formation import FormationIO, FormationTask, position_plan, resolve as _resolve
from formation_cards import (
    Conflict, Pending, PLACEHOLDERS, REMOVE, apply_equipment, desired_cards,
    keep_cards, label, require_clear, sequence,
)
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
from device import CENTERS, HOME, Device, faces, require, roster
from planlib import project

MLB = ' · 满破'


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


@lru_cache(maxsize=2)
def _equipment_keys(root):
    """自动换装仅用满破卡。共享系列限一个，普通低星卡在编成阶段按库存计数。"""
    data=(root/'catalog.js').read_text(encoding='utf-8-sig').split('=',1)[1].lstrip()
    cards=json.JSONDecoder().raw_decode(data)[0]['ces']
    shared={c['identity'] for c in cards if c.get('identity',c['id'])!=c['id']}
    keys={}
    for card in cards:
        name=card['name']+MLB
        family=card.get('identity',card['id'])
        if family in shared:
            keys[name]=family
        elif (card.get('rarity') or (5 if card.get('cost')==12 else 4))<5:
            keys[name]=None
    return keys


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
        locked[i] = lineup.roster_id(names[name])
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
        if found is None:
            expected=config.get(f'servant_{i}_name') or slots[i]['name']
            raise RuntimeError(f'规划中缺少 BBC 第 {i+1} 位固定从者「{expected}」，'
                               f'该位计划为「{slots[i]["name"]}」。请更换脚本或调整编成。')
        result[i] = found
        pool.remove(found)
    for i in range(6):
        if result[i] is None:
            result[i] = pool.pop(0)
    if step.get('_front_bonus'):
        require({s['id'] for s in step['slots'][:3]}=={s['id'] for s in result[:3]},
                '本次按前排加成计算，BBC 脚本会改变前后排成员。请在编成中锁定与脚本相同的前排后重新计算。')
    known = {n + MLB for n, _, _ in ce._gallery(ce.PLANNER, 119)}
    owned = {}
    for i, s in enumerate(result):
        for k in ('ce', 'grand'):
            value = s[k]
            if k=='ce' and value in PLACEHOLDERS and i!=index:continue
            if value:
                require(value in known, f'第 {i+1} 位礼装「{value}」缺少满破标记或识别模板。')
                if i != index:
                    key=_equipment_keys(ce.PLANNER).get(value,value)
                    if key is None:continue
                    if key in owned:
                        raise RuntimeError(f'自有礼装重复占用，{owned[key]}与{label((i+1,k))}不能同时使用「{value}」或其互斥版本。')
                    owned[key]=label((i+1,k))
    if selected is not None:
        lineup.bbc_changes(result,config,names)
    return result, locked, index + 1


def sync_names(step,config,slots=None):
    if step.get('_fixed') is None:return {}
    if slots is None:slots=targets(step,config)[0]
    return lineup.bbc_changes(slots,config,_names(ce.MAA))


def verify_positions(requested,actual,support):
    expected=next((i for i,s in enumerate(requested,1) if s.get('name')=='助战'),None)
    require(expected==support,f'自定义助战在第 {expected} 位，BBC 在第 {support} 位，请统一位置。')
    for i,(a,b) in enumerate(zip(requested,actual),1):
        if a.get('id')!=b.get('id'):
            raise RuntimeError(f'第 {i} 位指定「{a.get("name")}」，BBC 会调为「{b.get("name")}」。请更换脚本或调整自定义队伍。')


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
            if bundle.get('_strict_slots'):
                verify_positions(row['slots'],slots,support)
            binding=bundle.get('_bindings',{}).get(row['start'])
            prev=frozen.setdefault(binding,locked)
            for i,sid in locked.items():
                require(prev.get(i)==sid,f'第 {i+1} 位为固定站位，但规划中的从者发生变化，请锁定同一从者或取消固定。')
            if prev is locked:
                preview.append(dict(formation=binding[0] if binding else None,name=binding[1] if binding else '',
                                  digest=binding[2] if binding else '',auto=bool(binding and binding[0] in bundle.get('_auto_formations',())),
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


def match_scripts(bundle,cfg,first,last):
    """只在生成确认清单前选择。每个候选都按实际站位、补位、换人及本次各段核对。"""
    import scriptbank
    ids=bundle['_formation_ids']
    groups={}
    for step in bundle['steps']:
        if step['end']>=first and step['start']<=last:
            groups.setdefault(ids[step['start']],[]).append(step)
    automatic=set(bundle['_auto_formations'])
    single=len(set(ids.values()))==1
    pool=None
    choices={}
    bindings=bundle['_bindings'].copy()
    def check(rows,active):
        trial=dict(bundle,steps=rows,_bindings={})
        validate_range(trial,active,first,last)
        preview=trial['_preview'][0]
        return preview['support'],None if bundle.get('_auto_master') else preview['master']
    def describe(items):
        names='、'.join('「'+item[0][1]+'」' for item in items[:4])
        return names+(f'等 {len(items)} 份' if len(items)>4 else '')
    for idx,rows in groups.items():
        explicit=idx not in automatic
        start=rows[0]['start']
        failure=''
        if explicit or single:
            try:
                signature=check(rows,batchcfg.active(bundle,rows[0],cfg))
            except (ValueError,RuntimeError) as exc:
                failure=str(exc)
            else:
                choices[idx]=[(bindings.get(start),signature,True)]
                continue
        if pool is None:
            pool=list(scriptbank.candidates(cfg,_names(ce.MAA)))
        found=[]
        roster={s['id'] for s in rows[0]['slots'] if s['id']}
        for name,digest,active,needed in pool:
            if not roster.issuperset(needed.values()):continue
            try:
                signature=check(rows,active)
                exact=all(all(slots[n-1]['id']==sid for n,sid in needed.items())
                          for slots in (project(row,signature[0]) for row in rows))
            except (ValueError,RuntimeError,TypeError,KeyError,IndexError):
                continue
            found.append(((idx,name,digest),signature,exact))
        if not found or explicit:
            if not failure:
                try:check(rows,cfg)
                except (ValueError,RuntimeError) as exc:failure=str(exc)
                else:failure='当前标签页兼容，可明确选择「沿用第一标签页」。'
            hint=('可选 '+describe(found)+'。' if found else '没有匹配本次全部区间的已保存脚本。')
            raise RuntimeError(f'编队 {idx}。{failure}{hint}请在「按编队切换 BBC 脚本」中核对。')
        choices[idx]=found
    if not choices:return
    # 先消除助战位置或御主服跨段不一致的组合，再优先选择无需移动主力的组合。
    common=set.intersection(*({item[1] for item in candidates} for candidates in choices.values()))
    require(common,'编队间没有兼容的 BBC 脚本组合。请统一助战位置，开启自动切换御主服或分段执行。')
    scores={key:sum(any(sig==key and exact for _,sig,exact in values)
                    for values in choices.values()) for key in common}
    best=max(scores.values())
    for idx,values in choices.items():
        available=[item for item in values if scores.get(item[1])==best]
        exact={sig for _,sig,matched in available if matched}
        preferred=[item for item in available if item[2] or item[1] not in exact]
        if len(preferred)>1:
            raise RuntimeError(f'编队 {idx} 有多份兼容的 BBC 脚本，{describe(preferred)}。请在「按编队切换 BBC 脚本」中手动选择。')
        chosen=preferred[0][0]
        if chosen:
            for row in groups[idx]:bindings[row['start']]=chosen
    bundle['_bindings']=bindings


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


def _read_phases(groups, crowns, support, expected):
    """顺序为通常、牵绊、报酬。只从游戏实测画面定位槽位，丢帧时等待。"""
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


def _equip_crowns(dev,a):
    # 普通关卡也保留冠位卡框。只复用实际打开过通常列表的单栏布局。
    return set() if getattr(dev,'single_ce_quest',False) is True else _crowns(a)


def _single_ce_key(dev,ids,slots,crowns):
    """只记录栏位类型，不记礼装。关卡、助战位或自有冠位变化均须重新打开。"""
    quest=getattr(dev,'ds_quest',None)
    if (not isinstance(quest,dict) or not isinstance(quest.get('name'),str) or not quest['name'].strip()
            or getattr(dev,'batch_formation',False) is not True or not dev.own_only
            or not slots or len(slots)!=6 or len(ids)!=6 or any(s.get('grand') for s in slots)):
        return None
    marked=tuple((n,ids[n-1]) for n in sorted(crowns-{dev.support}))
    if not marked or any(not sid or slots[n-1].get('id')!=sid for n,sid in marked):return None
    try:route=json.dumps(quest,sort_keys=True,ensure_ascii=False)
    except (TypeError,ValueError):return None
    return route,dev.support,marked


def _single_ce_confirmed(dev,ids,slots,crowns):
    dev.single_ce_quest=True
    dev._single_ce_observed=_single_ce_key(dev,ids,slots,crowns)


def dialog_cards(dev,frame,ids,slots,crowns):
    """从确认页打开自有冠位礼装栏，读取两张可配礼装，取消后返回新帧。"""
    require(dev.own_only and frame[2]=='confirm' and dev.inspect_dialogs,'当前模式不能打开礼装栏。')
    support=dev.support
    require(roster(frame[1],support,True)==ids,'从者已变化，未打开礼装弹窗。')
    result={}
    for n in sorted(crowns-{support}):
        dev.log(f'第 {n} 位打开礼装栏，核对本关是通常列表还是冠位三栏。')
        dialog=dev.act(frame,(CENTERS[n-1],475),('dialog','ce'),delay=.85)
        if dialog[2]=='ce':
            frame=dev.act(dialog,(87,40),('confirm',),delay=1)
            require(not result and roster(frame[1],support,True)==ids and _crowns(frame[1])==crowns,
                    '普通礼装列表返回时队伍或栏位类型改变，未继续。')
            _single_ce_confirmed(dev,ids,slots,crowns)
            dev.log('当前副本的冠位从者仅开放通常礼装，已从列表返回，本次编队按单栏核对。')
            return read_cards(dev,frame,ids,slots)
        pair=ce.inspect_grand(dialog[1])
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
    crowns=_equip_crowns(dev,initial[1])
    checked=crowns-{support} if own_only else crowns
    require(own_only or not expected['grand'] or support in crowns, '规划指定了冠位助战，实际未识别到冠位标记。')
    history=[]
    fallback=own_only and initial[2]=='confirm' and getattr(dev,'inspect_dialogs',False) is True
    # 仅一位自有冠位时，实操直接查看三栏比等待轮显更快。只读、含助战核对
    # 和多个自有冠位仍从轮显读取，避免额外点击或依次打开多个弹窗。
    if fallback and len(checked)==1 and getattr(dev,'batch_formation',False) is True:
        require(not dev.cancelled(),'已停止。')
        require(vision._support(initial[1],ce.MAA)==support,'助战标记发生变化，请重新核验。')
        return dialog_cards(dev,initial,ids,slots,crowns)
    start=time.monotonic()
    deadline=start+(10 if fallback else 25)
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
        observed=_equip_crowns(dev,a)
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
            # 未安排第二栏时直接打开列表辨别栏数，不再空等完整轮显。
            # 冠位本仍由 dialog_cards 检查三栏，不能根据短暂静止推断是单栏。
            normal_only=not any(slot.get('grand') for slot in slots)
            if not markers and fallback and ((normal_only and samples>=2 and now-start>=.55)
                                              or (samples>=5 and now-start>=3.5)):
                return dialog_cards(dev,frame,ids,slots,crowns)
            if (own_only and getattr(dev,'inspect_dialogs',None) is False and not markers and samples>=8 and now-start>=7
                    and not any(s.get('grand') for s in slots)
                    and history[-1][0]-history[0][0]>=5
                    and all(cv2.absdiff(a[447:506,x+36:x+156],b[447:506,x+36:x+156]).mean()<3.5
                            for x in (ce._SLOTS[i-1] for i in checked) for _,(_,b,_),_ in history)):
                dev.log('只读检查未见轮显，本次只对比可见的通常礼装。实操时会打开礼装栏核实。')
                # 不缓存只读推断，也不允许用它执行操作。
                snap={(n,'ce'):_card(a,n,own=True) for n in range(1,7) if n!=support}
                require(None not in snap.values() and ids==roster(a,support,True),'无法核实当前可见的通常礼装。')
                return frame,keep_cards(snap,slots),set()
            snap=None
            groups=_phase_groups(history,checked) if now-last_attempt>1.2 else {}
            if len(groups)==2:
                last_attempt=now
                attempts+=1
                snap=_read_phases(groups,checked,support,expected)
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

def visible_warnings(image,support):
    return {n for n,x in enumerate(ce._SLOTS,1) if n!=support and ce._warning(image[435:520,x:x+188])}


def _grand_pair(dialog):
    pair=ce.inspect_grand(dialog[1])
    require(pair['dialog'],'冠位礼装弹窗已变化。')
    return {k:dialog_value(pair,dialog[1],k) for k in ('ce','grand')}


def _fit_columns(dev,dialog,n,ids,slots,visible,original,unread):
    """在同一个三栏弹窗内完成可独立调整的两栏。中间的牵绊栏始终不碰。"""
    expected=original.copy()
    steps=[]
    claimed=set()
    for k,old in original.items():
        wanted=slots[n-1][k]
        if type(old) is str and old==wanted:continue
        if wanted in PLACEHOLDERS or type(old) is not str:continue
        sources=[key for key,val in visible.items()
                 if wanted and val==wanted and key not in claimed and slots[key[0]-1][key[1]]!=wanted]
        moving=None
        if sources:
            if len(sources)!=1 or not components.has_ocr(ce.MAA):continue
            moving=transfer.parties(_names(ce.MAA),ids,sources[0],(n,k),dev.support)
            if not moving:continue
            claimed.add(sources[0])
        steps.append((k,old,wanted,moving))
    # 先改让出卡片的那一栏，再把释放的卡直接填到另一栏。
    if len(steps)==2 and steps[0][2] and steps[0][2]==steps[1][1]:
        first,second=steps
        steps=[second,first]
        if first[1] and second[2]==first[1]:
            # 两栏互换时先腾空一栏。原本为空时直接让位即可。
            steps=[(first[0],first[1],'',None),second,(first[0],'',first[2],first[3])]
    for k,old,wanted,moving in steps:
        require(not dev.cancelled(),'已停止。')
        dev.log(f'{label((n,k))}  {old or "无"} → {wanted or "无"}'+('，直接转移。' if moving else '。'))
        page=dev.act(dialog,(390 if k=='ce' else 890,306),('ce' if k=='ce' else 'reward',))
        if moving:
            dialog,moved=transfer_selection(dev,page,old,wanted,True,moving,keep_panel=True)
            if not moved:break
        elif wanted and unread:
            # 其他尚未打开的冠位可能持有目标卡。先在列表区分可用卡与占用卡。
            # 已配好的栏位不在允许的转移来源内。
            page,h=find_card(dev,page,old,wanted,allow_occupied=True)
            if h.get('equipped'):
                parties=[transfer.parties(_names(ce.MAA),ids,(src,'ce'),(n,k),dev.support)
                         for src in unread]
                if not all(parties) or not components.has_ocr(ce.MAA):
                    dialog=dev.act(page,(87,40),('dialog',))
                    break
                origins=tuple(name for src,_ in parties for name in (src if isinstance(src,tuple) else (src,)))
                dialog,moved=transfer_selection(dev,page,old,wanted,True,(origins,parties[0][1]),
                                                keep_panel=True,occupied=h)
                if not moved:break
            else:
                page=dev.act(page,(h['x'],h['y']),(page[2],),card=(wanted,'available'))
                dialog=confirm_selection(dev,page,h,wanted,True)
        else:
            dialog=choose_card(dev,page,old,wanted,True)
        require(dialog[2]=='dialog' and ce._grand_dialog(dialog[1]),'未回到冠位礼装栏。')
        expected[k]=wanted
    if expected==original:
        if all(type(v) is str and v==slots[n-1][k] for k,v in original.items()):
            dev.log(f'第 {n} 位冠位两栏已符合方案，跳过调整。')
        return dialog,original,False
    actual=_grand_pair(dialog)
    if actual!=expected:
        dev.guard()
        dialog=dev.wait(('dialog',),2)
        actual=_grand_pair(dialog)
    require(actual==expected,'冠位弹窗内调整结果与预期不同，未提交这次修改。')
    dev.log(f'第 {n} 位冠位两栏调整完毕，已在弹窗内一次核对。')
    return dialog,actual,True


def fit_grand(dev,frame,ids,slots):
    """从者到位后首次访问冠位。只在这一段内保存同一从者已确认的两栏。"""
    support=dev.support
    crowns=_equip_crowns(dev,frame[1])
    own=crowns-{support}
    if not own:
        return read_editor(dev,frame,ids,slots=slots,observed_ids=ids)
    key=_single_ce_key(dev,ids,slots,crowns)
    if (key is not None and key==getattr(dev,'_single_ce_hint',None)
            and frame[2] in HOME and vision._support(frame[1],ce.MAA)==support
            and not _bond_phase(frame[1],own)):
        _single_ce_confirmed(dev,ids,slots,crowns)
        dev.log('本次同关卡、同冠位从者已核实为单栏，直接读取当前通常礼装。')
        return read_editor(dev,frame,ids,slots=slots,observed_ids=ids)
    result={}
    for n in sorted(own):
        require(frame[2] in HOME and vision._support(frame[1],ce.MAA)==support,'助战位置变动。')
        visible={(i,'ce'):_card(frame[1],i,own=True) for i in range(1,7) if i not in crowns and i!=support}
        dev.log(f'第 {n} 位打开冠位礼装栏，按需调整。')
        dialog=dev.act(frame,(CENTERS[n-1],475),('dialog','ce'))
        if dialog[2]=='ce':
            require(not result,'冠位栏位类型发生变化。')
            frame=dev.act(dialog,(87,40),(frame[2],))
            require(roster(frame[1],support,True)==ids,'普通礼装列表返回时从者已变化。')
            _single_ce_confirmed(dev,ids,slots,crowns)
            if _crowns(frame[1])!=crowns:dev._single_ce_observed=None
            return read_editor(dev,frame,ids,slots=slots,observed_ids=ids)
        pair=_grand_pair(dialog)
        changed=False
        if all(type(v) is str for v in visible.values()):
            dialog,pair,changed=_fit_columns(dev,dialog,n,ids,slots,visible,pair,[s for s in own if s>n])
        out=HOME if changed else (frame[2],)
        frame=dev.act(dialog,(839 if changed else 439,561),out)
        require(_equip_crowns(dev,frame[1])==crowns and vision._support(frame[1],ce.MAA)==support,
                '冠位或助战已变化。')
        if changed:dev.grand_changed=True
        result.update({(n,k):v for k,v in pair.items()})
        if all(type(v) is str and v==slots[n-1][k] for k,v in pair.items()):
            dev.fitted_grand[n]=(ids[n-1],pair)
    for i in range(1,7):
        if i!=support and i not in crowns:result[i,'ce']=_card(frame[1],i,own=True)
    return frame,keep_cards(result,slots),crowns


def read_editor(dev, frame, ids, prior=None, previous_ids=None, *, slots=None, observed_ids=None):
    """编制页只展示通常礼装。本次已在弹窗核对的冠位不再重复打开。"""
    # 调用方刚从这一帧读过的阵容。仅复用本帧结果，打开任何弹窗后都要重新识别。
    if observed_ids is not None:
        require(observed_ids == ids, '编制页从者与目标不符。')
    if frame[2]=='confirm' and slots is not None:
        return read_cards(dev,frame,ids,slots)
    require(frame[2] == 'edit', '无法在队伍编制页确认从者。')
    crowns = _equip_crowns(dev,frame[1])
    # 换人后只取当前可见的礼装用于排程。转移回退带有 None 标记，仍要复读阵容。
    planning = (getattr(dev,'batch_formation',False) is True and prior is not None
                and previous_ids is not None and None not in previous_ids and not (crowns-{dev.support}))
    if observed_ids is None and not planning:
        require(roster(frame[1], dev.support,dev.own_only) == ids, '无法在队伍编制页确认从者。')
    warned=visible_warnings(frame[1],dev.support)
    current = {}
    fitted=getattr(dev,'fitted_grand',None)
    for n in range(1, 7):
        if n == dev.support:
            continue
        if n not in crowns:
            current[n, 'ce'] = _card(frame[1], n, own=True)
        elif (isinstance(fitted,dict) and n in fitted and fitted[n][0]==ids[n-1]
              and getattr(dev,'batch_formation',False) is True and prior is None):
            current.update({(n,k):v for k,v in fitted[n][1].items()})
        elif (prior and previous_ids and ids[n-1] == previous_ids[n-1]
              and (n, 'grand') in prior and _card(frame[1], n) == prior[n, 'ce']
              and n not in warned):
            current[n, 'ce'] = prior[n, 'ce']
            current[n, 'grand'] = prior[n, 'grand']
        else:
            dialog = dev.act(frame, (CENTERS[n-1], 475), ('dialog','ce'), delay=1)
            if dialog[2]=='ce':
                # 原阵容没有自有冠位时，可能直到换人后才首次打开冠位从者的礼装。
                frame=dev.act(dialog,(87,40),HOME,delay=1)
                require(not any(k=='grand' for _,k in current) and
                        roster(frame[1],dev.support,dev.own_only)==ids and _crowns(frame[1])==crowns,
                        '返回后队伍或礼装栏位类型改变，未继续。')
                _single_ce_confirmed(dev,ids,slots,crowns)
                dev.log('换入冠位从者后确认本关仅开放通常礼装，按单栏复核。')
                return read_editor(dev,frame,ids,slots=slots)
            pair = ce.inspect_grand(dialog[1])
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
    # 转移动画的光效可能盖住邻位满破标记。仅在无法读取通常栏时重取一帧，
    # 不重新打开冠位弹窗，不依赖旧站位，也不把一次动画当作需要卸除的礼装。
    obscured=[n for (n,k),v in current.items() if k=='ce' and n not in crowns and v is REMOVE]
    if obscured and getattr(dev,'batch_formation',False) is True:
        require(not dev.cancelled(),'已停止。')
        dev.guard()
        newer=dev.snap()
        require(newer[2]=='edit' and roster(newer[1],dev.support,dev.own_only)==ids
                and _equip_crowns(dev,newer[1])==crowns,'礼装复读期间队伍发生变化，未继续。')
        frame=newer
        warned.update(visible_warnings(frame[1],dev.support))
        for n in obscured:
            current[n,'ce']=_card(frame[1],n,own=True)
            if current[n,'ce'] is not REMOVE:dev.log(f'第 {n} 位通常礼装遮挡已消失。')
    # 复核每个冠位后保留前面帧出现过的警告，避免闪烁令同一冲突漏拆。
    for n in sorted(warned):
        v=current[n,'ce']
        if v and isinstance(v,str):
            current[n,'ce']=Conflict(v)
            if n not in crowns or not isinstance(v,Conflict):
                dev.log(f'第 {n} 位通常礼装有感叹号，保存前将重新检查。')
    return frame, keep_cards(current,slots), crowns


def check_preview(page,before):
    if isinstance(before,ce.ExistingCard):
        require(before.matches_preview(page[1]),'图库外原礼装与列表预览不符，未操作。')
    else:
        previous=ce.preview_ce(page[1])
        expected=before.removesuffix(MLB)
        require((previous.get('recognized') and previous.get('name')==expected) or
                (expected and (not previous.get('recognized') or expected.startswith('英灵肖像')) and _preview_title(page[1],expected)),
                '礼装列表当前预览已变化，已停止。')


def _ce_thumb(a):
    # The CE scrollbar starts below the preview. The servant-page detector also
    # includes the white preview panel, which can obscure the real thumb.
    import numpy as np
    rows=np.flatnonzero(a[360:710,1236:1243].min(axis=2).mean(axis=1)>160)
    if not len(rows):return None
    bands=[t for t in np.split(rows,np.flatnonzero(np.diff(rows)>2)+1) if len(t)>=8]
    if len(bands)!=1:return None
    return int(bands[0][0])+360,int(bands[0][-1])+360


def _ce_moved(a,b):
    # Use the cards, not the animated "new" label, as the main motion signal.
    old,new=_ce_thumb(a),_ce_thumb(b)
    if old and new and abs(new[0]-old[0])>=3:return True
    delta=cv2.absdiff(a[388:695,96:1206],b[388:695,96:1206])
    return float((delta.max(axis=2)>40).mean())>.048


def _scan_cards(dev,page,match,label):
    """Scan both directions from the visible rows, including a clipped last row."""
    import cardlayout
    kind=page[2]
    require(kind in ('ce','reward') and ce._list_page(page[1]),'礼装列表已变化，未翻页。')
    hit=match(page)
    if hit:return page,hit
    if not cardlayout.size(page[1]):return page,None
    thumb=_ce_thumb(page[1])
    # When the thumb is absent, probe forward even on an apparently single page.
    # A failed gesture gets a second try. Always scan the new rows before stopping.
    directions=(433,588) if thumb and thumb[0]>377 else (588,433)
    start_thumb=thumb
    flips=0
    for turn,y in enumerate(directions):
        still=0
        way='向后' if y==588 else '向前'
        for _ in range(48):
            if dev.cancelled() is True:raise RuntimeError('已请求暂停。')
            old=page
            page=dev.act(page,(598,y),(kind,),drag=True,delay=.74)
            require(page[2]==kind and ce._list_page(page[1]),'礼装翻页期间界面发生变化，未选卡。')
            flips+=1
            hit=match(page)
            moved=_ce_moved(old[1],page[1])
            thumb=_ce_thumb(page[1])
            still=0 if moved else still+1
            dev.log(f'{label} · 礼装列表{way}滑动第 {flips} 次，滑块 {thumb or "未读到"}，'
                    +('已定位。' if hit else '卡面已更新。' if moved else '卡面未移动。'))
            if hit:return page,hit
            if still>=2:break
            if moved and thumb and ((y==588 and thumb[1]>=698) or (y==433 and thumb[0]<=373)):
                # One more swipe at a reported edge protects against a partial row.
                still=1
        # If we started at the top and scanned downwards we have covered both ends.
        # With no reliable thumb, search the other direction too.
        if not turn and y==588 and start_thumb and start_thumb[0]<=377 and flips>2:
            break
    return page,None


def find_card(dev,page,before,after,*,moving=False,verified=None,allow_occupied=False):
    name=after or before
    mode='transfer' if moving else 'available' if after else 'current'
    preview=verified
    started=time.perf_counter()
    scans=0
    match_seconds=0.
    batch=getattr(dev,'batch_formation',False) is True and bool(after)
    if batch and allow_occupied and not moving:mode='available_or_transfer'
    def check_page(p):
        nonlocal preview,scans,match_seconds
        if not batch:
            patch=p[1][180:347,76:1040]
            if preview is None or not (patch==preview).all():
                check_preview(p,before)
                preview=patch.copy()
        tick=time.perf_counter()
        hit=ce.first_choice(p[1],name,mode)
        match_seconds+=time.perf_counter()-tick
        scans+=1
        return hit
    def report(hit):
        if not hit:
            result='未命中'
        else:
            state='卸除' if not after else '占用' if hit.get('equipped') else '可用'
            score=f'，匹配分 {hit["score"]:.3f}' if hit.get('score') is not None else ''
            result=f'{state} ({hit["x"]}, {ce.click_y(hit,not after)}){score}'
        dev.log(f'礼装查找 · {result}，扫描 {scans} 次，匹配 {match_seconds*1000:.0f} 毫秒，'
                f'含筛选和滑动共 {time.perf_counter()-started:.2f} 秒。')
    if isinstance(name,ce.ExistingCard):
        page,hit=_scan_cards(dev,page,check_page,'查找原礼装')
        report(hit)
        if hit:return page,hit
        raise RuntimeError('未找到与原卡面一致且带「卸除」的满破礼装。请手动卸下此栏后再试。')
    if not after:
        hit=check_page(page)
        if hit:
            report(hit)
            return page,hit
    page=filters.equips(dev,page)
    label='转移礼装' if moving else '选择礼装' if after else '卸除礼装'
    page,hit=_scan_cards(dev,page,check_page,label)
    if not hit and after and not dev.cancelled():
        retry=filters.recheck_inherited(dev,page)
        if retry is not None:
            page,hit=_scan_cards(dev,retry,check_page,label)
    report(hit)
    if hit or moving:return page,hit
    raise RuntimeError(f'筛选并翻页后未找到可选的「{name}」。请检查持有、满破、装备占用和关卡限制。')


def remove_original(dev,page,crowned):
    # 不依赖原卡名、满破或目标模板。当前栏和列表类型由上层核对。
    raw,a,kind=page
    require(kind in ('ce','reward') and ce._list_page(a),'未打开指定的礼装列表。')
    def locate(p):
        require((cv2.absdiff(a[181:347,76:1030],p[1][181:347,76:1030]).max(2)>40).mean()<.036,
                '卸除前原礼装预览变化，已中止。')
        return ce.remove_button(p[1])
    hit=ce.remove_button(a)
    if hit is None:
        page,hit=_scan_cards(dev,page,locate,'查找卸除按钮')
    if hit is None and filters.button(page[1],kind) is True:
        dev.log('筛选列表内未找到原礼装，临时清除筛选查找「卸除」，下次选卡时恢复牵绊筛选。')
        menu=filters.Menu(dev,page)
        require(menu.active,'礼装筛选已改变，停止卸除。')
        menu.tap((222,635))
        page=menu.apply(False,filters.dialog)
        filters.forget_equips(dev)
        page,hit=_scan_cards(dev,page,locate,'查找卸除按钮')
    require(hit is not None,'无法唯一确认当前礼装的「卸除」按钮。请检查筛选或遮挡，未点击其他卡片。')
    point=(hit['x'],ce.click_y(hit,True))
    changed=dev.act(page,point,(kind,),card=('', 'remove'))
    preview=ce.preview_ce(changed[1])
    require(preview.get('recognized') and preview.get('empty') is True
            and ce.remove_button(changed[1]) is None,'未确认卸除后的预览为空，未点击礼装决定。')
    return dev.act(changed,(1129,302),('dialog',) if crowned else HOME,delay=1.18)


def choose_card(dev,page,before,after,crowned):
    raw,_,kind=page
    require(kind in ('ce','reward'),'礼装列表未打开。')
    if before is REMOVE or isinstance(before,ce.ExistingCard) or (isinstance(before,Conflict) and not after):
        require(after=='','须先卸下原礼装再补装。')
        return remove_original(dev,page,crowned)
    verified=None
    if getattr(dev,'batch_formation',False) is not True or not after:
        check_preview(page,before)
        verified=page[1][180:347,76:1040].copy()
    page,h=find_card(dev,page,before,after,verified=verified)
    point=(h['x'],ce.click_y(h,not after))
    page=dev.act(page,point,(kind,),card=(after or before,'available' if after else 'current'))
    return confirm_selection(dev,page,h,after,crowned)


def _preview_title(frame,expected):
    if not expected or not ce._list_page(frame):return False
    import lantern
    words=lantern.read(frame,[[279,183,889,232],[282,190,785,227]])
    if expected.startswith('英灵肖像'):
        # 同系列均为 +50，必须比对人物全名。忽略全半角、空格和分隔符。
        import unicodedata,re
        def key(s):return re.sub(r'[\s:·・•]','',unicodedata.normalize('NFKC',s))
        if len(key(expected))<=4:return False
        if not any(score>=.90 and key(text)==key(expected) for text,score in words):return False
        wide=lantern.read(frame,[[275,180,915,234]])
        return bool(wide and wide[0][1]>=.90 and key(wide[0][0])==key(expected))
    return len(words)==2 and all(score>=.90 and text.strip()==expected for text,score in words)


def confirm_selection(dev,page,h,after,crowned,*,retry=True):
    import diagnostics
    expected=after.removesuffix(MLB)
    if getattr(dev,'batch_formation',False) is True and after:
        # 可用卡或转移卡已经由 act 在稳定列表上按满破条件定位。保留决定按钮
        # 和列表页检查，装上后统一读编制页，不再重复扫描选中网格和标题。
        require(page[2] in ('ce','reward') and ce._list_page(page[1]), '礼装列表已变化，未点击礼装决定。')
        require(h.get('name')==expected and h.get('mlb') is True and not h.get('current'),
                '礼装目标或满破条件不符，未点击礼装决定。')
        diagnostics.detail('preview',step=1,x=h.get('x'),y=h.get('y'),mlb=True,score=h.get('score'),
                           expected=int(h['id']) if str(h.get('id')).isdigit() else None)
        return dev.act(page,(1129,302),('dialog',) if crowned else HOME,delay=1.18)
    preview=ce.preview_ce(page[1])
    match=preview.get('recognized') and preview.get('name')==expected
    ocr=False
    portrait=expected.startswith('英灵肖像') and h.get('name')==expected
    if not match and after and h.get('mlb') is True and (not preview.get('recognized') or portrait):
        ocr=_preview_title(page[1],expected)
    diagnostics.detail('preview',expected=int(h.get('id') or 0) if str(h.get('id')).isdigit() else None,
                       actual=int(preview['id']) if str(preview.get('id')).isdigit() else None,
                       x=h.get('x'),y=h.get('y'),score=preview.get('score'),mlb=h.get('mlb'),matched=bool(match),ocr=ocr)
    def reread():
        import ds_recovery as ds
        if not retry or not after or not isinstance(getattr(dev,'ds_quest',None),dict):return None
        if not ds.fallback(dev,page[1],'礼装预览',cause=f'礼装预览不匹配，目标 {expected}，预览 {preview.get("name") or "未识别"}'):return None
        updated=dev.snap()
        if updated[2]!=page[2] or not ce._list_page(updated[1]):return None
        return updated
    if not (match or ocr) and (updated:=reread()):
        return confirm_selection(dev,updated,h,after,crowned,retry=False)
    require(match or ocr,'新礼装预览不匹配，未点击礼装决定。'+(f' 目标 {expected}，预览 {preview.get("name") or "未识别"}。' if portrait else ''))
    if after:
        current=[t for t in ce.find_ce(page[1],after) if t['current']]
        verified=any(t['id']==h['id'] for t in current)
        if not current and h.get('name')==expected and h.get('mlb') is True and not h.get('current'):
            # 选中后的“卸除”会遮住卡面。沿用点击前的网格，复核同一格的唯一按钮和完整卡名。
            marker=ce.remove_button(page[1],medium='remove_y' in h)
            if marker and abs(marker['x']-h['x'])<=6 and abs(ce.click_y(marker,True)-ce.click_y(h,True))<=8:
                verified=ocr or _preview_title(page[1],expected)
                if verified:dev.log('礼装已按点击前的满破标记、完整卡名及同格卸除按钮复核。')
        diagnostics.detail('preview',step=2,current=len(current),matched=bool(verified),mlb=h.get('mlb'))
        if not verified and (updated:=reread()):
            return confirm_selection(dev,updated,h,after,crowned,retry=False)
        require(verified,'未能核实选中的满破礼装。')
        if ocr and current:dev.log('礼装横幅未识别，已用完整标题复核。')
    return dev.act(page,(1129,302),('dialog',) if crowned else HOME,delay=1.18)

def change_card(dev,frame,key,before,after,ids,crowns,*,moving=None):
    slot,k=key
    crowned=slot in crowns
    require(slot in range(1,7) and slot!=dev.support and (k=='ce' or (k=='grand' and crowned)), "不可改动助战或不存在的冠位槽。")
    batch=getattr(dev,'batch_formation',False) is True
    require(frame[2] in HOME, '不在队伍页，未修改礼装。')
    if batch:
        require(vision._support(frame[1],ce.MAA)==dev.support, '助战标记已变化，未修改礼装。')
    else:
        require(roster(frame[1],dev.support,dev.own_only)==ids,'当前队伍有变，停止修改。')
    require(_equip_crowns(dev,frame[1])==crowns,'冠位栏位有变，停止修改。')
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
        if batch and after:
            require(ce._grand_dialog(dialog[1]),'未能识别冠位礼装弹窗。')
        else:
            old=ce.inspect_grand(dialog[1])
            require(old['dialog'],'未能识别冠位礼装弹窗。')
            actual=dialog_value(old,dialog[1],k)
            if actual=='' and not after:
                return dev.act(dialog,(839,561),HOME,delay=1)
            require(actual==before or (before is REMOVE and actual!='') or (isinstance(before,Conflict) and actual is REMOVE and not after),'冠位槽与轮显核验不一致。')
        page=dev.act(dialog,(890 if k=='grand' else 390,306),
                     ('reward',) if k=='grand' else ('ce',),delay=1.35)
    else:
        if not batch or not after:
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
        if batch and after:
            require(ce._grand_dialog(nxt[1]),'冠位礼装弹窗已变化。')
        else:
            updated=ce.inspect_grand(nxt[1])
            other='ce' if k=='grand' else 'grand'
            require(updated['dialog'] and read_card(updated[k])==after and
                    dialog_value(updated,nxt[1],other)==dialog_value(old,dialog[1],other),'冠位礼装复核失败，已停在选择框。')
        nxt=dev.act(nxt,(839,561),HOME,delay=1)
    elif not batch or not after:
        require(read_card(ce.inspect_ce(nxt[1],slot))==after,'通常礼装未生效，请在编制页复核。')
    return (nxt,True) if moving else nxt


def transfer_selection(dev,page,before,after,crowned,moving,*,keep_panel=False,occupied=None):
    kind=page[2]
    # 多冠位分支刚从同一页找到唯一占用卡。act 仍以新帧定位，转移弹窗仍核实双方。
    h=occupied
    if h is None:
        page,h=find_card(dev,page,before,after,moving=True)
    if h:
        page=dev.act(page,(h['x'],h['y']),('transfer',kind),card=(after,'transfer'),delay=1.12)
        if page[2]=='transfer':
            if transfer.matches(page[1],moving,dev.log):
                page=dev.act(page,(839,563),(kind,),delay=1)
                return confirm_selection(dev,page,h,after,crowned),True
            import diagnostics
            diagnostics.incident('礼装转移核对失败，准备取消',page[1])
            dev.log('未能确认直接转移，点「否」返回。核对原编队后将尝试卸下再装。')
            page=dev.act(page,(439,563),(kind,),delay=1)
    check_preview(page,before)
    returned=dev.act(page,(87,40),('dialog',*HOME) if crowned else HOME,delay=1)
    if keep_panel:
        require(returned[2]=='dialog','转移返回时未定位到冠位栏。')
    elif crowned and returned[2]=='dialog':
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


def equip_plan(dev, frame, current, desired, ids, crowns, slots):
    """绑定当前运行的图库与操作接口，保留礼装执行入口。"""
    return apply_equipment(dev, frame, current, desired, ids, crowns, slots,
                           change_card=change_card, reread=reread, source_card=_card,
                           names=lambda: _names(ce.MAA), has_ocr=lambda: components.has_ocr(ce.MAA))


def prepare(step, config, log, cancelled, apply=True, *, session_device=None):
    """核验或修改队伍。返回最终观察结果；存疑、脚本冲突或中止时抛出中文异常。"""
    require(type(apply) is bool and isinstance(config, dict), '换队参数无效。')
    # 上一段记录只借用一次。校验失败、取消、复原、新任务均不能沿用。
    session=step.get('_ce_session')
    previous=session.pop('single_ce',None) if isinstance(session,dict) else None
    require(not cancelled(), '已停止。')
    slots, locked, support = targets(step, config)
    if step.get('_strict_slots'):
        verify_positions(step['slots'],slots,support)
    # 实机测试器复用已绑定同一实例的设备，保留它的只读限制和取消信号。
    dev = session_device if session_device is not None else Device(log, cancelled)
    dev.ds_quest=step.get('_ds_quest') if apply else None
    dev.ce_session=step.get('_ce_session',{})
    dev.inspect_dialogs=apply
    dev.fitted_grand={}
    dev.grand_changed=False
    dev.single_ce_quest=False
    dev._single_ce_hint=previous if apply else None
    dev._single_ce_observed=None
    dev.support = support
    dev.own_only = step.get('_own_only') is True
    switch=step.get('_switch') is True
    dev.mutable = tuple(i+1 for i in range(6) if i+1!=support and (switch or i not in locked))
    dev.expected = deepcopy(step.get("_guard_cfg",config))
    io = FormationIO(
        roster=roster, faces=faces, crowns=_crowns, read_cards=read_cards,
        read_editor=read_editor, equip_plan=equip_plan,
        fit_grand=fit_grand,
        verify_form=None if step.get('_forms_ok') else lambda image, slots: paladin.verify(image, slots, ce.MAA),
    )
    task = FormationTask(dev, slots, io, log, cancelled)
    result=task.run(locked, switch=switch, apply=apply)
    if (isinstance(session,dict) and apply and dev._single_ce_observed is not None
            and result['same'] and not cancelled()):
        session['single_ce']=dev._single_ce_observed
    return result
