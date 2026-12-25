"""自有礼装转移。以实际队伍中的序号和实名为准。"""
import re
import unicodedata
import numpy as np
import cevision as ce


def candidate(current,desired,support,crowns):
    """优先转到空位或原礼装不再使用的位置。多个同名来源不猜测。"""
    def own(key):
        n,k=key
        return 1<=n<=6 and n!=support and (k=='ce' or (n in crowns and k=='grand'))
    if current.keys()!=desired.keys():return None
    choices=[]
    for dst,item in desired.items():
        if not own(dst) or not item or current[dst]==item:continue
        sources=[src for src,value in current.items() if value==item]
        if len(sources)!=1:continue
        src=sources[0]
        if not own(src) or src[0]==dst[0] or desired[src]==item:continue
        rank=(current[dst] in desired.values() if current[dst] else False,
              bool(current[dst]),src[1]=='grand')
        choices.append((rank,src,dst))
    return min(choices)[1:] if choices else None


def clean(name):
    return re.sub(r'[\s·・•‧]','',unicodedata.normalize('NFKC',name)).casefold()


def parties(names,ids,src,dst,support):
    result=[]
    for n,_ in (src,dst):
        if n==support or n not in range(1,7):return None
        sid=ids[n-1]
        same=[clean(k) for k,v in names.items() if v==sid]
        if len(same)!=1 or not same[0]:return None
        if any(clean(k)==same[0] and v!=sid for k,v in names.items()):return None
        result.append(same[0])
    if result[0]==result[1]:return None
    return tuple(result)


def matches(a,expected):
    """核对专用标题、转移方向和双方全名。别名或读数不稳时放弃直转。"""
    if not expected or not ce.transfer_dialog(a):return False
    import lantern
    boxes=[]
    for y in (134,211,276,341,406,471):
        white=a[y-18:y+18,226:1055].min(2)>211
        xx=np.flatnonzero(white.sum(0)>=3)
        if xx.size<4:return False
        boxes.append([int(xx[0])+219,y-18,int(xx[-1])+234,y+18])
    try:
        result=lantern.read(a,boxes)
        labels=['装备概念礼装的变更','现在装备中的从者',expected[0],
                '变更后装备的从者',expected[1],'是否进行所装备的概念礼装的变更']
        return len(result)==6 and all(
            score>=.86 and clean(text).rstrip('?')==clean(want)
            for (text,score),want in zip(result,labels))
    except (RuntimeError,TypeError,ValueError,IndexError):
        return False
