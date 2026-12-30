"""战斗操作面板比对及原战斗交接失败时的一次性恢复。"""
import cv2
import numpy as np
import frameio
import resultvision as rv


def panel(image):
    """忽略战斗背景和敌人动作，比较场次、回合数、敌人数与技能栏。"""
    if not isinstance(image,np.ndarray) or image.shape!=(720,1280,3) or image.dtype!=np.uint8:return None
    numbers=np.vstack([image[9:40,864:974],image[80:112,864:974],image[47:78,864:974]]).min(axis=2)>178
    if numbers[:31].sum()<45 or numbers[31:63].sum()<38:return None
    try:
        templates=rv._templates(rv.MAA)
        small=cv2.cvtColor(cv2.resize(image,(640,360),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
        if not all(rv._match(image,small,templates[k]) for k in ('attack','menu')):return None
    except (KeyError,OSError,ValueError,StopIteration,cv2.error,frameio.TemplateError):
        return None
    skills=np.stack([image[552:598,x-22:x+22].copy()
                     for x in (67,155,249,384,473,565,704,795,888)])
    return numbers,skills


def same(before,after):
    if before is None or after is None:return False
    a,p=before
    b,q=after
    if a.shape!=b.shape or p.shape!=q.shape:return False
    for band in (slice(None,31),slice(31,63),slice(63,None)):
        if np.count_nonzero(a[band]^b[band])>max(9,.065*np.count_nonzero(a[band]|b[band])):
            return False
    return bool(np.abs(p.astype(np.int16)-q).mean(axis=(1,2,3)).max()<=13)


# 全程只读。没有可用的技能面板时，由超时观察器沿用静态画面判断。
def progress(image):
    controls=panel(image)
    if controls is None:return None
    bars=np.stack([image[619:679,x:x+93].copy() for x in (205,521,833)])
    return controls,bars


def same_progress(before,after):
    if before is None or after is None or not same(before[0],after[0]):return False
    # 生命和 NP 数字会轻微闪动。按角色分区，避免一人的变化被整幅画面稀释。
    return bool(np.abs(before[1].astype(np.int16)-after[1]).mean(axis=(1,2,3)).max()<=8)


def blocked(items):
    """只记录是否有明确阻止自动重发的提示，不把弹窗原文存入日志。"""
    for item in items:
        if not isinstance(item,dict):return True
        if item.get('type') not in ('showwarning','showinfo','showerror'):return True
        text=str(item.get('title',''))+' '+str(item.get('message',''))
        if any(k in text for k in ('手动','主动','暂停','取消','正在结束任务','快捷键','用户','按下','停止按钮','手工','热键',
                 '队伍配置错误','助战排序','其他任务','满仓','满绊','已满','满羁绊','素材','已完成','上限',
                 '行动力不足','补充','苹果','圣晶石','AP不足','自动关机','不符','脚本错误','配置错误',
                 '正常结束','正常停止','已刷完','任务完成','主动终止','手动终止','已取消')):
            return True
    return False


def notice(items):
    """只传递通知类别，不把 BBC 原文放进普通状态。区分正面停机证据和瞬时队列。"""
    if not isinstance(items,list) or blocked(items):return 'blocked'
    if not items:return 'vanished'
    labels=('脚本停止','脚本已停止','脚本异常停止','启动失败','初始化失败','未能识别战斗界面',
            '未识别到战斗界面','战斗异常中止','战斗脚本中断')
    for item in items:
        body=' '.join(str(item.get(k,'') or '') for k in ('title','message'))
        if any(label in body for label in labels):return 'stopped'
    return 'other'


class Retry:
    """单个批次只允许一次。只复用原来的 BBC 启动命令，不重开关卡或写结算。"""
    def __init__(self):
        self.anchor=None
        self.alert=None
        self.missed=None
        self.observed=None
        self.idle=None
        self.used=False

    def observe(self,status,age,amount,frame,reading,allow):
        if self.used or self.anchor is None:return False
        settings=status.get('battle_settings') or {}
        if (not allow or not 0<=age<=35 or status.get('retryBlocked') or blocked(status.get('popups') or [])
                or settings.get('battle_type_index')!=0 or str(settings.get('run_times'))!=str(amount)
                or reading.get('kind') not in ('battle','unknown') or reading.get('proof')
                or (self.observed is not None and age<self.observed)):
            self.anchor=None
            return False
        self.observed=age
        active=status.get('device_running')
        pending=status.get('popup_queue_size')
        if type(pending) is int and pending>0:
            kind=status.get('retryNotice') or notice(status.get('popups'))
            if kind=='blocked':
                self.anchor=None
                return False
            if kind=='stopped' and age<=25:self.alert='stopped'
            elif kind=='vanished' and active is True and age<=8 and self.alert is None:
                # 兼容能看到瞬时队列但原文在读取前已自行消失的 BBC。只保留原短窗口。
                self.alert='vanished'
            elif kind=='other' and self.alert!='stopped':
                self.alert='other'
        if active is True and self.idle is not None:
            self.anchor=None
            return False
        current=panel(frame) if reading.get('kind')=='battle' else None
        if current is None:
            # 单次闪烁不作决定。若再次看见同一回合，仍需重新观察两次空闲。
            self.idle=None
            if self.missed is None:self.missed=age
            elif age-self.missed>2.5:self.anchor=None
            return False
        if not same(self.anchor,current) or (self.missed is not None and age-self.missed>2.5):
            self.anchor=None
            return False
        self.missed=None
        if active is not False:return False
        if pending:
            self.idle=None
            return False
        if self.alert!='stopped' and not (self.alert=='vanished' and age<=15):
            return False
        if self.idle is None:
            self.idle=age
            return False
        if age-self.idle<1.5:return False
        self.used=True
        return True
