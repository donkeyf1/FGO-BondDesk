"""Read saved BBC strategies. The active connection and spending policy stay local."""
from copy import deepcopy
import hashlib
import json
import re

import deskcfg


# Also used by the in-memory adapter. Never copy device, refill, stop, friend
# request or restart settings out of the saved file.
FIELDS = (
    'assistIdx', 'assistMode', 'assistEquip', 'assistTags', 'onlyFriendAssist',
    'noGrandRefresh', 'afterTimesRefresh', 'skillsLevel', 'servantLevel',
    'NPlevel', 'fullEquip', 'master_equip', 'master_sex', 'usedServant',
    'allNotSkip', 'noChain', 'noSpeedupSkill', 'specialKeys',
) + tuple('servant_%d_name' % i for i in range(6))
ROUND = r'round[1-3]_(?:turns|turn[0-9]+_(?:skill|np|condition|strategy)|extraSkill|extraStrategy)'
LIMIT = 256 * 1024


def action(key):
    return key in FIELDS or re.fullmatch(ROUND, key) is not None


def ordinary_support(a, cfg):
    """只对普通助战列表内清晰可见的原条件生成临时配置，由 BBC 继续判断技能等条件。"""
    if not isinstance(cfg, dict) or cfg.get('assistMode') != '冠位助战':
        return cfg
    pos, equip = cfg.get('assistIdx'), cfg.get('assistEquip')
    if type(pos) is not int or pos not in range(6) or not isinstance(equip, list) or len(equip) != 3:
        return cfg
    servant = cfg.get(f'servant_{pos}_name')
    choices = equip[0] if isinstance(equip[0], list) else [equip[0]]
    if not servant or not choices or not all(isinstance(c, str) and c and len(c) <= 160
                                            and not re.search(r'[<>:"/\\|?*\x00-\x1f]', c) for c in choices):
        return cfg
    import cv2
    import numpy as np
    import lineup
    import navigation as nav
    import runner
    if not isinstance(a, np.ndarray) or a.shape != (720, 1280, 3) or a.dtype != np.uint8:
        return cfg
    try:
        if not nav.assist_page(a):
            return cfg
        sid = lineup.roster_id(runner._names(nav.ce.MAA).get(servant))
        if not sid:
            return cfg
        # 普通栏的「从者」在头像右侧。冠位栏在这里显示额外礼装，不能按普通本处理。
        label = nav.image(nav.CN / 'support/普通助战从者.png')
        def ordinary_row(x, y):
            return 170 <= y <= 635 and nav.search(a, (x+193, y+92, x+253, y+130), label)[0] >= .92

        rows = [(x, y) for score, x, y in nav.candidates(a, sid) if score >= .86
                and ordinary_row(x, y) and (ordinary_row(x, y-200) or ordinary_row(x, y+200))]
        if not rows:
            return cfg
        # 与 navigation.find_support 采用同一满破星标。卡图相同的未满破副本不能命中。
        star = np.float32([[24,224,224],[40,248,247],[75,255,253],[117,255,253],
                           [163,255,255],[170,255,255],[148,222,222],[123,185,185],
                           [127,189,184],[163,227,170],[197,219,158],[209,210,153]])
        for card in choices:
            tpl = nav.image(nav.BASE / 'lizhuang/满破' / (card + '.png'))
            for x, y in rows:
                score, left, top = nav.search(a, (x-8, y+119, x+167, y+183), tpl)
                if score < .88 or top+42 > a.shape[0]:
                    continue
                error = min(np.abs(a[top+v:top+v+12, left+u].astype(np.float32)-star).mean()
                            for u in range(137,143) for v in range(24,30))
                if error <= 17:
                    result = deepcopy(cfg)
                    result.update(assistMode='从者礼装', assistEquip=[card, None, None], noGrandRefresh=0)
                    return result
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, cv2.error):
        # 属于可选兼容判断。缺少模板时让 BBC 按原脚本处理。
        return cfg
    return cfg


