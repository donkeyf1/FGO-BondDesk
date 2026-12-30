"""只读分析一张国服横屏截图。此模块不访问模拟器、不点击、不维护战斗进度。

proof 标记本帧有明确的结算标题、连续出击询问或完整战利品页。调用方仍须
核对本局已开战、屏幕变化顺序和去重。单独的下一步、升级或 BBC 停止不能
用来记账。仅确认战利品页时才返回 next_center，连续出击和关闭按钮成对
且位置吻合时返回左侧关闭按钮 close_center。单位按 1280×720 换算。
"""

from functools import lru_cache
from pathlib import Path

import cv2
import frameio
import numpy as np
from theme_match import foreground_match


from deskcfg import path as _path
MAA = _path('maa')
_NCC = cv2.TM_CCOEFF_NORMED

# 实机“获得的战利品”标题的颜色特征。每个数值是 4×4 像素块的黄色强度，
# 只保留文字覆盖范围，不包含道具、战斗背景和账户信息。
_LOOT_HEADER = np.array([int(v, 16) * 13 for v in (
    "0000000000000000000000000000000000000000000000000000000"
    "1000110000147667411857773036045100822861266621711566640"
    "461037100049b99b8349898a63aa69aa21a74a8427b595a23b657a0"
    "5c614c71002894486178887a5496a82921a78ba748b796a23a436a0"
    "4bb54cc60018b479824979983495972922a33a5527b596a22899950"
    "4bb94bba2028a79a8399788965ba8759399a398408c596a27885884"
    "4ba44ba50017a17a1049778b658584593949399129a786929596866"
    "4a503a6100269398504856493484801838495951669364928386656"
    "3400251000069742834726591388605827776676238105828785885"
    "0000000000032200111300320022103301110032014003202321221"
)], dtype=np.float32).reshape(10, 55)


def _reply(kind, evidence, score=0., proof=False):
    return {"kind": kind, "evidence": evidence, "score": round(float(score), 4),
            "proof": bool(proof)}


@lru_cache(maxsize=2)
def _templates(root):
    cn = root / "resource/cn/image"
    ch = root / "BBchannel/assets/battle/CH"
    result = {}

    def add(key, p, area, minimum=.87, tolerance=33, crop=None, scale=1.):
        im = frameio.template(p,'结算模板')
        if im is None:
            raise ValueError(f"模板损坏 {p.name}")
        if crop:
            x, y, w, h = crop
            im = im[y:y+h, x:x+w]
        if scale != 1.:
            im = cv2.resize(im, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        half = cv2.resize(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), None, fx=.5, fy=.5,
                          interpolation=cv2.INTER_AREA)
        result.setdefault(key, []).append((im, half, area, minimum, tolerance))

    def bbc(key, name, area, minimum=.87, tolerance=33):
        add(key, ch / (name + ".png"), area, minimum, tolerance, scale=2/3)

    # Maa 国服素材是 1280×720 标尺。部分文件名包含不可见字符，按前缀查找。
    # “支援不存在”的字样在当前国服加载页放大了，需与独立的退出按钮同时命中。
    add("lost", cn / "支援不存在.png", (350, 250, 930, 435), .77, 39, scale=1.74)
    add("lost", cn / "支援不存在.png", (350, 250, 930, 435), .87, 32)
    add("exit", cn / "退出.png", (480, 490, 800, 630), .91, 24)
    add("ap", next(cn.glob("AP_replenishment*_UI.png")), (240, 0, 1040, 340), .82, 29)
    add("ap", next((cn / "grand").glob("grand_ap_insufficient*.png")),
        (220, 270, 1120, 682), .91, 27)
    add("retry", cn / "断网重连.png", (150, 210, 1140, 694), .90, 27)
    bbc("retry", "reconnect", (150, 210, 1140, 694), .92, 27)
    # BBC 首局会打开战斗菜单检查开关，菜单右上的白字“撤退”并不代表战败。
    bbc("settings_retreat", "fight_menu", (768, 186, 1084, 302), .87, 30)
    bbc("settings_close", "x", (1090, 44, 1252, 169), .89, 25)
    add("retreat", cn / "battle/scene_defeat.png", (390, 312, 890, 540),
        .89, 29, crop=(58, 12, 154, 49))
    add("retreat", cn / "battle/撤退.png", (300, 312, 980, 660), .90, 27)
    # Maa 的连续出击按钮在 (743, 564, 194, 48) 附近，避免匹配其他页面的文字。
    add("repeat", cn / "battle/连续出击_继续.png", (620, 420, 1110, 684), .90, 26)
    bbc("repeat", "run_again", (620, 420, 1110, 684), .91, 26)
    add("repeat_close", cn / "close_botton.png", (280, 416, 596, 686), .89, 28)
    bbc("friend", "friend_apply_1", (600, 430, 1160, 700), .87)
    add("end_friend", cn / "battle/关闭好友申请.png", (124, 470, 570, 700), .90)
    # 蓝色“战斗结果”四字比单个“战”或动画符号更有辨识度。
    add("title", ch / "fight_end.png", (410, 0, 870, 170), .85, 46, scale=.72)
    bbc("title", "fight_end", (410, 0, 870, 170), .85, 44)
    # “等级提升”的金色片段有多种来源，仅作提示。
    bbc("bond", "relationship_up", (80, 12, 1200, 630), .81, 46)
    add("next", cn / "battle/scene_postbattle.png", (780, 502, 1280, 720), .88, 26)
    add("next", cn / "battle/下一步.png", (850, 502, 1280, 720), .91, 26)
    bbc("menu", "fight_menu_button", (1110, 110, 1278, 302), .84, 40)
    bbc("attack", "attack", (1040, 570, 1278, 718), .86, 39)
    # 裁去绿幕遮罩，只保留指令卡界面右下的蓝色返回按钮。
    add("command", cn / "battle/scene_command_selection.png", (1090, 615, 1280, 720),
        .89, 32, crop=(17, 14, 94, 28))
    return result


