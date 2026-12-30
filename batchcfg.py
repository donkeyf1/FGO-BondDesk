"""本次确认有效的编队脚本映射。原方案、存档键和磁盘脚本不随切换改变。"""
import csv
import io
import re
import contextlib
import bridge
import lineup
from device import require


def associate(bundle,request):
    choices=request.get('scripts',[])
    require(type(choices) is list and len(choices)<=len(bundle['steps']),'编队脚本选择无效。')
    mapping={}
    for item in choices:
        require(type(item) is dict and type(item.get('formation')) is int and item['formation']>0 and
                item['formation'] not in mapping and isinstance(item.get('name'),str) and
                isinstance(item.get('digest'),str) and re.fullmatch('[0-9a-f]{64}',item['digest']),'所选脚本无效，请刷新列表。')
        mapping[item['formation']]=(item['name'],item['digest'])
    auto=request.get('autoSlots',False)
    allow=request.get('allowItems',False)
    require(type(auto) is bool and type(allow) is bool,'自动补位或出击道具设置无效。')
    require(type(request.get('frontBonus',False)) is bool,'前排加成开关无效。')
    bundle['_front_bonus']=request.get('frontBonus',False)
    bundle['_allow_items']=allow and request.get('mode')=='auto'
    require(type(request.get('autoMaster',False)) is bool,'御主服设置无效。')
    bundle['_auto_master']=request.get('autoMaster',False) and request.get('mode') in ('auto','team')
    bundle['_auto_slots']=auto and bundle.get('_fixed') is None
    bundle['_bindings']={}
    # 只有界面明确标为自动的编队可以另选脚本。显式沿用第一标签页也属于手选。
    automatic=request.get('autoFormations',[])
    require(type(automatic) is list and len(automatic)<=len(bundle['steps']) and
            all(type(idx) is int and idx>0 and idx not in mapping for idx in automatic)
            and len(set(automatic))==len(automatic),'请重新选择自动匹配的编队。')
    if not mapping and 'autoFormations' not in request:return
    ids={}
    for row in csv.DictReader(io.StringIO(bundle['csv'].lstrip('\ufeff'))):
        m=re.fullmatch(r'编队\s*([1-9]\d*)',row.get('编队',''))
        require(m,'无法读取编队编号，请重新计算方案。')
        start=int(row['起始局'])
        idx=int(m[1])
        require(ids.setdefault(start,idx)==idx,'同段的编队编号不一致。')
    require(mapping.keys()|set(automatic)<=set(ids.values()),'脚本与当前编队不符，请重新绑定。')
    if 'autoFormations' in request:
        require(set(ids)=={s['start'] for s in bundle['steps']},'编队编号与方案不一致，请重新计算。')
        bundle['_formation_ids']=ids
        bundle['_auto_formations']=automatic
    first=request.get('first',1)
    last=request.get('last',first) if request.get('mode')=='auto' else first
    require(type(first) is int and type(last) is int,'请选择合法的局号范围。')
    included={s['start'] for s in bundle['steps'] if s['start']<=last and s['end']>=first}
    bundle['_bindings']={start:(idx,*mapping[idx]) for start,idx in ids.items() if idx in mapping and start in included}


def active(bundle,row,base,cache=None):
    binding=bundle.get('_bindings',{}).get(row['start'])
    if binding is None:return base
    import scriptbank
    idx,name,digest=binding
    if cache is None:cache={}
    if binding not in cache:cache[binding]=scriptbank.load(name,digest,base)
    return cache[binding]


def options(bundle,row,cfg):
    selected=bundle.get('_fixed')
    if selected is None and bundle.get('_auto_slots'):
        selected=sorted(lineup.references(cfg))
    return dict(_fixed=selected,_strict_slots=bundle.get('_strict_slots',False),
                _front_bonus=bundle.get('_front_bonus',False),_switch=bool(bundle.get('_bindings')),
                _allow_items=bundle.get('_allow_items',False))


@contextlib.contextmanager
def temporary(dev,bundle,row,base):
    cfg=active(bundle,row,base)
    bind=bundle.get('_bindings',{}).get(row['start'])
    if not bind:
        yield base
        return
    dev.log(f'编队 {bind[0]} 正在应用已核对的 BBC 脚本。')
    with bridge.temporary_script(dev,base,cfg) as live:
        yield live
