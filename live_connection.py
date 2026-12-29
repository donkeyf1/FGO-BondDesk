"""实机测试器的连接边界。只读取本机 BBC 联动信息，只在国服前台取帧。"""
import bbc_assist
import bridge
import deskcfg as dc
import device
import emulators as em
import frameio
import re
import time
from device import require


def record(evidence,log,method,*args):
    """诊断记录失败时保留原测试结果，也不把底层路径或返回数据写进日志。"""
    callback=getattr(evidence,method,None)
    if callback is None:return
    try:callback(*args)
    except Exception:
        log('本次诊断资料未能完整保存，请核对本机可用空间和写入权限。')


def _settings(cfg):
    fields={}
    for key,label in (('master_equip','master'),('addFriend','addFriend'),('fullFriendshipStop','fullFriendshipStop')):
        value=cfg.get(key)
        if key=='master_equip':
            if type(value) is int and 0<=value<10000:fields[label]=value
        elif type(value) in (bool,int,str) and value in (0,1,'0','1'):
            fields[label]=value in (1,'1')
    if type(cfg.get('assistIdx')) is int and cfg['assistIdx'] in range(6):
        fields['support']=cfg['assistIdx']+1
    return fields


def start_bbc():
    """只供用户点击启动按钮时调用。复用手帐的助战版启动、复用和兼容检查。"""
    return bbc_assist.launch(for_rotation=False)


def _reader(adb, transport, cancelled, dev=None):
    def read(*args):
        require(not cancelled(), '已取消实机测试。')
        batch=dev is not None and dev.batch_formation
        if batch:
            require(device.SERIAL==transport and device.ADB==adb,'测试设备已变更，请重新连接。')
        window=dev._quick_read(adb,transport,frameio.FOCUS) if batch else None
        focused=(dc.focused(transport) if window is None else
                 any(b'mCurrentFocus=' in line and b'com.bilibili.fatego/' in line for line in window.splitlines()))
        require(focused, '请把国服 FGO 切到对应模拟器前台，未读取其他应用画面。')
        if batch:return dev._screen_data(adb,transport,args)
        return frameio.adb_read(adb, transport, *args)
    return frameio.Capture(read, cancelled)


class LiveDevice(device.Device):
    """继续使用正式版截图、识别与控制方法。只读任务从命令入口拦截输入。"""

    def __init__(self, log, cancelled, transport, cfg, active):
        super().__init__(log, cancelled)
        self.transport = transport
        self.adb = device.ADB
        self.active = active is True
        self.expected = cfg
        self.support = cfg['assistIdx'] + 1
        self.own_only = True
        self.ds_quest = None
        self.capture = _reader(self.adb, self.transport, cancelled, self)
        self.observer = None
        self.inputs = 0
        self.confirmed = False

    def _frame(self,peek):
        if not self.observer:return super()._frame(peek)
        start=time.monotonic()
        # 与 Device._frame 使用相同的取图与识别流程，先交出原帧再让卡顿事件关联它。
        try:
            raw,image=self.capture.get(peek)
        except Exception:
            if not self.cancelled():
                self.observer.capture_failed(self.capture.attempts)
            raise
        attempts=self.capture.attempts
        mode=attempts[-1].mode
        if len(attempts)>1 and mode not in self._noticed:
            self._noticed.add(mode)
            self.log('截图已恢复。'+'，'.join(t.summary() for t in attempts))
        try:
            page=device.classify(image)
        except Exception:
            self.observer.frame((raw,image,None),mode,time.monotonic()-start)
            self.observer.recognition_failed()
            raise
        frame=(raw,image,page)
        self.observer.frame(frame,mode,time.monotonic()-start)
        device.diagnostics.recognition(image,page,mode,self)
        return frame

    def run(self, *args):
        require(device.SERIAL == self.transport and device.ADB == self.adb, '测试设备已变更，请重新连接。')
        if args != ('shell', 'dumpsys', 'window'):
            require(self.active, '只读测试禁止向模拟器发送操作。')
            require(not self.observer or self.confirmed,'本项尚未确认，已阻止操作。')
            require(args[:3] in (('shell', 'input', 'tap'), ('shell', 'input', 'swipe')),
                    '实机测试不支持此操作。')
            # 部分筛选动作直接调用 run。点击前同时检查配置、BBC 空闲和游戏前台。
            self.guard()
            if self.observer:
                self.observer.before_input(args)
            self.inputs+=1
        return super().run(*args)