def _folder():
    base = deskcfg.layout().bbc
    folder = base / 'settings'
    if (not base.is_absolute() or str(base).startswith('\\\\') or folder.is_symlink()
            or folder.is_junction() or not folder.is_dir() or folder.resolve().parent != base.resolve()):
        raise ValueError('没有找到本机 BBC 的 settings 文件夹，请先在 BBC 中保存战斗脚本。')
    return folder


def _name(name):
    # Reject absolute paths, alternate streams, shell aliases and 8.3 aliases.
    return (type(name) is str and len(name) <= 255 and not name.startswith('.')
            and name.casefold().endswith('.json') and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name))


def _file(path, expected=None):
    if (not _name(path.name) or path.is_symlink() or path.is_junction()
            or not path.is_file() or path.resolve().parent != path.parent.resolve()):
        raise ValueError('请选择 BBC 已保存的本机 JSON 脚本。')
    with path.open('rb') as stream:
        data = stream.read(LIMIT+1)
    if len(data) > LIMIT:
        raise ValueError('BBC 脚本过大，请重新保存。')
    digest = hashlib.sha256(data).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError('BBC 脚本已修改，请刷新脚本列表并重新确认对应的区间。')
    try:
        doc = json.loads(data.decode('utf-8-sig'))
    except (ValueError, RecursionError):
        raise ValueError('BBC 脚本格式错误，请在 BBC 中重新保存。') from None
    if (not isinstance(doc, dict) or doc.get('server') != 'CH'
            or type(doc.get('assistIdx')) is not int or doc['assistIdx'] not in range(6)
            or not any(re.fullmatch(r'round[1-3]_turn\d+_(?:skill|np)', k) for k in doc)):
        raise ValueError('需要带助战位置和操作序列的国服 BBC 战斗脚本。')
    return digest, doc


def match_requirements(cfg,names):
    """自动选脚本需要可验证的自有角色，不能只按助战或前排占位推断。"""
    import lineup
    support=cfg['assistIdx']+1
    if not cfg.get(f'servant_{support-1}_name'):return {}
    fixed=lineup.references(cfg)
    lineup.fixed_slots(cfg,sorted(fixed))
    needed={n:lineup.roster_id(names.get(cfg.get(f'servant_{n-1}_name'))) for n in fixed if n!=support}
    return needed if all(needed.values()) else {}


def matching_starts(doc,steps,names):
    """列表中的快速提示只按原站位，启动预检再用本次固定站位和完整脚本验证。"""
    from planlib import project
    cfg=_strategy(doc,{})
    support=cfg['assistIdx']+1
    needed=match_requirements(cfg,names)
    if not needed:return []
    hits=[]
    for step in steps:
        slots=project(step,support)
        if all(slots[n-1]['id']==sid for n,sid in needed.items()):
            hits.append(step['start'])
    return hits


def catalog(steps=None):
    """Names, fingerprints and matching stage numbers only. No paths, settings, or script text in the browser."""
    try:
        paths = sorted(_folder().iterdir(), key=lambda p: p.name.casefold())
    except (ValueError, OSError):
        return []
    files = []
    names=None
    if steps:
        import runner
        try:names=runner._names(deskcfg.layout())
        except (OSError,ValueError,KeyError,TypeError):pass
    for p in paths:
        if not _name(p.name):
            continue
        try:
            digest, doc = _file(p)
        except (ValueError, OSError):
            continue
        item=dict(name=p.name,digest=digest)
        if names:
            try:
                item['starts']=matching_starts(doc,steps,names)
                item['support']=doc['assistIdx']+1
            except (ValueError,RuntimeError,KeyError,TypeError,IndexError):
                item['starts']=[]
        files.append(item)
    return files


