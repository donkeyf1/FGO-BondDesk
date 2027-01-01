"""实机单项任务。使用独立检查和逐次确认的操作入口，不启动周回。"""
from dataclasses import dataclass
import json
import time
from pathlib import Path
import zipfile

import cv2
import cardlayout
import cevision
import device
import engine
import filters
import frameio
import gear
import lineup
import runner
import live_journal
import live_flow
import live_pairs
import live_resources
import live_recovery
import live_suite
from device import require
from live_connection import LiveConnection

# 名称、说明、是否需要逐次确认。只读入口只使用禁止 input 的 LiveDevice。
ACTIONS = {
    'page': ('识别当前页面', '读取 1280×720 游戏截图，显示页面类型、列表尺寸和可用的测试。', False),
    'script': ('检查 BBC 脚本', '读取第一标签页，分析技能、换人依赖、助战和固定站位。', False),
    'team': ('读取六个站位', '在队伍确认或编制页识别从者、助战和当前可见的礼装。', False),
    'rewards': ('识别战斗与奖励', '对当前画面判断战斗、结算、升绊和礼装等奖励，不点击领取。', False),
    'supply': ('识别补给与满仓', '识别当前画面的 AP、库存或强化相关提示。只报告识别结果。', False),
    'size': ('调整卡片尺寸', '从者列表切到小图，礼装列表切到中图。只调整当前列表的显示尺寸。', True),
    'filter': ('测试从者筛选', '停在从者选择列表。按目标职阶和星级重置筛选，不选择从者。', True),
    'locate': ('定位从者，不选中', '停在从者选择列表。先找当前页，再按需筛选和翻页，标出命中位置。', True),
    'swap': ('交换两个站位', '停在队伍确认页。实际拖动并保存调位，保护助战和脚本依赖位置。', True),
    'replace': ('替换一名从者', '从队伍确认页打开指定位置，筛选并换入目标。停在编制结果页，不额外保存整队。', True),
    'ce': ('定位礼装，不装备', '先打开通常或报酬提升礼装列表。勾选牵绊点数提升并翻页，标出满破卡。', True),
    'master': ('切换御主服', '在队伍确认页按当前 BBC 脚本切换御主装备。', True),
    'compare': ('只读对比方案', '在队伍确认页对比所选分段的从者和礼装。使用当前 BBC 脚本，不启动战斗。', False),
    'apply': ('执行本段换队', '按选中段调位、换人、换礼装并保存。按 BBC 要求恢复固定从者，保留助战，不切换脚本，不出击。', True),
}
SERVANT = {'filter', 'locate', 'replace'}
PLAN = {'compare', 'apply'} | live_flow.PLAN | live_pairs.PLAN
SERVANT.update(live_resources.SERVANT | live_pairs.SERVANT)
EXTRA = {k:m for m in (live_resources, live_recovery, live_flow, live_pairs) for k in m.ACTIONS}
for m in (live_resources, live_recovery, live_flow, live_journal, live_suite, live_pairs):
    assert not ACTIONS.keys() & m.ACTIONS.keys()
    ACTIONS.update(m.ACTIONS)
ACTIONS['pick_assist']=('仅选助战，停在队伍确认页','停在助战列表。按 BBC 第一标签页只选助战，等待进入队伍确认页，最多两分钟。',True)
GROUPS = [
    ('画面与运行日志',['page','monitor','watch','recent','sync_data']),
    ('BBC 联动',['script',*live_flow.GROUPS[0][1],'pick_assist','bind_one']),
    ('从者与站位',['team','size_view','filter_view','locate_view','replace_view','size','filter','locate','swap','replace']),
    ('礼装与整队',['ce_view','master_view','compare','ce','master','apply']),
    ('分段周回',[*live_flow.GROUPS[1][1],'bind_slots','bind_many','bind_caps']),
    ('补给与道具',['supply',*live_resources.GROUPS[0][1]]),
    ('满仓与种火',['full_view','full_manage','ember_view','ember_layout_view','ember_layout','ember_filter',
               'ember_preview_view','ember_preview','training_view','training_detail']),
    ('梦火开放',['lantern_view','lantern_detail']),
    ('战斗与结算',['rewards',*live_recovery.GROUPS[0][1]]),
    live_recovery.GROUPS[1],
    ('离线回归',list(live_suite.ACTIONS)),
]
PAIRS={**live_pairs.PAIRS,**live_resources.PAIRS,**live_recovery.PAIRS}
MENU=[(name,[k for k in keys if not ACTIONS[k][2]]) for name,keys in GROUPS]
assert all(not ACTIONS[k][2] and ACTIONS[op][2] for k,op in PAIRS.items())
assert {k for k,v in ACTIONS.items() if v[2]}==set(PAIRS.values())


