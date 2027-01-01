"""仅处理模型请求的副本。保留原坐标系，本地识别和故障记录继续使用原画面。"""
import cv2
import numpy as np


def check(a):
    if not isinstance(a,np.ndarray) or a.shape!=(720,1280,3) or a.dtype!=np.uint8:
        raise ValueError('无法按 1280×720 遮挡游戏画面，未发送截图。')


def regions(a,*boxes):
    check(a)
    out=np.zeros_like(a)
    for x,y,r,b in boxes:
        out[y:b,x:r]=a[y:b,x:r]
    return out


def base(a):
    check(a)
    out=a.copy()
    # 御主名称、等级、AP、礼物数、货币和底部资源栏。不得通用放开「关闭」所在区域。
    out[488:,:632]=0
    out[:95,:997]=0
    out[663:,632:1010]=0
    return out


def sensitive(a,stage):
    """实际页面优先于调用阶段。助战列表滚动时，任何一行都可能带昵称和留言。"""
    check(a)
    import navigation, resultvision, apguard
    try:
        if apguard.panel(a):return 'ap'
        if resultvision.friend_prompt(a) or navigation.title_hit(a,(421,142,861,268),navigation.REF['friendTitle'],.90):
            return 'friend'
        if (navigation.title_hit(a,(511,0,760,85),navigation.REF['reboot_friend'],.89)
                and navigation.search(a,(191,575,360,657),navigation.REF['reboot_friendClose'])[0]>=.89):
            return 'notice'
        if stage=='助战选择' or navigation.assist_page(a):return 'support'
        if stage=='好友申请后返回':return 'friend'
    except (OSError,ValueError,RuntimeError,KeyError,cv2.error):
        # 模板缺失时只给出有限的界面标志，绝不回退到整张图。
        return 'uncertain'
    return ''


def view(a,clean,stage,*,screen='',info=False,context=None):
    check(a)
    if screen=='support':
        return regions(a,(1008,0,1280,88),(736,95,982,162),(1094,95,1280,162),
                       (1236,170,1280,705))
    if screen=='friend':
        return regions(a,(414,150,869,322),(154,572,504,655),(774,571,1120,655))
    if screen=='notice':
        return regions(a,(511,0,761,85),(191,575,360,657))
    if screen=='ap':
        return regions(a,(473,26,803,98),(326,537,949,575),(532,581,745,645))
    if info:
        return regions(a,(231,88,422,150),(226,646,417,689))
    if screen=='uncertain':
        return regions(a,(1008,0,1280,88),(539,120,756,164))
    if stage=='戴冠战入场':
        # 只保留标题、入场提示、问句与按钮。个人资源、背包和底栏不参与定位。
        return regions(a,(392,86,902,145),(348,161,949,249),(281,456,994,607))
    if stage=='中断战斗':
        return regions(a,(380,272,900,403),(340,510,537,595),(740,511,940,595))
    if stage in ('梦火目标恢复','梦火页面','梦火已提交'):
        if stage=='梦火已提交':
            return regions(a,(583,231,1077,297),(603,327,1050,566))
        boxes=[(815,0,1280,74),(382,104,650,147),(424,223,580,309),
               (880,223,1037,309),(1029,630,1248,701)]
        if stage=='梦火页面':
            boxes.extend([(837,182,1189,270),(1117,621,1252,679),(403,544,527,667)])
        if not (context or {}).get('button'):
            boxes.append((490,511,790,596))
        return regions(a,*boxes)
    if stage in ('周回启动回关','种火处理后回关'):
        return regions(a,(0,0,184,86),(900,0,1280,85),(416,96,607,155),(682,93,1170,223),
                       (483,502,788,595),(1080,598,1279,703))
    if stage=='种火页面':
        return regions(a,(900,0,1280,74),(430,120,860,201),(531,503,750,587))
    if stage in ('补给列表关闭后','补给后返回'):
        return regions(a,(1010,0,1280,85),(470,25,804,102),(416,275,859,365),
                       (502,508,775,591),(530,592,755,648))
    if stage in ('助战后返回队伍','编队页面','卡片尺寸','卡片列表','礼装预览','从者筛选',
                 '御主装备页','服装列表滚动','目标御主服预览'):
        boxes=[(915,0,1280,87),(855,94,1277,171),(0,617,85,716),
               (452,490,818,593),(1010,639,1268,699)]
        if stage=='从者筛选':boxes.extend([(502,39,776,154),(112,603,1166,669)])
        if stage=='礼装预览':boxes.extend([(274,173,835,295),(1040,242,1230,336)])
        if stage in ('御主装备页','服装列表滚动','目标御主服预览'):
            boxes.append((260,158,1054,438))
        return regions(a,*boxes)
    if stage in ('支援失效回关','支援重登回关','结算回关','闪退重登回关','梦火首战回关'):
        if stage in ('支援重登回关','闪退重登回关'):
            import relaunch
            if relaunch.title_layout(a):
                return regions(a,*relaunch.TITLE_LABELS)
        # 右侧任务卡片和地图的活动入口。左下方只在已核实侧栏时露出对应按钮。
        out=regions(clean,(990,0,1280,94),(131,95,1262,487),(632,487,1262,659))
        out[492:600,503:780]=a[492:600,503:780]
        out[608:705,527:835]=a[608:705,527:835]
        return out
    if stage in ('网络重连','续战等待','重登等待'):
        return regions(a,(345,167,940,399),(483,464,805,604))
    return regions(a,(1010,0,1280,87))
