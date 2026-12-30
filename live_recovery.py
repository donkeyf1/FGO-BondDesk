"""测试战后和回关。每次实操只推进一步，AI 请求和本地点击分别征得同意。"""
import os
import re
import time
import cv2
import numpy as np

import apguard
import ds_recovery as ds
import filters
import lantern
import navigation as nav
import questguard
import relaunch
import resultvision as rv
import stagegoals
from device import require
from live_inspect import PAGES, RESULTS, RESOURCE_ERRORS


PAIRS = {
    'battle_frame':'battle_step', 'bond_rewards':'reward_step', 'friends':'friend_step',
    'support_lost':'support_exit', 'quest_route':'quest_step',
    'relaunch_state':'relaunch_step', 'ai_preview':'ai_step',
}
GROUPS = [
    ('战斗与结算', ['battle_frame', 'bond_rewards', 'reward_step', 'friends', 'bond_caps',
                   'battle_step', 'friend_step']),
    ('回关与恢复', ['support_lost', 'quest_route', 'relaunch_state', 'ai_preview',
                   'support_exit', 'quest_step', 'relaunch_step', 'ai_step']),
]
ACTIONS = {
    'battle_frame': ('分析战斗与结算依据', 'BBC 空闲时，区分战斗、结算、战利品、连续出击和中断。显示判断依据，不计局。', False),
    'bond_rewards': ('检查升绊与礼装奖励', '检查升绊奖励、礼装展示和详情、牵绊汇总，圈出可操作位置。', False),
    'reward_step': ('只推进一张奖励', '停在已结算的升绊奖励、羁绊礼装展示或详情。确认后只点一次，再检查下一页。', True),
    'friends': ('检查好友申请分支', '按 BBC 设置、对方是否已满和是否已申请，预览下一步。不会发送好友申请。', False),
    'bond_caps': ('核对满绊停止与 MAX', '显示 BBC 满绊停止设置，按去掉助战后的五列检查牵绊汇总页的 MAX 标记。', False),
    'support_lost': ('判断支援是否失效', '同时检查支援失效文字和退出按钮，区分普通退出、网络重试和助战页。', False),
    'quest_route': ('定位上次执行与回关', '检查上次执行标记。可填写方案完整关卡名和难度，在当前屏定位。', False),
    'relaunch_state': ('检查重登与战斗续接', '在游戏前台检查加载、标题页、公告或续战提示。不会制造闪退、重启或续战。', False),
    'ai_preview': ('预览 AI 辅助恢复条件', '仅检查本机设置及本地可识别的恢复候选，不解密密钥、不发送截图、不联网。', False),
    'battle_step': ('战后推进一步', '仅推进已结算的牵绊、经验、战利品页或关闭连续出击提示。不继续出击。', True),
    'friend_step': ('处理一次好友申请', '按 BBC 设置结束或申请。若要真实发送，会提示助战从者并复核同一玩家。', True),
    'support_exit': ('退出失效支援提示', '只关闭已确认的失效提示，不选择关卡。', True),
    'quest_step': ('进入核对后的关卡', '只点一次已核对的标记或指定的完整关卡卡片，停在下一页。', True),
    'relaunch_step': ('重登推进一步', '仅点一次加载、标题、公告、友情点数或指引页，不处理续战选项。', True),
    'ai_step': ('DeepSeek 实测恢复一步', '先确认发送处理后的游戏画面。仅允许本机能复核的建议，另行确认后最多点击一次。', True),
}


def _switch(value):
    return {1: '开', '1': '开', 0: '关', '0': '关'}.get(value, '未读到') if isinstance(value,(str,int)) else '未读到'


def _mark(frame, action, log, show):
    title, point = action
    log(f'预览 · {title}，游戏坐标 ({point[0]}, {point[1]})，未点击。')
    show(frame, point)