@dataclass(frozen=True)
class Request:
    mode: str
    serial: str = ''
    target: str = ''
    src: int = 1
    dst: int = 2
    step: dict | None = None
    steps: tuple = ()
    feeds: tuple = ()
    quest: str = ''


def encode(image):
    ok, data = cv2.imencode('.png', image, [cv2.IMWRITE_PNG_COMPRESSION, 2])
    require(ok, '无法生成画面预览。')
    return data.tobytes()


def catalog():
    return json.JSONDecoder().raw_decode((cevision.PLANNER/'catalog.js').read_text('utf-8-sig').split('=',1)[1].lstrip())[0]


def target_name(sid):
    s = filters.index().get(str(sid))
    require(s, '请在从者列表选择目标。')
    return s['name']


def summary(step):
    rows = [f"第 {step['start']}–{step['end']} 局"+(' · 计划使用茶壶' if step.get('tea') else '')]
    for n, slot in enumerate(step['slots'], 1):
        if not slot['id']:
            rows.append(f"{n}  {slot['name'] or '空位'}")
        else:
            text = slot['name'] + '  /  ' + (slot['ce'] or '卸下通常礼装')
            if slot['grand']:
                text += '  /  ' + slot['grand']
            rows.append(f'{n}  {text}')
    return '\n'.join(rows)


def export_report(path, logs, images, attach=False, events=None):
    """仅导出面板里的消息和玩家勾选的游戏截图，不遍历桌面或手帐记录。"""
    with zipfile.ZipFile(Path(path), 'w', zipfile.ZIP_DEFLATED) as f:
        f.writestr('实机测试记录.txt', ('\n'.join(logs)+'\n').encode('utf-8-sig'))
        if events is not None:
            if not attach:
                events=[{k:v for k,v in item.items() if k!='file'} for item in events]
            f.writestr('操作时间线.jsonl',''.join(json.dumps(e,ensure_ascii=False)+'\n' for e in events))
            f.writestr('打开测试报告.html',live_journal.html_report(events,attach))
        if attach:
            for i, png in enumerate(images, 1):
                f.writestr(f'游戏画面-{i:02}.png', png)