def _letter_score(area, ref, color='white'):
    """只追踪提示文字。红字和金字各取色差，白字排除彩色高光，暗屏不能通过。"""
    def ink(a):
        b,g,r=cv2.split(a)
        if color=='red':return cv2.subtract(r,cv2.max(b,g))
        if color=='gold':return cv2.subtract(cv2.min(r,g),b)
        return cv2.min(cv2.min(b,g),r)
    if area.shape[0]<ref.shape[0] or area.shape[1]<ref.shape[1]:return 0.
    source, target=ink(area),ink(ref)
    def strokes(a):
        return cv2.subtract(a,cv2.GaussianBlur(a,(7,7),0))
    _,score,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(strokes(source),strokes(target),_NCC))
    if score<.50:return 0.
    h,w=target.shape
    found=source[y:y+h,x:x+w]
    if not foreground_match(found,target):return 0.
    if color=='blue_rim':
        # “战斗结果”可独立作为结算依据，白字之外还要求蓝色外描边。
        def rim(a):
            b,_,r=cv2.split(a)
            return cv2.subtract(b,r)>52
        near=cv2.dilate((target>=196).astype(np.uint8),np.ones((5,5),np.uint8))>0
        outline=rim(ref)&near
        if outline.sum()<25 or rim(area[y:y+h,x:x+w])[outline].mean()<.75:return 0.
    return float(score)