class LiveConnection:
    def __init__(self, log, cancelled, evidence=None):
        self.log = log
        self.cancelled = cancelled
        self.evidence = evidence

    def _detail(self,**values):
        record(self.evidence,self.log,'detail',values)

    def _check(self):
        require(not self.cancelled(), '已取消实机测试。')

    def start_bbc(self):
        self._check()
        return start_bbc()

    def _inspect(self, serial, fields, preview=None):
        """每项测试重新核实当前连接。状态面板只保留固定类别和连接状态。"""
        self._check()
        selected = em.serial(serial)
        require(not serial or selected, '请填写本机 ADB 地址、emulator- 编号，或留空自动匹配。')
        info = dc.status(scan=True)
        flags = info['items']
        version=info['bbcVersion'] or ''
        self._detail(bbcVersion=version if re.fullmatch(r'[0-9.]{1,28}',version) else '未匹配',
                     resources=bool(flags['resources']['ok']),adb=bool(flags['adb']['ok']),ocr=bool(info['ocr']))
        for key, label in (('bbc', 'BBC 目录'), ('resources', '识别资源'), ('adb', '模拟器 ADB')):
            fields.append((label, '可用' if flags[key]['ok'] else '未就绪'))
        fields.extend([('BBC 版本', info['bbcVersion'] or '未匹配'),
                       ('文字识别', '可用' if info['ocr'] else '未安装')])
        self._check()
        try:
            status = bridge._request('get_status')
        except RuntimeError as exc:
            fields.append(('BBC 接口', '未连接'))
            raise RuntimeError(info.get('bbcError') or
                               '请先启动 BBC 助战版并在第一标签页连接模拟器。' + str(exc)) from exc
        fields.append(('BBC 接口', '已连接'))
        self._detail(**{label:status[key] for key,label in (('ready','bbcReady'),
            ('device_running','bbcRunning'),('device_available','bbcAvailable')) if type(status.get(key)) is bool})
        idle = status.get('device_running') is False
        available = status.get('ready') is True and status.get('device_available') is True
        fields.extend([('BBC 设备', '已连接' if available else '未就绪'),
                       ('BBC 状态', '空闲' if idle else '运行中或未知')])
        require(idle, 'BBC 正在执行任务或无法确认空闲，未接管设备。')
        require(available, '请等待 BBC 就绪并在第一标签页连接模拟器。')
        require(flags['bbc']['ok'] and info['comm'], info.get('bbcError') or '请先在手帐设置 BBC 和通信组件。')
        compat = bridge._request('bond_compat')
        matched = bbc_assist.compatible(dc.layout(), compat)
        self._detail(bbcCompatible=bool(matched))
        fields.append(('联动版本与目录', '一致' if matched else '不匹配'))
        require(matched, '当前 BBC 与手帐所选版本或目录不匹配，请保存脚本并退出旧版后再启动助战版。')
        bridge.assist_ready()
        self._detail(assistReady=True)
        fields.append(('助战服务', '空闲'))
        require(flags['adb']['ok'], '请先启动模拟器，或在手帐中选择模拟器自带的 adb.exe。')
        self._check()
        endpoints = bridge._request('bond_devices')
        self._detail(snapshot=em.mode(endpoints.get('snapshot')),operate=em.mode(endpoints.get('operate')))
        fields.extend([('截图模式', em.mode(endpoints.get('snapshot'))),
                       ('操作模式', em.mode(endpoints.get('operate')))])
        devices = dc.devices(connect=True)
        actual = devices.verify(endpoints, selected)
        transport = devices.transport(selected or actual)
        self._detail(sameDevice=True)
        fields.append(('截图与操作设备', '同一实例'))
        require(flags['resources']['ok'], info.get('resourceError') or '请先在手帐设置识别资源。')
        dc.configure()
        self._check()
        cfg = bridge.bbc_idle(transport)
        self._detail(**_settings(cfg))
        fields.append(('国服助战位', f'第 {cfg["assistIdx"] + 1} 位'))
        grab = _reader(dc.path('adb'), transport, self.cancelled)
        started=time.monotonic()
        try:
            raw, image = grab.get()
            mode=grab.attempts[-1].mode
            # 序号 0 专属连接预检，防止首次正式截图失败时没有任何可供对照的画面。
            record(self.evidence,self.log,'frame',(raw,image,None),0,mode,time.monotonic()-started)
            self._detail(foreground=True,capture=mode)
            if preview:
                preview(image)
        finally:
            self._detail(attempts=[a.summary() for a in grab.attempts])
            for i, attempt in enumerate(grab.attempts, 1):
                fields.append((f'实测截图 {i}', attempt.summary()))
        self._check()
        fields.append(('国服前台', '已确认'))
        return transport, cfg

    def probe(self, serial='', *, preview=None):
        fields = []
        try:
            transport, _ = self._inspect(serial, fields, preview)
        except (ValueError, RuntimeError) as exc:
            return dict(serial='', ready=False, fields=fields, advice=str(exc))
        except OSError:
            return dict(serial='', ready=False, fields=fields, advice='本机组件无法读取，请检查文件和访问权限。')
        except Exception:
            return dict(serial='', ready=False, fields=fields, advice='设备信息异常，请检查 BBC 第一标签页和模拟器。')
        return dict(serial=em.serial(transport), ready=True, fields=fields,
                    advice='BBC 与模拟器已连接，国服前台 1280×720 截图通过。')

    def connect(self, serial='', *, active=False):
        fields=[]
        try:
            transport, cfg = self._inspect(serial, fields)
        finally:
            for i in range(0,len(fields),3):
                self.log('连接 · '+'，'.join(f'{k} {v}' for k,v in fields[i:i+3]))
        self._check()
        bridge.select_device(transport)
        device.SERIAL = transport
        dev = LiveDevice(self.log, self.cancelled, transport, cfg, active)
        if dev.active:
            dev.guard()
        self._check()
        return dev, cfg