class Session:
    def __init__(self, log, cancelled, show, confirm, connection=None, evidence=None):
        self.log, self.cancelled, self.show, self.confirm = log, cancelled, show, confirm
        self.evidence=evidence
        self.link = connection or LiveConnection(log,cancelled,evidence=evidence)

    def _test_context(self,req):
        """仅记录测试项对应的站位、图鉴和分段，不记录导入原文或 AI 输入。"""
        if self.evidence is None:return
        from live_connection import record
        from live_plan import _tables
        info=dict(mode=req.mode,active=ACTIONS[req.mode][2])
        positions=('src','dst') if req.mode=='swap' else ('src',) if req.mode in ('replace','replace_view') else ()
        for key in positions:
            number=getattr(req,key)
            if type(number) is int and number in range(1,7):info[key]=number
        try:
            if req.mode in SERVANT or req.mode in ('ce','ce_view') or req.mode in PLAN:
                people,ces,_=_tables()
                def person(value):
                    if type(value) not in (int,str) or not str(value).isdecimal():return None
                    return people.ids.get(int(value))
                names={c['name'] for c in ces.ids.values()}
                cards=names|{n+runner.MLB for n in names}
                if req.mode in SERVANT:
                    entry=person(req.target)
                    if entry:info['targetId']=entry['id']
                elif req.mode in ('ce','ce_view'):
                    if req.target in names:info['targetCE']=req.target
                elif req.step:
                    for key in ('start','end'):
                        n=req.step.get(key)
                        if type(n) is int and 1<=n<=999999:info[key]=n
                    team=[]
                    for row in req.step.get('slots',())[:6]:
                        p=person(row.get('id'))
                        name=p['name'] if p else '助战' if row.get('name')=='助战' else '未知'
                        item=dict(id=p['id'] if p else 0,name=name)
                        for field in ('ce','grand'):
                            card=row.get(field)
                            item[field]=card if card in cards else '未匹配' if card else ''
                        team.append(item)
                    info['team']=team
        except (OSError,KeyError,ValueError,AttributeError,IndexError,TypeError):
            self.log('诊断 · 本机图鉴无法完成参数归一化。')
        record(self.evidence,self.log,'detail',info)

    def _authorize(self, dev, req, detail):
        require(ACTIONS[req.mode][2] and dev.active, '只读任务不能操作设备。')
        self.log('确认 · '+detail)
        require(self.confirm(ACTIONS[req.mode][0], detail), '已取消，未执行。')
        require(not self.cancelled(), '已停止测试。')
        dev.guard()
        dev.confirmed=True
        self.log('确认 · 玩家已同意，BBC 空闲、配置和前台已再次检查。')

    def _show(self, frame, point=None):
        raw,image,_ = frame
        # 取帧时已校验并解码 PNG，未标注的预览沿用原始字节，反馈包可直接按哈希去重。
        if not point and isinstance(raw,bytes) and raw.startswith(frameio.PNG):
            self.show(raw)
            return
        if point:
            image = image.copy()
            point = tuple(map(int, point))
            cv2.circle(image, point, 42, (255,255,255), 5, cv2.LINE_AA)
            cv2.circle(image, point, 38, (10,162,255), 5, cv2.LINE_AA)
        self.show(encode(image))

    def run(self, req):
        import live_inspect
        require(req.mode in ACTIONS, '不支持的测试项。')
        started = time.monotonic()
        active = ACTIONS[req.mode][2]
        self._test_context(req)
        if req.mode in live_suite.ACTIONS:
            return live_suite.run(req.mode,self.log,self.cancelled)
        if req.mode in live_journal.LOCAL:
            if self.evidence is not None:
                return live_journal.local(req.mode,self.log,self.cancelled,evidence=self.evidence)
            return live_journal.local(req.mode,self.log,self.cancelled)
        if req.mode in PLAN:
            require(req.step is not None,'请先点击「自定义编队」或导入已有队伍，选择要验证的区间。')
        trace=live_journal.Trace(self.log,self._show,evidence=self.evidence)
        self.log('准备 · '+ACTIONS[req.mode][0]+' · '+('操作前单独确认' if active else '只读')+' · 正在检查任务锁与 BBC')
        with engine.exclusive(), trace.during():
            dev, cfg = self.link.connect(req.serial, active=active)
            dev.ds_quest = None
            dev.observer = trace
            dev.confirmed = False
            self.log(f'BBC 第一标签页 · {dev.transport} · 助战第 {dev.support} 位')
            frame = dev.snap()
            self._show(frame)
            try:
                if req.mode in EXTRA:
                    EXTRA[req.mode].run(dev,cfg,frame,req,self.log,self._show,lambda msg:self._authorize(dev,req,msg))
                elif req.mode=='monitor':
                    live_journal.monitor(dev,cfg,frame,self.log,self.cancelled,self._show)
                elif req.mode=='pick_assist':
                    import navigation
                    require(navigation.assist_page(frame[1]),'请先打开助战选择列表。')
                    self._authorize(dev,req,'由 BBC 按第一标签页设置选择一次助战，到队伍确认页停止。')
                    deadline=time.monotonic()+120
                    original=dev.cancelled
                    try:
                        dev.observe_support=True
                        dev.cancelled=lambda: original() or time.monotonic()>=deadline
                        self._show(navigation._select_support(dev,{},cfg))
                    except RuntimeError as exc:
                        if str(exc)=='已请求暂停。' and not original() and time.monotonic()>=deadline:
                            raise RuntimeError('BBC 选助战已等待 120 秒，测试超时。请核对普通或冠位助战模式、礼装及满破要求。未发送出击指令。') from None
                        raise
                    finally:
                        dev.observe_support=False
                        dev.cancelled=original
                elif not active and req.mode not in PLAN:
                    for text in live_inspect.inspect_frame(frame, cfg, req.mode):
                        self.log(text)
                elif req.mode in PLAN:
                    self._plan(dev, cfg, frame, req)
                elif req.mode in ('swap','replace','master'):
                    self._team(dev, cfg, frame, req)
                else:
                    self._list(dev, frame, req)
            except Exception as exc:
                if active and not self.cancelled() and str(exc)!='已取消，未执行。':
                    if not trace.failed_capture:
                        trace._record('incident','操作异常',f'实操在取帧 #{trace.index} 后中断。下次取帧为异常后复查。')
                    try:
                        # 实机取帧再次核实国服前台。先保存原图，复拍失败不替换最初异常。
                        self._show(dev.snap())
                    except Exception:
                        self.log('中断后未能再次取帧，已保留上一次截图。')
                raise
        self.log(f'测试结束 · {time.monotonic()-started:.1f} 秒 · 识别 {trace.index} 帧 · 手帐输入 {getattr(dev,"inputs",0)} 次 · 未发出战斗指令')

    def _plan(self, dev, cfg, frame, req):
        require(frame[2]=='confirm', '请先停在队伍确认页。')
        require(req.step is not None, '请先点击「自定义编队」或导入已有队伍，选择要验证的区间。')
        step = dict(req.step, _fixed=sorted(lineup.references(cfg)), _own_only=True,
                    _strict_slots=True, _forms_ok=True, _ds_quest=None, _ce_session={})
        slots, _, support = runner.targets(step,cfg)
        runner.verify_positions(step['slots'],slots,support)
        # 仅在目标逐位符合当前 BBC 脚本后，整段编队才可把缺失的固定从者换回来。
        step['_switch']=True
        self.log(summary(step))
        apply = req.mode == 'apply'
        if apply:
            self._authorize(dev, req, summary(step) +
                '\n\n会将固定位置恢复为 BBC 要求的从者。请核对形象和助战位。空礼装栏会卸装，调位和整队可能分别保存。\n确认只执行此段换队？')
        result = runner.prepare(step,cfg,self.log,self.cancelled,apply=apply,session_device=dev)
        if result['same']:
            self.log('已匹配当前分段。' if not apply else '换队完成，已复核站位和礼装。')
        else:
            self.log('当前队伍与该段有差异，未作更改。')
        if apply:
            self._show(dev.snap())

    def _team(self, dev, cfg, frame, req):
        require(frame[2]=='confirm','请回到游戏队伍确认页，再测试此项。')
        if req.mode=='master':
            name,_=gear.resources(cfg.get('master_equip'))
            self._authorize(dev, req, f'将游戏御主服切换到「{name}」。')
            gear.master(dev,cfg)
            self._show(dev.snap())
            return
        protected = set(lineup.references(cfg)) | {dev.support}
        dev.mutable = tuple(i for i in range(1,7) if i not in protected)
        require(req.src in dev.mutable, '来源位置是助战或战斗脚本依赖位置，未操作。')
        ids = device.roster(frame[1], dev.support, True)
        def label(pos):
            return filters.index().get(str(ids[pos-1]),{}).get('name', str(ids[pos-1]))
        if req.mode == 'swap':
            require(req.dst in dev.mutable and req.src != req.dst, '请选择两个不同、可轮换的自有位置。')
            self._authorize(dev,req,f'将第 {req.src} 位「{label(req.src)}」与第 {req.dst} 位「{label(req.dst)}」交换并保存。')
            final,_=dev.reorder(frame,ids,[(req.src,req.dst)])
        else:
            name = target_name(req.target)
            require(req.target not in ids, '目标已在队内。需要改变位置时请选择交换站位。')
            self._authorize(dev,req,f'第 {req.src} 位「{label(req.src)}」换为「{name}」。\n会改变编队和筛选，可能影响该位礼装。请在游戏确认最终结果。')
            final=dev.servant(frame,req.src,req.target)
        self._show(final)

    def _list(self, dev, frame, req):
        mode, kind = req.mode, frame[2]
        require(kind in cardlayout.TARGET, '请先打开游戏内的从者或概念礼装选择列表。')
        detail = ACTIONS[mode][1]
        if mode in SERVANT:
            require(kind == 'sv', '请先打开从者选择列表。')
            detail += '\n目标从者为「' + target_name(req.target) + '」 · ' + filters.options(req.target)[1]
        elif mode == 'ce':
            require(kind in ('ce','reward'), '请先打开通常或报酬提升礼装列表。')
            require(req.target and req.target in {c['name'] for c in catalog()['ces']}, '请先选择礼装。')
            detail += '\n目标礼装为「' + req.target + '」。'
        else:
            require(mode=='size','操作类型不支持。')
        self._authorize(dev, req, detail+'\n尺寸和筛选设置可能保留在游戏中。')
        page = dev.wait((kind,),limit=3)
        point = None
        if mode=='filter':
            page=filters.servants(dev,page,req.target)
        elif mode=='locate':
            page,point=dev.find_servant(page,req.target)
        elif mode=='ce':
            page=filters.equips(dev,page)
            def match(p):
                hits=cevision.find_ce(p[0],req.target+runner.MLB)
                return hits[0] if hits else None
            page,hit=runner._scan_cards(dev,page,match,'实测礼装定位')
            require(hit is not None, '筛选列表未找到这张满破礼装，请核对是否持有和筛选条件。')
            point=(hit['x'],hit['y'])
            self.log('礼装状态 · ' + ('当前装备' if hit.get('current') else '装备中' if hit.get('equipped') else '可见'))
        if point:
            self.log(f'已定位 · 游戏坐标 {point[0]}, {point[1]}，未点击目标。')
        self.log(cardlayout.LABEL[kind] + '列表 · ' + str(cardlayout.size(page[1])) + '图')
        self._show(page,point)