def _match(frame, small, variants, positions=None):
    for target, thumb, (x0, y0, x1, y1), minimum, tolerance in variants:
        # 缩略图粗搜，原分辨率复核颜色和文字。淡出、压暗和遮挡时不按高相关记账。
        area = small[y0//2:y1//2, x0//2:x1//2]
        _, approx, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(area, thumb, _NCC))
        if approx < minimum - .19:
            continue
        x, y = x0 + 2*u, y0 + 2*v
        h, w = target.shape[:2]
        left, top = max(x0, x-4), max(y0, y-4)
        region = frame[top:min(y1, y+h+4), left:min(x1, x+w+4)]
        if region.shape[0] < h or region.shape[1] < w:
            continue
        _, score, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(region, target, _NCC))
        if score < minimum:
            continue
        found = region[dy:dy+h, dx:dx+w]
        if cv2.absdiff(found, target).mean() <= tolerance:
            if positions is not None:
                positions.append((left+dx+w//2, top+dy+h//2))
            return float(score)
    return 0.


def _loot_evidence(frame, templates):
    """同时核对金色标题、完整白色按钮和蓝字，页面变暗、移动或有遮挡时不放行。"""
    blue, green, red = cv2.split(frame[32:72, 116:336].astype(np.float32))
    yellow = np.minimum(red-blue, green-blue).clip(0, 210)
    header = cv2.resize(yellow, (55, 10), interpolation=cv2.INTER_AREA)
    score = float(cv2.matchTemplate(header, _LOOT_HEADER, _NCC)[0, 0])
    if score < .92 or cv2.absdiff(header, _LOOT_HEADER).mean() > 15:
        return None
    full, label = (variant[0] for variant in templates["next"])
    for target, x, y in ((full, 945, 601), (label, 1043, 611)):
        h, w = target.shape[:2]
        roi = frame[y-4:y+h+4, x-4:x+w+4]
        _, match, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(roi, target, _NCC))
        if match < .92 or cv2.absdiff(roi[dy:dy+h, dx:dx+w], target).mean() > 18:
            return None
        score = min(score, match)
    return dict(_reply("loot", "已核对“获得的战利品”标题及“下一步”按钮", score, True),
                next_center=(1111, 641))


def friend_prompt(frame):
    """国服好友申请页。只比对固定标题和按钮，不读取玩家资料。"""
    if getattr(frame,'shape',())!=(720,1280,3):return None
    from navigation import REF
    def hit(key,x,y):
        ref=REF[key]
        h,w=ref.shape[:2]
        roi=frame[y-4:y+h+4,x-4:x+w+4]
        _,score,_,(dx,dy)=cv2.minMaxLoc(cv2.matchTemplate(roi,ref,_NCC))
        if score>=.92 and cv2.absdiff(roi[dy:dy+h,dx:dx+w],ref).mean()<=24:return score
        if key=='friendTitle':return _letter_score(roi,ref)
        if key=='friendLimit':return _letter_score(roi,ref,'red')
        return 0.
    end=hit('friendEnd',289,589)
    if not end:return None
    title=hit('friendTitle',447,167)
    if not title:return None
    blocked=hit('friendLimit',445,279)
    if blocked and hit('friendDisabled',815,591):
        return dict(_reply('friend','对方收到的好友申请已达上限',min(title,end,blocked)),
                    close_center=(330,616),limit_reached=True)
    apply=hit('friendApply',811,590)
    if apply:
        return dict(_reply('friend','已核对好友申请标题、结束与申请好友按钮',min(end,title,apply)),
                    close_center=(330,616),apply_center=(949,616))
    return None


# 只保留奖励框固定的 LV 和金色箭头的 4×4 分块轮廓，不采集立绘、昵称、等级数字。
_LEVEL_MARK=np.array([int(v,16) for v in (
    "00000000000000000"
    "00000000000000000"
    "00000000000000000"
    "000b0003800280000"
    "000b0000b00910000"
    "000b0000730a00000"
    "000b0000084400000"
    "000b332009b008000"
    "00023330012002000"
    "00000000000000000"
    "00000000000000000"
)],np.float32).reshape(11,17)
_LEVEL_ARROW=np.array([int(v,16) for v in (
    "000000000000000"
    "000000000000000"
    "0000b9100000000"
    "0000fff80000000"
    "0004b8efe700000"
    "000b5007efe6000"
    "00efd0000cffd00"
    "001c5004bff9000"
    "0004a4dffa10000"
    "0000fffb2000000"
    "0000bb400000000"
    "000010000000000"
    "000000000000000"
    "000000000000000"
    "000000000000000"
)],np.float32).reshape(15,15)


def _gold_shape(frame,x,y,ref):
    h,w=ref.shape
    b,g,r=cv2.split(frame[y:y+4*h,x:x+4*w])
    mask=((r>185)&(g>134)&(b<110)).astype(np.float32)
    small=cv2.resize(mask,(w,h),interpolation=cv2.INTER_AREA)
    return cv2.matchTemplate(small,ref,cv2.TM_CCOEFF_NORMED)[0,0]>.80


def bond_reward(frame):
    """立绘可能覆盖整个战斗结果标题。改核对右侧奖励框的固定文字及两处独立图形。"""
    if getattr(frame,'shape',())!=(720,1280,3):return False
    from navigation import REF,title_hit,title_position
    rect=(686,312,990,375)
    pos=title_position(frame,rect,REF['bondMessage'],.87)
    if not pos:return False
    if title_hit(frame,(516,22,768,80),REF['resultTitle'],.83):return True
    if title_position(frame,rect,REF['bondMessage'],.90)!=pos:return False
    x,y=pos
    dx,dy=x-698,y-324
    return bool(abs(dx)<=8 and abs(dy)<=8
                and _gold_shape(frame,836+dx,396+dy,_LEVEL_MARK)
                and _gold_shape(frame,1000+dx,384+dy,_LEVEL_ARROW))


def bond_summary(frame):
    """国服牵绊结算。标题、牵绊区和底部点击提示同时存在，允许背景动画改变颜色。"""
    if getattr(frame,'shape',())!=(720,1280,3):return False
    from navigation import REF,title_hit
    if not title_hit(frame,(516,22,768,80),REF['resultTitle'],.82):return False
    from stagegoals import bond_page
    return bond_page(frame) and title_hit(frame,(508,610,770,685),REF['takeRewards'],.70)


def lost_strokes(frame, variants):
    """仅在退出按钮已经命中时，比较失效提示四段白字，排除背景亮度变化。"""
    for target,_,(x,y,r,b),_,_ in variants:
        text=cv2.inRange(target,(151,151,151),(255,255,255))
        area=cv2.inRange(frame[y:b,x:r],(151,151,151),(255,255,255))
        h,w=text.shape
        if min(h,w)<4 or h>area.shape[0] or w>area.shape[1]:continue
        _,score,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(area,text,_NCC))
        if score<.8:continue
        candidate=area[v:v+h,u:u+w]
        if all(0<cv2.countNonZero(a)<a.size and 0<cv2.countNonZero(t)<t.size and
               cv2.matchTemplate(a,t,_NCC)[0,0]>=.7
               for a,t in zip(np.array_split(candidate,4,1),np.array_split(text,4,1))):
            return score
    return 0.