def _strategy(doc, base):
    if doc.get('specialKeys'):
        raise ValueError('含特殊指令的脚本请先在 BBC 中单独确认，不能自动切换。')
    if any(k.startswith('round') and not action(k) for k in doc):
        raise ValueError('包含未适配的 BBC 回合指令，请在 BBC 中检查操作序列。')
    for i in range(6):
        name = doc.get('servant_%d_name' % i)
        if name is not None and (type(name) is not str or len(name) > 160):
            raise ValueError('BBC 脚本的从者名称格式不正确。')
    for key, value in doc.items():
        if not key.startswith('round'):
            continue
        if key.endswith('_turns'):
            if type(value) is not int or not 0 <= value <= 100:
                raise ValueError('BBC 脚本回合数无效。')
        elif key.endswith(('_skill','_np','_extraSkill')) and not isinstance(value, list):
            raise ValueError('BBC 技能或宝具指令格式错误。')
    strategy = {k:v for k,v in doc.items() if action(k)}
    # Older saves use six skill levels and omit newer assistant options.
    # Supply neutral defaults rather than inheriting another script's filters.
    defaults = dict(usedServant=[], specialKeys=[], assistTags=[], noChain=0,
                    noSpeedupSkill=0, allNotSkip=0, noGrandRefresh=0,
                    afterTimesRefresh='', servantLevel=1, onlyFriendAssist=0,
                    NPlevel=1, fullEquip=1, master_sex=base.get('master_sex', 1))
    for key, val in defaults.items():
        if key in base:
            strategy.setdefault(key, val)
    for i in range(6):
        strategy.setdefault('servant_%d_name' % i, None)
    levels = strategy.get('skillsLevel')
    # BBC 3.96 PageFrame.reset() upgrades the obsolete single CE string.
    # Compute exactly the same three columns before comparing the live page.
    equip = strategy.get('assistEquip')
    if isinstance(base.get('assistEquip'), list) and not isinstance(equip, list):
        if equip is not None and not isinstance(equip, str):
            raise ValueError('BBC 助战礼装格式无效。')
        strategy['assistEquip'] = [equip or None, None, None]
    if isinstance(equip, list) and len(equip)!=3:
        raise ValueError('BBC 助战礼装栏数无效。')
    # BBC 3.96 的冠位首栏和第三栏是多选框。旧配置的 null 在 reset 后
    # 会变成 []，按界面回读格式传递。中间栏是单选，保留空值和已有条件。
    if strategy.get('assistMode')=='冠位助战' and isinstance(equip,list):
        strategy['assistEquip']=[[] if i in (0,2) and v is None else v for i,v in enumerate(equip)]
    if levels is not None:
        if not isinstance(levels, list) or len(levels) > 8:
            raise ValueError('BBC 助战技能等级格式无效。')
        if len(levels)==6 and len(base.get('skillsLevel') or [])==8:
            strategy['skillsLevel'] = levels + [0,0]
    return strategy


def load(name, digest, base_cfg):
    if not _name(name) or type(digest) is not str or not re.fullmatch('[a-f0-9]{64}',digest):
        raise ValueError('请选择列表中的 BBC 脚本。')
    if not isinstance(base_cfg, dict) or base_cfg.get('server') != 'CH':
        raise ValueError('BBC 当前标签页需为国服。')
    try:
        # Only use names the directory itself returned, including on Windows.
        path = next((p for p in _folder().iterdir() if p.name == name), None)
        if path is None:
            raise ValueError('已选的 BBC 脚本不存在，请刷新后重新选择。')
        _, doc = _file(path, digest)
    except OSError:
        raise ValueError('读取 BBC 脚本失败，请确认文件仍在 settings 目录中。') from None
    return _compose(doc,base_cfg)


def _compose(doc,base_cfg):
    result = deepcopy({k:v for k,v in base_cfg.items() if not action(k)})
    result.update(_strategy(doc, base_cfg))
    try:
        if len(json.dumps(result, allow_nan=False, separators=(',', ':'))) > 60000:
            raise ValueError
    except (RecursionError, ValueError):
        raise ValueError('BBC 脚本包含无效数据或超过联动接口容量。') from None
    return result


def candidates(base,names):
    """预检时每个文件最多读取一次。选中后仍由 load 重新核对原文件摘要。"""
    if base.get('server')!='CH':return
    try:
        paths=sorted(_folder().iterdir(),key=lambda p:p.name.casefold())
    except (ValueError,OSError):
        return
    for path in paths:
        if not _name(path.name):continue
        try:
            digest,doc=_file(path)
            cfg=_compose(doc,base)
            required=match_requirements(cfg,names)
            if required:yield path.name,digest,cfg,required
        except (ValueError,OSError,RuntimeError,TypeError,KeyError,IndexError,OverflowError):
            continue
