"""玩家选定的站位是游戏中的 1–6 号。BBC 内部索引和从者 ID 分开处理。"""
import re
from collections import defaultdict


def normalize(value):
    if value is None:return None
    if (type(value) is not list or len(value)>6 or
            any(type(n) is not int or not 1<=n<=6 for n in value) or len(set(value))!=len(value)):
        raise ValueError('固定站位应为互不重复的 1 至 6 号位置。')
    return sorted(value)


def _error(where):
    raise RuntimeError(f'无法核实 BBC 的{where}。请检查脚本或先使用默认固定站位。')


def references(cfg):
    """读取真实动作。usedServant 中的前三位可能只是 BBC 在开战时自动补入。"""
    refs=defaultdict(set)
    # 位置以开场编队为准。战斗指令使用当前站位，条件分支合流时保留所有可能的来源。
    origins={n:{n} for n in range(1,7)}
    def check(n,reason):
        if type(n) is not int or n not in origins:_error(reason)
    def need(n,reason):
        check(n,reason)
        for start in origins[n]:refs[start].add(reason)
    def merge(before):
        for n in origins:origins[n]=origins[n]|before[n]
    def swap(a,b):
        check(a,'换人')
        check(b,'换人')
        if a==b:_error('换人')
        # 御主换人按前后排区分，支持先点替补。被换下本身不要求指定从者。
        if a>3>=b:a,b=b,a
        if (a<=3)==(b<=3):
            need(a,'换人')
        need(b,'换人')
        origins[a],origins[b]=origins[b],origins[a]
    def skills(rows):
        if type(rows) is not list:_error('技能顺序')
        conditional=[]
        for item in rows:
            seq=item if type(item) is list else [item]
            if not seq:_error('技能顺序')
            code=seq[0]
            # 条件块不假设任何分支一定会执行，完整扫描内部动作，保守保留前排。
            if code=='Start' and len(seq)==3 and type(seq[1]) is int and isinstance(seq[2],list):
                conditional.append(origins.copy())
                for n in (1,2,3):need(n,'条件技能')
                continue
            if seq==['End'] and conditional:
                merge(conditional.pop())
                continue
            if code==-2 and len(seq)==2 and type(seq[1]) is int and seq[1] in (1,2,3):
                for n in (1,2,3):need(n,'特殊技能')
                continue
            if type(code) is not int or code not in range(1,13):_error('条件技能或特殊指令')
            if code<=9:need((code-1)//3+1,'技能')
            if len(seq)==2:need(seq[1],'技能目标')
            elif len(seq)==3 and code>=10:
                swap(seq[1],seq[2])
            elif len(seq)!=1:_error('技能目标或换人')
        if conditional:_error('未闭合的条件指令')
    def cards(value):
        for row in value if type(value) is list else [value]:
            if type(row) is not dict or not all('card'+str(i) in row for i in (1,2,3)):_error('选卡策略')
            for k,v in row.items():
                if k in ('breakpoint','colorFirst'):continue
                if k not in ('card1','card2','card3') or type(v) is not dict or type(v.get('cards')) is not list:
                    _error('选卡策略')
                for card in v['cards']:
                    if type(card) is int:need(card,'选卡')
                    elif isinstance(card,str) and re.fullmatch('[1-6][BAQ]?',card):need(int(card[0]),'选卡')
                    else:_error('选卡目标')
    if cfg.get('specialKeys'):_error('特殊指令')
    saw_moves=False
    actions=[]
    for k,v in cfg.items():
        if not k.startswith('round'):continue
        if re.fullmatch(r'round\d+_turns',k):continue
        m=re.fullmatch(r'round([0-9]{1,4})_(?:turn([0-9]{1,4})_(skill|np|condition|strategy)|extra(Skill|Strategy))',k)
        if not m:
            if v:_error('自定义回合指令')
            continue
        kind=(m[3] or m[4]).lower()
        if m[3] in ('skill','np') and isinstance(v,list):saw_moves=True
        if v is None or v==[]:continue
        phase=('skill','np','condition','strategy').index(kind)
        actions.append(((int(m[1]),m[2] is None,int(m[2] or 0),phase),kind,v))
    # JSON 字段可能乱序。先按波次和回合处理技能，再解析当回合的宝具和选卡。
    for (_,extra,_,_),kind,v in sorted(actions,key=lambda action:action[0]):
        if kind=='skill':
            before=origins.copy() if extra else None
            skills(v)
            if extra:merge(before)
        elif kind=='np':
            if type(v) is not list:_error('宝具顺序')
            for caster in v:need(caster,'宝具')
        else:cards(v)
    used=cfg.get('usedServant') or []
    if type(used) not in (list,tuple):_error('出战角色')
    for idx in used:
        if type(idx) is not int or idx not in range(6):_error('出战角色')
        # usedServant 记录开场索引，不能再按换人后的站位转换一次。
        if idx>=3 or not saw_moves:refs[idx+1].add('操作序列')
    return dict(refs)


def fixed_slots(cfg,selected):
    """助战总是保留。发现未勾选的指令依赖时在任何换队之前拒绝。"""
    idx=cfg.get('assistIdx')
    if type(idx) is not int or idx not in range(6):_error('助战位置')
    if selected is None:
        return {i+1 for i in range(6) if i<3 or i==idx or cfg.get(f'servant_{i}_name')}
    fixed=set(normalize(selected))|{idx+1}
    for n,reasons in sorted(references(cfg).items()):
        if n not in fixed:
            raise RuntimeError(f'BBC 的{"、".join(sorted(reasons))}依赖第 {n} 位。请勾选固定该位，或改用不依赖它的脚本。')
        if not cfg.get(f'servant_{n-1}_name'):
            if n==idx+1:raise RuntimeError(f'第 {n} 位是助战，请先在 BBC 填写脚本所需的助战从者。')
            raise RuntimeError(f'BBC 脚本使用了第 {n} 位，请先在 BBC 填写该位从者。')
    return fixed


def roster_id(sn):
    # BBC 按技能形态拆分玛修，规划器与编队识别只有一个从者 ID。
    return '800100' if sn in ('800101','800102') else sn


def bbc_changes(slots,cfg,names):
    """只填需要同步的角色名。保留助战及本来为空的替补栏。"""
    result={}
    for i,s in enumerate(slots):
        key=f'servant_{i}_name'
        current=cfg.get(key)
        if i==cfg['assistIdx'] or (i>=3 and not current):continue
        sn=names.get(current)
        wanted=s['id']
        if wanted=='800100' and s.get('form')=='圣骑士':
            wanted='800102'
        elif current and roster_id(sn)==wanted:
            continue
        if current and sn==wanted:continue
        options=[name for name,sid in names.items() if sid==wanted]
        if len(options)!=1:
            raise RuntimeError(f'第 {i+1} 位「{s["name"]}」不能唯一对应 BBC 图库，请核对版本和角色。')
        result[key]=options[0]
    return result