def exit_dialog(frame, score, lost):
    """退出还可能是关卡关闭。模板底色不一致时，用完整提示和按钮文字区分。"""
    if not lost:
        try:
            import lantern
            (title,p),(button,q)=lantern.read(frame,[[415,297,871,393],[582,542,699,587]])
            title=''.join(title.split()).rstrip('。.')
            if button.strip()=='退出' and min(p,q)>.9:
                if title=='关卡已关闭':
                    return _reply('disconnect','关卡已关闭，请更换关卡并重新核对 BBC 脚本。',score)
                if title=='该支援角色不存在':
                    lost=min(p,q)
        except (ValueError,RuntimeError,ImportError,AttributeError,TypeError,cv2.error):
            pass
    if lost:
        return _reply('support_lost','该支援角色不存在，需重新选择助战',min(score,lost))
    return _reply('disconnect','检测到退出弹窗，已暂停。请核对游戏中的提示。',score)


def detect_frame(frame: np.ndarray) -> dict:
    """识别 OpenCV BGR 截图，可直接复用已经解码的帧。"""
    if (not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3
            or frame.dtype != np.uint8 or frame.shape[0] < 360
            or abs(frame.shape[1] / frame.shape[0] - 16/9) > .025):
        return _reply("unknown", "需要完整的 16∶9 横屏画面")
    if prompt:=friend_prompt(frame):return prompt
    if bond_reward(frame):return dict(_reply('victory','已识别战斗结果与牵绊等级提升奖励',1.,True),bond_reward=True)
    from apguard import panel
    if panel(frame) in ('list','confirm','amount'):
        return _reply("ap","出现行动力回复窗口",1.)
    try:
        templates = _templates(MAA)
    except (OSError, ValueError, cv2.error, StopIteration):
        return _reply("unknown", "本机的 MaaFgo 或 BBC 国服结算模板缺失或损坏")
    if frame.shape[:2] != (720, 1280):
        frame = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
    small = cv2.cvtColor(cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA),
                         cv2.COLOR_BGR2GRAY)

    def match(key):
        score=_match(frame, small, templates[key])
        # 普通路径未命中时，只对文字本身做二次检查，按钮仍走原始模板。
        if score or key not in ('title','lost','menu'):return score
        for target,_,(x,y,r,b),_,_ in templates[key]:
            if key=='title':
                x,r=max(x,485),min(r,795)
                b=min(b,110)
            if found:=_letter_score(frame[y:b,x:r],target,'blue_rim' if key=='title' else 'white'):
                return found
        return 0.

    # 异常弹窗优先于其背后保留的战斗和奖励页面。
    if score := match("exit"):
        return exit_dialog(frame,score,match('lost') or lost_strokes(frame,templates['lost']))
    for key, kind, message in (("retry", "disconnect", "出现重试按钮，请检查网络或服务器提示"),
                               ("ap", "ap", "出现行动力回复提示"),
                               ("retreat", "defeat", "出现居中撤退选项，请核对战败提示")):
        if score := match(key):
            return _reply(kind, message, score)
    if score := match("settings_retreat"):
        if close := match("settings_close"):
            return _reply("battle", "战斗菜单已打开，正在检查战斗设置", min(score, close))
    positions = []
    if score := _match(frame, small, templates["repeat"], positions):
        close = _match(frame, small, templates["repeat_close"], positions)
        if close:
            (rx, ry), (cx, cy) = positions
            if abs(rx-840) < 18 and abs(cx-443) < 18 and abs(cy-ry) < 14:
                return dict(_reply("repeat", "已核对连续出击与左侧关闭按钮", min(score, close), True),
                            close_center=(cx, cy))
        return _reply("repeat", "出现连续出击字样，未核对到配对的关闭按钮", score)
    ends = []
    if end := _match(frame, small, templates["end_friend"], ends):
        buttons = []
        score = _match(frame, small, templates["friend"], buttons)
        x,y = ends[0]
        if score and abs(buttons[0][1]-y)<15 and 530<buttons[0][0]-x<690:
            return dict(_reply("friend", "已核对申请好友和结束按钮", min(score, end)),
                        close_center=(x,y), apply_center=buttons[0])
        # 已经申请时右侧按钮置灰，无法匹配可用按钮。只允许点左侧结束。
        if abs(x-330)<15 and abs(y-616)<15:
            b,g,r = cv2.split(frame[283:315,480:800].astype(np.int16))
            status = ((g>100)&(g>r+55)&(g>b+55)).sum()
            gray = frame[602:634,1050:1080]
            heading = (frame[168:243,445:834].min(axis=2)>200).sum()
            if status>1300 and heading>3000 and 65<gray.mean()<145 and gray.std()<16:
                return dict(_reply("friend","已向该玩家发送好友申请，按钮已置灰",end),
                            close_center=(x,y), already_sent=True)
    if bond_summary(frame):
        return dict(_reply("victory","已核对战斗结果、从者牵绊区与点击提示",1.,True),bond_summary=True)
    if score := match("title"):
        return _reply("victory", "识别到蓝色“战斗结果”标题", score, True)
    if score := match("bond"):
        return _reply("bond", "出现与羁绊等级提升相符的金色提示", score)
    if score := match("next"):
        return _loot_evidence(frame, templates) or _reply(
            "loot", "右下有“下一步”，但未确认完整战利品页", score)
    if score := match("menu"):
        return _reply("battle", "战斗菜单图标", score)
    if score := match("attack"):
        return _reply("battle", "战斗攻击按钮", score)
    if score := match("command"):
        return _reply("battle", "指令卡选择页的返回按钮", score)
    return _reply("unknown", "未识别到明确的战斗或结算标记")


def detect(raw: bytes) -> dict:
    """读取一张 PNG 或 JPEG 截图，返回 kind、evidence、score、proof。"""
    if not raw:
        return _reply("unknown", "截图为空")
    try:
        frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    except (cv2.error, ValueError, TypeError):
        return _reply("unknown", "截图解码失败")
    return detect_frame(frame)