def _interruption(a, log):
    # 测试器仅使用模板和文字轮廓，不启动外部 OCR 程序。
    templates = rv._templates(rv.MAA)
    small = cv2.cvtColor(cv2.resize(a, (640, 360), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    def score(key):
        return rv._match(a, small, templates[key])
    end, lost, retry = score('exit'), score('lost'), score('retry')
    def fmt(value):
        return f'{value:.1%}' if value else '未命中'
    log(f'弹窗核对 · 退出按钮 {fmt(end)}，支援失效文字 {fmt(lost)}，网络重试 {fmt(retry)}。')
    if end:
        fallback=lost or rv.lost_strokes(a,templates['lost'])
        if fallback:
            if not lost:log('已通过失效提示的四段文字轮廓和退出按钮复核。')
            return rv.exit_dialog(a,end,fallback)
        return rv._reply('disconnect', '普通退出弹窗，未同时找到支援失效文字，保留原画面。', end)
    if retry:
        return rv._reply('disconnect', '网络重试按钮，需核对服务器或网络。', retry)
    return None


def _battle(frame, cfg, log, show, friends=False):
    a = frame[1]
    result = rv.friend_prompt(a) or _interruption(a, log) or rv.detect_frame(a)
    kind = result['kind']
    log(f"识别 · {RESULTS.get(kind, kind)}，{result['evidence']}。")
    if result.get('score'):
        log(f"匹配分数 · {result['score']:.1%}")
    if friends or kind == 'friend':
        setting = _switch(cfg.get('addFriend'))
        log('BBC 第一标签页 · 自动加好友 ' + setting)
        if kind != 'friend':
            log('当前未出现好友申请页，未推断申请状态。')
            return
        log('好友申请 · ' + ('对方已满' if result.get('limit_reached') else '已申请' if result.get('already_sent') else '可申请'))
        if setting == '未读到' and not (result.get('limit_reached') or result.get('already_sent')):
            log('未读取到 BBC 申请设置，无法决定是否申请。')
            return
        action = nav.friend_action(result, setting == '开')
        if action:
            _mark(frame, action, log, show)
        else:
            log('未核对到所需按钮，不能定位。')
        return
    log('结算依据 · ' + ('命中结算标记' if result.get('proof') else '没有足够标记') +
        '。实际局数还需本局战斗记录和去重检查，本次不记账。')
    if result.get('proof'):
        if kind == 'loot' and result.get('next_center'):
            _mark(frame, ('战利品下一步', result['next_center']), log, show)
        elif kind == 'repeat' and result.get('close_center'):
            _mark(frame, ('关闭连续出击提示', result['close_center']), log, show)


def _reward(dev, frame, log, show, authorize, act):
    a = frame[1]
    action = nav.bond_card_action(a)
    if not action:
        if act:
            raise RuntimeError('未命中升绊、羁绊礼装展示或详情，未点击。')
        if rv.bond_summary(a):
            log('当前为牵绊汇总页，可检查各列 MAX。单张奖励操作不处理汇总页。')
        elif nav.award_prompt(a) or nav.experience_page(a):
            log('当前为御主经验或报酬提示，单张奖励操作不处理该页。')
        else:
            log('未识别到升绊奖励、礼装展示或详情。')
        return
    title, point = action
    why = {nav.BOND_UP:'升绊文字与结果标题或升级图形', nav.CE_SHOW:'触屏提示和礼装类别',
           nav.CE_INFO:'返回键、详情、技能和礼装标记'}
    require(title in why, '奖励形式未知，未点击。')
    log('奖励识别 · 已核对' + why[title] + '。单张奖励不能独立证明一局已结算。')
    _mark(frame, action, log, show)
    if not act:
        return
    require(not frame[2] and not _interruption(a, log), '检测到其他页面或弹窗，未点击。')
    authorize(f'请确认此页来自已结束的战斗。将执行「{title}」，只点击一次，不继续下一场。')
    current = dev.snap()
    require(not current[2] and nav.bond_card_action(current[1]) == action
            and not _interruption(current[1], log), '确认期间奖励页发生变化，未点击。')
    log('二次取帧 · 奖励类型和坐标一致，调用手帐单张奖励任务。')
    require(nav.BondCardTask().step(dev, current[1], action), '已取消本次奖励操作。')
    after = dev.snap()
    show(after)
    nxt = nav.bond_card_action(after[1])
    log('点击后 · ' + (('仍有奖励标记，下一步为「' + nxt[0] + '」') if nxt else '未见单张奖励标记') +
        '。已结束本次测试，不连点。')


def _caps(a, cfg, log):
    setting = _switch(cfg.get('fullFriendshipStop'))
    log('BBC 第一标签页 · 满绊停止 ' + setting)
    support = cfg.get('assistIdx')
    require(type(support) is int and support in range(6), 'BBC 助战位置无效，无法换算结算列。')
    own = [n for n in range(1,7) if n != support+1]
    raw = cfg.get('ignoreFriendship')
    ignored = str(raw) if isinstance(raw, (str, int)) else None
    valid = ignored is not None and all(c in '12345' for c in ignored)
    log(f'排除第 {support+1} 位助战，结算第 1–5 列依次对应游戏站位 ' + '、'.join(map(str, own)) + '。')
    if valid:
        log('BBC 配置忽略的结算列 · ' + ('、'.join(sorted(set(ignored))) or '无'))
    else:
        log('未读到有效的忽略列设置，不能推断监测范围。')
    if not rv.bond_summary(a):
        log('当前未核对到牵绊汇总标题和底部提示，跳过 MAX 匹配。')
        return
    refs = stagegoals.templates(rv.MAA, 'jbMax')
    for col, slot in enumerate(own, 1):
        x = 85 + int(222.6 * (col - 1))
        hit = stagegoals.matches(a[481:567, x+3:x+217], refs)
        state = ('未开启' if setting == '关' else '未知' if setting != '开' or not valid
                 else '忽略' if str(col) in ignored else '监测')
        log(f'第 {col} 列 · 游戏第 {slot} 位 · BBC {state} · ' + ('命中 MAX' if hit else '未命中 MAX'))
    log('这是当前 BBC 设置和单帧结果。实际周回可按分段目标临时调整监测列，MAX 需要连续两帧确认。')


def _named_action(frame,name):
    _,a,page=frame
    target=questguard.card_name(name)
    require(target and not page,'请停在关卡列表并填写完整名称和难度。')
    point=questguard.named(questguard.scan(a,target),target)
    require(point,'未找到唯一的「'+target+'」。请把完整卡片滚动到屏幕内并核对难度。')
    return '方案关卡 · '+target,point


def _route(frame, log, show):
    _, a, page = frame
    if page or nav.assist_page(a):
        log('当前已在' + (PAGES.get(page, '编队页') if page else '助战选择页') + '，无需定位地图。')
        return
    hit = nav.last_quest(a, {})
    if hit:
        require(240 < hit[0] < 1080 and 96 < hit[1] < 640, '卡片标记位于回关可用区域之外，未定位。')
        log('回关 · 找到唯一的「上次执行」关卡卡片。')
        _mark(frame, ('上次执行的关卡', hit), log, show)
        return
    log('回关 · 未找到完整关卡卡片，继续检查活动地图标记。')
    hit = nav.last_map(a)
    if hit:
        _mark(frame, ('地图上次挑战节点', hit), log, show)
        log('进入节点后还需再次寻找关卡卡片。')
    else:
        log('没有唯一可用的上次挑战标记，不能确定原关卡。')


def _reentry(frame, log, show):
    a = frame[1]
    if relaunch.battle_prompt(a):
        log('命中原战续接文字和两个按钮。实际续战需核对中断记录、未结算局号及是否存在待核实进度。')
        return True
    entry = relaunch.known(a, {})
    if entry:
        _mark(frame, entry, log, show)
        return True
    return False


def _recovery(frame, mode, log, show):
    _, a, page = frame
    if mode == 'ai_preview':
        opts = ds.settings()
        opts = opts if isinstance(opts, dict) else {}
        log('AI 辅助恢复 · ' + ('已启用' if opts.get('enabled') is True else '未启用') +
            ' · ' + ('检测到本机凭据配置' if opts.get('sealed') or 'DEEPSEEK_API_KEY' in os.environ else '未检测到凭据配置'))
        log('仅演示本地候选判断。本次没有解密、发送截图或调用模型，无法验证网络与密钥有效性。')
    if mode == 'relaunch_state':
        log('国服当前在前台，仅检查重登和续战页面。单帧不能确认此前是否闪退。')
        if not _reentry(frame, log, show):
            log('未命中加载、标题页、公告或续战提示。')
        return
    if mode == 'ai_preview' and _reentry(frame, log, show):
        return
    blocked = _interruption(a, log)
    if blocked:
        log(blocked['evidence'])
        if blocked['kind'] == 'support_lost':
            log('恢复候选 · 退出失效提示，再定位原关卡并交回 BBC 选择助战。当前局不能因此记账。')
            _mark(frame, ('退出支援失效提示', (640,561)), log, show)
        return
    if mode == 'support_lost':
        log('当前为助战选择页。' if nav.assist_page(a) else '未同时命中失效文字和退出按钮，不能认定支援失效。')
        return
    if mode == 'ai_preview':
        if action := nav.bond_card_action(a):
            _mark(frame, action, log, show)
            return
        if page in ('sv','ce','reward') or filters.sv_dialog(a):
            log('恢复候选 · 重新检查列表尺寸或筛选状态，需根据实际超时步骤决定。')
            return
        if rv.detect_frame(a)['kind'] != 'unknown':
            log('命中战斗、结算或操作提示，交给对应的专用流程，跳过地图恢复。')
            return
    _route(frame, log, show)


_AFTER_BATTLE = {'确认已结算的牵绊页','确认已结算的经验页','领取已结算的报酬',
                 '战利品下一步','关闭连续出击提示'}
_QUEST = {'上次执行的关卡','地图上次挑战标记'}
_LOGIN = {'加载完成','标题页','游戏公告','友情点数','游玩指引'}


def _one_action(frame,mode,log):
    _,a,page=frame
    require(not page and not apguard.panel(a) and not relaunch.battle_prompt(a),
            '当前为编队、补给或续战页面，未操作。')
    blocked=_interruption(a,log)
    if mode=='support_exit':
        require(blocked and blocked['kind']=='support_lost','没有同时命中失效支援文字和退出按钮，未操作。')
        return '退出支援失效提示',(640,561)
    require(not blocked and not nav.assist_page(a),'存在中断弹窗或已到助战页，未操作。')
    if mode=='relaunch_step':
        item=relaunch.known(a,{})
        require(item and item[0] in _LOGIN,'没有可单独推进的加载、标题或公告界面。')
        return item
    item=nav._action(a,{},mode=='quest_step')
    if mode=='quest_step':
        require(item and item[0] in _QUEST,'未核对到唯一上次挑战标记。')
    else:
        require(item and item[0] in _AFTER_BATTLE,'未找到可单独推进的结算页。升绊或礼装请用单张奖励测试。')
        if item[0]=='关闭连续出击提示':
            require(item[1][0]<600,'没有核对到左侧关闭按钮。')
    return item


def _after(dev,frame,log,show):
    time.sleep(.72)
    after=dev.snap()
    show(after)
    changed=cv2.absdiff(frame[1],after[1]).mean()>4
    log('操作后 · '+('检测到画面变化。' if changed else '画面尚未明显变化。')+'本次测试结束，不重试、不记局。')


def _single(dev,frame,resolve,log,show,authorize,ai=False):
    action=resolve(frame)
    title,point=action
    _mark(frame,action,log,show)
    prefix='AI 建议已通过本地复核。' if ai else ''
    authorize(f'{prefix}执行「{title}」，点击 ({point[0]}, {point[1]}) 一次后停止。'
              '请核对预览位置。不会发起新战斗。')
    dev.guard()
    current=dev.snap()
    require(resolve(current)==action,'确认期间页面或目标已变化，未点击。')
    if title=='上次执行的关卡':
        require(questguard.same_marker(questguard.sample(frame[1],point),questguard.sample(current[1],point)),
                '关卡标记亮度或位置不稳定，未点击。')
        x,y=point
        require(cv2.absdiff(frame[1][y-37:y+5,x-120:x+180],current[1][y-37:y+5,x-120:x+180]).mean()<12,
                '关卡卡片在确认期间发生变化，未点击。')
    require(not dev.cancelled() and (not ai or ds.enabled()),'已取消操作。')
    log(f'复核 · 「{title}」和坐标一致，点击一次。')
    dev.run('shell','input','tap',*point)
    _after(dev,current,log,show)


def _friend_step(dev,cfg,frame,log,show,authorize):
    _,a,page=frame
    require(not page and not _interruption(a,log),'页面或弹窗不符，未处理好友申请。')
    setting=_switch(cfg.get('addFriend'))
    result=rv.friend_prompt(a) or rv.detect_frame(a)
    require(result['kind']=='friend' and (result.get('already_sent') or result.get('limit_reached')
            or setting!='未读到'),'未核对到好友申请页面或有效的 BBC 设置。')
    add=setting=='开'
    action=nav.friend_action(result,add)
    require(action,'申请按钮不完整，未操作。')
    _mark(frame,action,log,show)
    if action[0]=='按 BBC 设置申请好友':
        # 仅识别从者名。昵称、头像留在游戏画面中，不写入测试日志。
        labels=lantern.read(a,[[531,414,836,455]])
        names={ds.norm(s['name']):s['name'] for s in filters.index().values()}
        member=names.get(ds.norm(labels[0][0])) if labels and labels[0][1]>=.9 else None
        require(member,'未能核对助战从者姓名，未发送申请。')
        authorize(f'BBC 已开启自动加好友。确认向截图中提供「{member}」的这位玩家发送真实好友申请？'
                  '这会产生一条对外申请，请先核对截图中的玩家。')
    else:
        authorize(f'执行「{action[0]}」。只点击左侧结束，不发送好友申请。')
    dev.guard()
    require(not dev.cancelled(),'已取消。')
    require(nav.handle_friend(dev,a,action[0]=='按 BBC 设置申请好友',set()),'好友申请页已变化，未操作。')
    _after(dev,frame,log,show)


def _ai_action(frame,answer,name,log):
    _,a,page=frame
    action=answer['action']
    require(not page and not apguard.panel(a) and not relaunch.battle_prompt(a) and not nav.assist_page(a),
            '当前为编队、补给、续战或助战页，忽略建议。')
    if action=='exit':
        return _one_action(frame,'support_exit',log)
    if action=='next':
        if reward:=nav.bond_card_action(a):
            require(not _interruption(a,log),'奖励被弹窗遮挡，未操作。')
            return reward
        return _one_action(frame,'battle_step',log)
    if action=='close':
        label,point=_one_action(frame,'relaunch_step',log)
        require(label in ('游戏公告','游玩指引','友情点数'),'没有可关闭的普通提示。')
        return label,point
    if action in ('quest','map','node','chapter'):
        require(name,'回关操作需指定目标关卡名。')
    require(action in ('quest','map','notice','node','chapter'),'该建议不能交由本机单步执行。')
    require(not _interruption(a,log),'检测到中断弹窗，未操作。')
    point=ds.local_point(a,answer,{'name':name})
    if action in ('quest','map'):
        label,actual=_one_action(frame,'quest_step',log)
        expected='上次执行的关卡' if action=='quest' else '地图上次挑战标记'
        require(label==expected and actual==point,'AI 建议与本机标记不一致。')
        return label,actual
    return ds.ACTIONS[action],point


def _ai_step(dev,frame,req,log,show,authorize):
    require(ds.enabled(),'请先在 DeepSeek 设置中启用 AI 辅助恢复并保存。')
    require(not frame[2] and not rv.friend_prompt(frame[1]) and not nav.assist_page(frame[1])
            and not apguard.panel(frame[1]) and not relaunch.battle_prompt(frame[1]),
            '不上传编队、好友、助战、补给或续战画面，请使用对应专用模块。')
    name=(getattr(req,'quest','') or '').strip()
    require(len(name)<=100 and not re.search(r'[\x00-\x1f]|sk-|https?://|bearer\s|api.?key',name,re.I),
            '请只填写完整关卡名称，不能填写密钥或链接。')
    scope='完整国服游戏截图' if ds.full_game_frame(ds.settings()) else '遮挡后的国服游戏截图'
    authorize('将本次预览的'+scope+'和所填关卡名发送给 DeepSeek 判断一次，'
              '可能仍包含游戏信息，并会使用 API 额度。请核对截图后再同意。实际点击前另行确认。')
    dev.confirmed=False
    require(ds.enabled() and not dev.cancelled(),'已取消调用。')
    target=questguard.card_name(name)
    point=questguard.named(questguard.scan(frame[1],target),target) if target else None
    # 确认框等待期间用户可能手动启动 BBC。两个图片请求共用此检查。
    def check_idle():
        require(not dev.cancelled() and ds.enabled(),'已取消调用。')
        require(getattr(dev,'bbc_active',False) is not True,'BBC 正在执行，未发送游戏画面。')
        dev.guard()
    check_idle()
    if point:
        x,y=point
        log('本机已读到唯一的「'+target+'」，仅送出目标卡片核对。')
        confirmed=ds.confirm_card(frame[1][y-70:y+67,x-307:x+295],before_send=check_idle)
        require(questguard.card_name(confirmed)==target,'DeepSeek 未能复核目标关卡，未点击。')
        log('DeepSeek 已核对完整关卡名和难度。')
        return _single(dev,frame,lambda f:_named_action(f,name),log,show,authorize,ai=True)
    stage='支援失效回关' if name and nav.last_quest(frame[1],{}) else '结算回关'
    log('DeepSeek · 正在请求一次画面判断，等待本机复核。')
    try:
        answer=ds.decide(frame[1],name,stage,before_send=check_idle)
    except Exception:
        raise RuntimeError('DeepSeek 请求失败，请核对连接、密钥以及模型的图片支持。未点击。') from None
    require(not dev.cancelled() and ds.enabled(),'AI 判断已取消。')
    action=answer.get('action') if type(answer) is dict else None
    require(type(action) is str and action in ds.ACTIONS,'未识别到允许的 AI 动作，未点击。')
    log('DeepSeek · 建议'+ds.ACTIONS[action]+'。')
    if action not in ('exit','next','close','quest','map','notice','node','chapter'):
        log('该建议仅供查看，不执行点击。')
        return
    resolve=lambda f:_ai_action(f,answer,name,log)
    # 只允许复核原请求图片中存在且仍可见的本地操作。
    try:
        suggestion=resolve(frame)
        dev.guard()
        fresh=dev.snap()
        require(resolve(fresh)==suggestion,'等待 AI 期间画面已变化，未操作。')
    except RESOURCE_ERRORS:
        raise RuntimeError('AI 建议未通过当前页面和本地操作复核，未点击。') from None
    show(fresh)
    _single(dev,fresh,resolve,log,show,authorize,ai=True)


def run(dev, cfg, frame, req, log, show, authorize):
    mode = req.mode
    require(mode in ACTIONS, '未知战斗或恢复测试。')
    require(getattr(frame[1], 'shape', ()) == (720,1280,3) and frame[1].dtype == np.uint8,
            '请提供完整的 1280×720 国服游戏画面。')
    log('开始检查 · ' + ACTIONS[mode][0])
    try:
        if mode in ('quest_route','quest_step','ai_preview') and getattr(req,'quest','').strip() and (mode!='ai_preview' or questguard.scan(frame[1],questguard.card_name(req.quest))):
            if mode=='quest_step':
                _single(dev,frame,lambda f:_named_action(f,req.quest),log,show,authorize)
            else:
                _mark(frame,_named_action(frame,req.quest),log,show)
        elif mode in ('battle_step','support_exit','quest_step','relaunch_step'):
            _single(dev,frame,lambda f:_one_action(f,mode,log),log,show,authorize)
        elif mode=='friend_step':
            _friend_step(dev,cfg,frame,log,show,authorize)
        elif mode=='ai_step':
            _ai_step(dev,frame,req,log,show,authorize)
        elif mode in ('battle_frame','friends'):
            _battle(frame, cfg, log, show, mode == 'friends')
        elif mode in ('bond_rewards','reward_step'):
            _reward(dev, frame, log, show, authorize, mode == 'reward_step')
        elif mode == 'bond_caps':
            _caps(frame[1], cfg, log)
        else:
            _recovery(frame, mode, log, show)
    except RuntimeError:
        raise
    except RESOURCE_ERRORS as exc:
        raise RuntimeError('无法完整读取本机国服识别资源，请检查 BBC 目录和模板。') from exc
