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
    return re.sub(r'[\s·・•‧]','',unicodedata.normalize('NFKC',name)).casefold().replace('〔','[').replace('〕',']')


def parties(names,ids,src,dst,support):
    import lantern
    result=[]
    for n,_ in (src,dst):
        if n==support or n not in range(1,7):return None
        sid=ids[n-1]
        same=[clean(k) for k,v in names.items() if v==sid]
        if len(same)!=1 or not same[0]:return None
        if any(clean(k)==same[0] and v!=sid for k,v in names.items()):return None
        variants=lantern.stage_names(dict(id=sid,name=same[0]))
        allowed={same[0]}
        for name in variants:
            alias=clean(name)
            if not alias or any(clean(k)==alias and v!=sid for k,v in names.items()):continue
            if any(other!=sid and any(clean(v)==alias for v in values)
                   for other,values in lantern.CN_DISPLAY_NAMES.items()):continue
            allowed.add(alias)
        result.append(same[0] if len(allowed)==1 else tuple(sorted(allowed)))
    if ids[src[0]-1]==ids[dst[0]-1]:return None
    return tuple(result)


_FIELDS=('标题','原从者标识','原从者姓名','目标从者标识','目标从者姓名','转移确认语')


def _verify_brackets(a,box,want):
    # 仅允许括号字形得分偏低；括号内称号、罗马数字等仍须逐字达标。
    import lantern
    if not re.search(r'\[[^\[\]]+\]',want):return False
    x,y,r,b=box
    if r-x<48:return False
    variants=lantern.read(a,[box,[x+3,y-1,r-3,b+1]],details=True)
    if len(variants)!=2:return False
    for text,scores in variants:
        if len(scores)!=len(text) or clean(text)!=want:return False
        for char,score in zip(text,scores):
            threshold=.50 if clean(char) in ('[',']') else .86
            if not threshold<=score<=1:return False
    return True


def _verify_question(a,box,want,detail=None):
    """行分取最差字符。仅末尾问号可以低分，正文必须逐字精确匹配。"""
    import lantern
    if detail is None:
        # 兼容只返回整行分数的旧识别器。
        result=lantern.read(a,[box],details=True)
        if len(result)!=1:return False
        detail=result[0]
    text,scores=detail
    if unicodedata.normalize('NFKC',text)!=want+'?' or len(scores)!=len(want)+1:return False
    return all(.86<=score<=1 for score in scores[:-1]) and 0<=scores[-1]<=1


def matches(a,expected,log=lambda _:None):
    """核对专用标题、转移方向和双方全名。未识别的字符不能用相似名字代替。"""
    if not expected or not ce.transfer_dialog(a):
        log('未确认转移弹窗或双方身份。')
        return False
    import lantern
    boxes=[]
    for i,y in enumerate((134,211,276,341,406,471)):
        white=a[y-18:y+18,226:1055].min(2)>211
        xx=np.flatnonzero(white.sum(0)>=3)
        if xx.size<4:
            log('转移弹窗未定位到'+_FIELDS[i]+'。')
            return False
        boxes.append([int(xx[0])+219,y-18,int(xx[-1])+234,y+18])
    try:
        # 六行一次读取逐字分数。末尾问号低分时复用同一帧，避免再次启动 OCR。
        result=lantern.read(a,boxes,details=True)
        labels=['装备概念礼装的变更','现在装备中的从者',expected[0],
                '变更后装备的从者',expected[1],'是否进行所装备的概念礼装的变更']
        if len(result)!=len(labels):
            log('转移弹窗识别行数不完整。')
            return False
        for i,((text,score),label) in enumerate(zip(result,labels)):
            detail=None
            if isinstance(score,(list,tuple)):
                if (not score or len(score)!=len(text) or
                    not all(type(s) in (int,float) and 0<=s<=1 for s in score)):
                    log(f'转移弹窗{_FIELDS[i]}逐字分数不完整。')
                    return False
                detail=(text,score)
                score=min(score)
            options=label if isinstance(label,tuple) else (label,)
            allowed={clean(v) for v in options}
            actual=clean(text)
            if i==5:actual=actual.rstrip('?')
            if not actual or actual not in allowed:
                reason=('，预期 '+' / '.join(options)+'，读到 '+text[:48]) if i in (2,4) else ''
                log(f'转移弹窗{_FIELDS[i]}与预期不符{reason}，识别置信度 {score:.1%}。')
                return False
            want=actual
            if .86<=score<=1:
                if len(allowed)>1:log(f'转移弹窗{_FIELDS[i]}已按灵基名称核对：{text}。')
                continue
            if i in (2,4) and .50<=score<.86 and _verify_brackets(a,boxes[i],want):
                log(f'转移弹窗{_FIELDS[i]}的括号读数较低，已换范围逐字复核全名和称号。')
                continue
            if (i==5 and 0<=score<.86 and unicodedata.normalize('NFKC',text)==want+'?'
                    and _verify_question(a,boxes[i],want,detail)):
                log('转移确认语已逐字复核，忽略末尾问号的识别分数。')
                continue
            log(f'转移弹窗{_FIELDS[i]}置信度 {score:.1%}，复核未通过。')
            return False
        return True
    except (RuntimeError,TypeError,ValueError,IndexError,AttributeError):
        log('转移弹窗文字识别不可用或返回结果不完整。')
        return False
