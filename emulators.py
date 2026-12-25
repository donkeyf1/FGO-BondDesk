"""仅识别本机实例。启动标记只在一次比对中使用，禁止写入日志或导出。"""
import json, re, ast
from functools import lru_cache

def serial(value):
    if not isinstance(value,str):return ''
    m=re.fullmatch(r'(localhost:|127\.0\.0\.1:|emulator-)([1-9][0-9]{0,4})',value.strip(),re.I)
    if not m or int(m[2])>65535:return ''
    return ('emulator-' if m[1].lower()=='emulator-' else '127.0.0.1:')+m[2]

def address(raw):
    if isinstance(raw,str) and raw.lstrip().startswith('{'):
        if len(raw)>256:return ''
        try:raw=json.loads(raw)
        except (ValueError,RecursionError):
            # 某些 BBC 版本将 host/port 字典直接转成了字符串。
            try:raw=ast.literal_eval(raw)
            except (ValueError,SyntaxError,RecursionError,TypeError):return ''
        if not isinstance(raw,dict):return ''
    if isinstance(raw,dict):
        host=raw.get('host')
        if not isinstance(host,str):return ''
        if host.lower() in ('localhost','127.0.0.1'):return serial(host+':'+str(raw.get('port','')))
        if raw.get('port') not in (None,''):return ''
        return serial(host)
    return serial(raw)

def online(text):
    result={}
    for line in text.splitlines():
        z=line.split()
        if len(z)>=2 and z[1]=='device' and (s:=serial(z[0])):
            if s not in result or z[0]==s:result[s]=z[0]
    return result

def ld_indices(text):
    # list2 输出中第 5 列为 Android 启动标记，忽略未启动实例。
    return {int(row[0]) for line in text.splitlines() if len(row:=line.strip().split(','))>=7
            and re.fullmatch('[0-9]{1,4}',row[0]) and row[4].strip()=='1'}

def marker(text):
    z=text.strip().lower()
    return z if re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',z) and z.strip('0-') else ''

def index(value):
    if re.fullmatch('[0-9]{1,4}',str(value)):return int(value)
    return -1

def mode(endpoint):
    kind=endpoint.get('kind') if isinstance(endpoint,dict) else None
    if kind in ('Mumudevice','MuMuDevice','MumuDevice'):return 'MuMu'
    if kind in ('LDdevice','LDDevice'):return '雷电'
    if kind in ('Android','ADB','AdbDevice'):return 'ADB'
    return '未知'

class Devices:
    def __init__(self,adb,run,tools,manager_info,connect=False):
        self.adb,self.run,self.connect=adb,run,connect
        self.tools,self.manager_info=tools,manager_info
        self.ports=online(run([adb,'devices']))
        self.identity=lru_cache(maxsize=64)(self._identity)
        self.manager_ports=lru_cache(maxsize=1)(self._manager_ports)
        self.ld=lru_cache(maxsize=8)(self._ld)

    def _manager_ports(self):
        ports={}
        for manager in {m for p,m in self.tools() if m and m.name.lower()=='mumumanager.exe'}:
            for s,i in self.manager_info(manager).items():
                if serial(s):ports[serial(s)]=i
        return ports

    def ensure(self,value):
        s=serial(value)
        if s and s not in self.ports and self.connect and s.startswith('127.'):
            try:
                self.run([self.adb,'connect',s],4)
                self.ports=online(self.run([self.adb,'devices']))
                self.identity.cache_clear()
                self.ld.cache_clear()
            except Exception:pass
        return s if s in self.ports else ''

    def transport(self,chosen):
        s=self.ensure(chosen)
        if not s:raise RuntimeError('所选 ADB 实例未在线。请重新连接 BBC 第一标签页中的设备，并点「检查连接」。')
        return self.ports[s]

    def _identity(self,s):
        if s in self.ports:
            try:return marker(self.run([self.adb,'-s',self.ports[s],'shell','cat','/proc/sys/kernel/random/boot_id']))
            except Exception:pass
        return ''

    def same(self,a,b):
        return bool(a and b and (a==b or (self.identity(a) and self.identity(a)==self.identity(b))))

    def _ld(self,idx):
        candidates=[]
        for mgr in {m for _,m in self.tools() if m and m.name.lower() in ('ldconsole.exe','dnconsole.exe')}:
            try:
                if idx not in ld_indices(self.run([mgr,'list2'])):continue
                key=marker(self.run([mgr,'adb','--index',str(idx),'--command','shell cat /proc/sys/kernel/random/boot_id'],6))
                if key:candidates.append(key)
            except Exception:pass
        if len(candidates)!=1:return ''
        return next((s for s in self.ports if self.identity(s)==candidates[0]),'')

    def endpoint(self,ep,label):
        family=mode(ep)
        idx=index(ep.get('index')) if isinstance(ep,dict) else -1
        s=''
        if family=='ADB':s=self.ensure(address(ep.get('serial')))
        if family=='MuMu' and idx>=0 and index(ep.get('app',0))==0:
            options=[k for k,v in self.manager_ports().items() if v==idx]
            if len(options)==1:s=self.ensure(options[0])
        if family=='雷电' and idx>=0:s=self.ld(idx)
        if not s:raise RuntimeError('无法确认 BBC '+label+'设备（'+family+'）。请把第一标签页的截图和操作都设为同一个本机 ADB 实例，检查模拟器调试开关。')
        return s

    def verify(self,live,chosen=''):
        a=self.endpoint(live.get('snapshot'),'截图')
        b=self.endpoint(live.get('operate'),'操作')
        if a not in self.ports or not self.same(a,b):raise RuntimeError('BBC 截图与操作指向不同实例，或无法证明是同一台。请在第一标签页统一设备。')
        if chosen and (not self.same(a,self.ensure(chosen)) or a not in self.ports or b not in self.ports):
            raise RuntimeError('手帐与 BBC 未能匹配到同一实例。请开启自动识别，或选择 BBC 当前的本机 ADB 地址。')
        return a

    def pick(self,focused,live=None):
        if live is not None:return self.verify(live)
        managed=self.manager_ports()
        if len(managed)==1 and not self.ports:self.ensure(next(iter(managed)))
        options=[]
        for s in dict.fromkeys([*managed,*self.ports]):
            if s in self.ports and not any(self.same(s,x) for x in options):options.append(s)
        if len(options)==1:return options[0]
        games=[s for s in options if focused(self.ports[s])]
        return games[0] if len(games)==1 else ''
