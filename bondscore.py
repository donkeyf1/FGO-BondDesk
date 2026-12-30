"""读取国服 1280×720 的五人羁绊结算。只留数字，不保存截图。"""
import base64, zlib, re
import cv2
import numpy as np

# 按 0–9、N E X T 顺序排列的二值字形，每个 14×23。
_BITS='c-n1|v1%MK5QawxtY%rY3Er$;!R|J&j$Y+bx!rUNS+WXOTocF(gyc0+&f?-ayG?Om9f4dEI2|cYCd*Dnw-~3e3JqfPfAi0b#(sI17tL$@C8P4jeGpIK74GEM(uUr(U|>|i4rJ*tDKyZD@NAgWShu(nKNJ+uNX(&?SVB;)5?(_qP!pfAmy@ZR_wKiJIdIB~sJ%kvbkd2S#|QdJGQffr39PXfU-IVNu+EE$Z&laK38yjw&+J5h=@u&R30MP*Q8TPgSp_8!eH*QR1D%XE`kmOoBK@?H{%rS8y*F2^Tt&5{9phQ<l`9goWYBDNF6qur#Xx(yS+TJzJjzYpwlwev>;d<Z2WGIB8{J33Q3kU;uGRP4+j+VckN0<E#@XNtvHyHBm_d|D_mMH?qT3!;Ym;@C;d;22olY5Gmcnzk7w2wIO>0Oaczn%)_C(X-C0@%<S=GE9ZsmpMHMQJ>v%Ju%SZr^WS>Bwx4$@Z2|JBcj4E_P}2k|W'
_REF=np.unpackbits(np.frombuffer(zlib.decompress(base64.b85decode(_BITS)),np.uint8))[:14*23*14].reshape(14,23,14)
_CHARS='0123456789NEXT'

def _plus(mask):
    """宽版结算的加号比旧字形略宽。要求有居中的横竖笔画，四角空白。"""
    h,w=mask.shape
    if not (.12<=np.count_nonzero(mask)/(w*h)<=.46):return False
    for axis,size,length in ((0,w,h),(1,h,w)):
        strokes=np.flatnonzero(np.count_nonzero(mask,axis=axis)>=.72*length)
        if not (1<=len(strokes)<=5 and strokes[0]>=.27*size and strokes[-1]<=.73*size):
            return False
    return not any(block.any() for row in (mask[:3],mask[-3:]) for block in (row[:,:3],row[:,-3:]))

def read_line(rgb,next_line):
    b,g,r=cv2.split(rgb)
    gold=(b<166)&(g.astype(np.float32)>b*1.34)&(g>=55)&(r>=g)&(r>76)
    if np.count_nonzero(gold)<430:return ''
    top=np.percentile(r[gold],95)
    valid=set()
    extra=[]
    # 三位基础点数的字号较大，数字 5 与左括号可能粘连。提高亮度阈值拆开，
    # 不按固定宽度切割数字。新增读法要求至少两个阈值读到相同完整文本。
    for rate in ((.67,.53,.76,.43) if next_line else (.67,.53,.76,.43,.80,.82,.84)):
        m=np.uint8(gold & (r>rate*top))*255
        reg=sorted(cv2.connectedComponentsWithStats(m,connectivity=8)[2][1:].tolist())
        word=''
        wide=rate>=.80
        signs=[]
        for x,y,w,h,area in reg:
            if area<10:continue
            if 2<=w<=6 and h<=12 and y>21:word+=',';continue
            if not next_line:
                if 10<=w<=19 and 13<=h<=20:
                    wide|=w>17
                    signs.append(m[y:y+h,x:x+w])
                    word+='+'
                    continue
                if 3<=w<=10 and 28<=h<=34:word+='(' if not '(' in word else ')';continue
            if not(22<=h<=27 and 6<=w<=24 and 4<=y<=10):break
            f=cv2.resize(m[y:y+h,x:x+w],(14,23),interpolation=cv2.INTER_AREA)>120
            scores=np.count_nonzero(f!=_REF,axis=(1,2))
            i,j=scores.argsort()[:2]
            if scores[i]>60 or scores[j]-scores[i]<13:break
            if w>21:
                # 仅 NEXT 字母允许较宽的字形，按所在位置提高模板匹配要求。
                if (not next_line or len(word)>=4 or _CHARS[i]!='NEXT'[len(word)]
                        or scores[i]>32 or scores[j]-scores[i]<30):break
                wide=True
            word+=_CHARS[i]
        else:
            # 高阈值时细逗号可能消失。只考虑千分位和运算符完整的候选。
            num=r'[1-9][0-9]{0,2}(?:,[0-9]{3})*'
            pattern='NEXT'+num if next_line else r'\+'+num+r'\(\+'+num+r'\)'
            if not re.fullmatch(pattern,word):continue
            if not wide:valid.add(word)
            elif next_line or (word[1:4].isdigit() and word[4]=='(' and all(map(_plus,signs))):
                extra.append(word)
    if len(extra)>=2:valid.update(extra)
    return valid.pop() if len(valid)==1 else ''

def scan(im,base):
    if not isinstance(base,int) or not 0<base<=99999 or im.shape!=(720,1280,3):return None
    rows=[]
    for i in range(5):
        x=85+int(222.6*i)
        upper=read_line(im[484:524,x:x+220],False)
        lower=read_line(im[523:563,x:x+220],True)
        row=None
        if upper.startswith(f'+{base:,}(+') and upper.endswith(')') and lower.startswith('NEXT'):
            try:
                bonus=int(upper.split('(+')[1][:-1].replace(',',''))
                need=int(lower[4:].replace(',',''))
                if (0<need<10000000 and 0<bonus<=5*base+2000 and
                    upper==f'+{base:,}(+{bonus:,})' and lower==f'NEXT{need:,}'):
                    row=[base+bonus,need]
            except ValueError:pass
        rows.append(row)
    # 单列足够校准该从者，但绝不作为补记局数的证据（见 settlement.confirms_gap）。
    return rows if any(rows) else None

class Observations:
    """同一列的读数冲突时不用。不能将下一页或上一局的读数带入本局。"""
    def __init__(self,base):
        self.base=base
        self.values=[set() for _ in range(5)]
    def see(self,im):
        rows=scan(im,self.base)
        for seen,row in zip(self.values,rows or []):
            if row:seen.add(tuple(row))
    def result(self):
        rows=[list(next(iter(v))) if len(v)==1 else None for v in self.values]
        return rows if any(rows) else None
