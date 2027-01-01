"""羁绊手帐。Windows 本机模式，不依赖单独的 Python 安装。"""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import os,sys,json,secrets,threading,subprocess,ctypes,re,http.client,hashlib,csv
import deskcfg as cfg
import diagnostics
import instance_switch as switch
import update_install
import time
from rotation_host import Jobs
from planbundle import LIMIT
from device import require

ADDR=switch.HOST
PORT=18673
PATH=switch.ROUTE
SESSION=cfg.USER/'local.session'
WINDOW_GRACE=1.5  # 刷新时新文档会重新登记。
WINDOW_TTL=180
TYPES={'.png':'image/png','.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8',
       '.css':'text/css; charset=utf-8','.svg':'image/svg+xml','.txt':'text/plain; charset=utf-8'}
STATIC=set('index.html custom-teams.js custom-teams.css items/bond-back.png items/filter-all.svg app.js app-update.js catalog.js engine.js data-update.js quest-index.js quest-classes.js quests.js portrait-data.js style.css actions.js rotation.css app.svg desk.css bootstrap.js diagnostics.js advanced.js advanced.css bond-ce-names.js rewards.css shelf.js shelf.css shelf-data.js embers.js embers.css'.split())
STATIC.add('run-report.js')
STATIC.update(('release-update.js','release-update.css'))
class Gateway(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def setup(self):
        super().setup()
        self.connection.settimeout(15)
    def allowed(self):
        return self.client_address[0]==ADDR and self.headers.get('Host')==self.server.host
    def reply(self,status,payload=None,mime=None,cache=False):
        raw=payload if mime else json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode('utf8')
        self.send_response(status)
        self.send_header('Content-Type',mime or 'application/json; charset=utf-8')
        self.send_header('Cache-Control','private,max-age=7200' if cache else 'no-store')
        self.send_header('Content-Length',str(len(raw)))
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('Referrer-Policy','no-referrer')
        if self.command=='GET' and self.path=='/' and self.server.restarted:
            self.send_header('X-BondDesk-Restart',self.server.restarted)
            self.send_header('X-BondDesk-Result',self.server.update_result)
        self.send_header('Permissions-Policy','camera=(), microphone=(), geolocation=()')
        self.end_headers()
        self.wfile.write(raw)
    def do_GET(self):
        if not self.allowed():return self.reply(403)
        name='index.html' if self.path=='/' else self.path[1:]
        if name not in STATIC and not re.fullmatch(r'(portraits/(svt|ce)|class-icons/class|items/(item|filter))-[0-9]{1,15}\.png',name):
            return self.reply(404)
        p=cfg.WEB/name
        if not p.is_file() or not p.resolve().is_relative_to(cfg.WEB.resolve()):return self.reply(404)
        self.reply(200,p.read_bytes(),TYPES[p.suffix],p.suffix=='.png')
    def reject_post(self,status,payload):
        # Windows 关闭仍有未读请求体的连接可能截断 403/410。先发拒绝响应，
        # 再丢弃小窗口消息，不解析内容，不进行鉴权以外的任何业务处理。
        self.close_connection=True
        self.reply(status,payload)
        lengths=self.headers.get_all('Content-Length',[])
        if ('Transfer-Encoding' in self.headers or len(lengths)!=1
                or not re.fullmatch('[0-9]{1,4}',lengths[0])):return
        length=int(lengths[0])
        if not 0<length<=4096:return
        try:
            self.connection.settimeout(.15)
            self.rfile.read(length)
        except OSError:
            pass

    def do_POST(self):
        host='http://'+self.server.host
        key=self.headers.get('X-Plan-Key','').encode()
        if (self.allowed() and self.path==PATH and self.headers.get('Origin')==host and
            self.server.previous and secrets.compare_digest(key,self.server.previous)):
            return self.reject_post(410,{'closed':True})
        if (not self.allowed() or self.path!=PATH or self.headers.get('Origin')!=host or
            self.headers.get_content_type()!='application/json' or self.headers.get('Transfer-Encoding') or
            not secrets.compare_digest(self.headers.get('X-Plan-Key','').encode(),self.server.token.encode())):
            return self.reject_post(403,{'error':'请重新打开羁绊手帐。'})
        op=None
        try:
            length=int(self.headers['Content-Length'])
            require(0<length<=LIMIT,'方案过大，请分批规划。')
            data=json.loads(self.rfile.read(length).decode('utf8'))
            require(isinstance(data,dict),'不支持此请求。')
            op=data.get('op')
            if op in ('window-open','window-close'):
                if not self.server.window_event(data.get('window'),op=='window-open'):
                    return self.reply(410,dict(closed=True))
                return self.reply(200,dict(ok=True))
            if op=='release-install':
                require(set(data)=={'op','version'} and isinstance(data['version'],str),'更新请求不匹配。')
                handoff=self.server.prepare_update(data['version'])
                # Only the already authenticated tab receives the replacement session key.
                try:return self.reply(200,dict(restarting=True,id=handoff.id,key=handoff.key))
                finally:self.server.stopped.set()
            if op=='handover':
                if not self.server.retire(data.get('version')):return self.reply(409,dict(error=switch.BUSY))
                try:return self.reply(200,dict(closing=True))
                finally:self.server.stopped.set()
            if op=='handover-status':
                if self.server.close_at is not None:
                    return self.reply(200,dict(idle=False,closing=True))
                return self.reply(200,dict(idle=self.server.idle()))
            if self.server.closing and op in ('instance','version'):
                # 刚关窗就重开时，允许新实例核实身份并等待端口释放。
                return self.reply(200,data.get('challenge') if op=='instance' else dict(version=cfg.VERSION,handover=1))
            if not self.server.enter():
                if self.server.updating:return self.reply(409,dict(error='正在准备更新，请稍候。'))
                return self.reply(410,dict(closed=True))
            try:
                res=self.server.jobs.api(data)
                diagnostics.result(op,res)
                if op=='version':res=dict(res,handover=1)
            finally:self.server.leave()
        except (ValueError,csv.Error,RuntimeError) as exc:
            diagnostics.error(op,exc)
            return self.reply(400,dict(error=str(exc)[:300]))
        except Exception as exc:
            diagnostics.error(op,exc)
            return self.reply(400,dict(error='无法完成操作，请检查数据和设置。'))
        self.reply(200,res)
class App(ThreadingHTTPServer):
    allow_reuse_address=False
    def __init__(self,port=PORT):
        self.jobs=Jobs()
        self.stopped=threading.Event()
        self.gate=threading.RLock()
        self.retiring=False
        self.updating=False
        self.restarted=''
        self.update_result=''
        self.calls=0
        self.windows={}
        self.departed={}
        self.close_at=None
        self.closing=False
        self.previous=None
        self.token=secrets.token_hex(32)
        super().__init__((ADDR,port),Gateway)
        self.host=ADDR+':'+str(self.server_port)
    def enter(self):
        with self.gate:
            if self.retiring or self.updating:return False
            self.calls+=1
            return True
    def leave(self):
        with self.gate:self.calls-=1
    def window_event(self,page,opened):
        require(isinstance(page,str) and re.fullmatch('[a-f0-9]{32}',page),'窗口标识无效。')
        with self.gate:
            if self.retiring:return False
            now=time.monotonic()
            self.departed={k:t for k,t in self.departed.items() if now-t<WINDOW_TTL}
            if opened:
                # pagehide 的 keepalive 有可能先于最后一次心跳到达。
                if page in self.departed:
                    if not self.windows and self.close_at is None:self.close_at=now+WINDOW_GRACE
                    return True
                self.windows[page]=now
                self.close_at=None
                self.jobs.last=now
            else:
                self.departed[page]=now
                if self.windows.pop(page,None) is not None:
                    self.windows={k:t for k,t in self.windows.items() if now-t<WINDOW_TTL}
                    if not self.windows:self.close_at=now+WINDOW_GRACE
            return True
    def idle(self):
        with self.gate:
            return not self.retiring and not self.updating and not self.calls and not self.jobs.working()
    def check_windows(self):
        now=time.monotonic()
        require(self.close_at is None and not self.closing,'窗口已关闭，已取消更新。')
        require(sum(now-t<WINDOW_TTL for t in self.windows.values())<=1,
                '请先关闭其他手帐窗口，再从当前窗口重启更新。')
    def prepare_update(self,version):
        with self.gate:
            self.check_windows()
            require(self.idle(),'手帐仍在执行任务，请等周回、换队或资源操作结束后再重启更新。')
            self.updating=True
        handoff=None
        try:
            handoff=update_install.prepare(self.jobs.updates,version)
            with self.gate:
                self.check_windows()
                require(not self.jobs.working(),'手帐正在执行任务，已取消更新。')
                handoff.commit()
                self.retiring=True
                return handoff
        except Exception:
            if handoff:handoff.abort()
            raise
        finally:
            with self.gate:self.updating=False
    def retire(self,version):
        # 状态核实和封闭请求入口在同一把锁下进行，不在切换期间接受新任务。
        with self.gate:
            if version!=cfg.VERSION or not self.idle():return False
            self.retiring=True
            return True
    def alive(self):
        with self.gate:
            if self.closing:return self.jobs.finishing()
            if self.retiring:return not self.stopped.is_set()
            if self.updating:return True
            if self.close_at is not None:
                if time.monotonic()<self.close_at:return True
                self.retiring=self.closing=True
                self.jobs.request_exit()
                return self.jobs.finishing()
            if self.calls or self.jobs.in_use():return True
            self.retiring=True
            return False
    def handle_error(self,*a):pass

def present(token):
    url='http://'+ADDR+':'+str(PORT)+'/#launch='+token
    for key in ['ProgramFiles(x86)','ProgramFiles']:
        if not os.getenv(key):continue
        edge=Path(os.environ[key])/'Microsoft'/'Edge'/'Application'/'msedge.exe'
        if edge.exists():
            try:
                subprocess.Popen([str(edge),'--app='+url],cwd=edge.parent)
                return
            except OSError:pass
    os.startfile(url)

def bind_after_switch(port,previous):
    deadline=time.monotonic()+6
    while True:
        try:
            app=App(port)
            app.previous=previous.encode()
            return app
        except OSError:
            if time.monotonic()>=deadline:raise RuntimeError('本机端口仍被占用，请稍后重试。未关闭其他程序。') from None
            time.sleep(.12)


def acquire(port,session):
    try:return App(port)
    except OSError:pass
    try:
        peer=switch.Peer(port,session)
        busy=peer.busy()
        if peer.closing:
            # 关闭尚在刷新宽限期内，先等旧窗口重新登记或自行退出。
            deadline=time.monotonic()+WINDOW_GRACE+.5
            while peer.closing and time.monotonic()<deadline:
                time.sleep(.12)
                busy=peer.busy()
            if peer.closing:return bind_after_switch(port,peer.token)
    except (OSError,ValueError,RuntimeError,http.client.HTTPException):
        # 正好遇到旧后台自行退出时，直接重新尝试绑定。未知监听者绝不结束。
        try:return App(port)
        except OSError:raise RuntimeError(f'本机端口 {port} 不可用，无法核实已有手帐或其状态。请检查端口占用或手动退出旧手帐。') from None
    choice=switch.ask(peer.version,cfg.VERSION,busy)
    if choice=='cancel':return None
    try:
        if choice=='show':
            if peer.probe()!=peer.identity:raise RuntimeError(switch.CHANGED)
            present(peer.token)
            return None
        if busy or choice!='switch':return None
        peer.close()
    except (ConnectionRefusedError,FileNotFoundError):
        # 用户考虑期间，原实例可能已自行退出。此时只能争取空闲端口。
        pass
    except (OSError,ValueError,http.client.HTTPException):
        raise RuntimeError('切换失败，无法确认原手帐状态，请核实后再试。') from None
    return bind_after_switch(port,peer.token)


def run(restart=None):
    cfg.USER.mkdir(parents=True,exist_ok=True)
    app=bind_after_switch(PORT,'') if restart else acquire(PORT,SESSION)
    if app is None:return
    with app:
        if restart:
            _,app.restarted,app.token,app.update_result=restart
        diagnostics.cleanup()
        # 等待用户确认期间原手帐可能更新了目录设置。
        cfg.cfg.clear()
        cfg.cfg.update(cfg.load())
        temp=SESSION.with_suffix(f'.{os.getpid()}.tmp')
        temp.write_text(app.token,'ascii')
        temp.replace(SESSION)
        try:
            app.jobs.display.restore()
            app.timeout=.3
            if restart:
                # Reuse the old browser tab and its profile. Only open a new window
                # if the original tab was closed or could not reconnect.
                update_install.signal_restart(restart)
                fallback=time.monotonic()+18
            else:
                present(app.token)
                fallback=None
            while app.alive():
                app.handle_request()
                if fallback is not None:
                    with app.gate:
                        if app.windows or app.departed:fallback=None
                    if fallback is not None and time.monotonic()>=fallback:
                        fallback=None
                        present(app.token)
        finally:
            app.jobs.updates.close()
            app.jobs.display.shutdown()
            if SESSION.exists() and SESSION.read_text('ascii')==app.token:SESSION.unlink()

def selfcheck():
    # 检查发布包。不会读取或写入模拟器、浏览器配置或实际周回进度。
    if '--check-version' in sys.argv:
        if sys.argv[sys.argv.index('--check-version')+1]!=cfg.VERSION:raise ValueError('version')
    if getattr(sys,'frozen',False):
        assert (Path(sys.executable).parent/'runtime'/update_install.HELPER).is_file()
    import tkinter, cv2, numpy, lantern, navigation, bridge, cevision, device, questguard
    if '--empty-profile' in sys.argv:
        assert not cfg.cfg and not cfg.SETTINGS.exists() and not cfg.STATE.exists()
        info=cfg.status(scan=False)
        assert not info['comm'] and not info['ocr'] and not any(x['ok'] for x in info['items'].values())
    assert all((cfg.WEB/f).is_file() for f in STATIC)
    import widget_window, widget_render
    assert all(widget_render.render({'phase':name}).mode=='RGBA' for name in widget_render._STATES)
    assert re.fullmatch('[0-9a-f]{12}',cfg.BUILD)
    assert widget_render.render_details(dict(phase='running',planned=80,completed=78,total=100,
        skipped=4,extra=2,running=True,module='战斗与结算',sessionRuns=5,recovered=1,
        sinceMove=10,roundSeconds=30,average=108,eta=2130)).height > 250
    assert len(cevision._gallery(cfg.WEB,119))>1 and {'confirm','edit','sv','ce','reward','dialog','arrange'}<=device.anchors().keys()
    # 安装包也要验证无截图时的恢复路径，使用合成像素，不执行 adb。
    import frameio,struct
    test=numpy.full((720,1280,3),[11,33,88],dtype=numpy.uint8)
    raw=struct.pack('<III',1280,720,1)+cv2.cvtColor(test,cv2.COLOR_BGR2RGBA).tobytes()
    frames=iter((b'',b'',raw))
    grab=frameio.Capture(lambda *args:next(frames))
    png,frame=grab.get()
    assert grab.preferred=='RAW' and numpy.array_equal(test,frame)
    assert numpy.array_equal(frameio.parse('PNG',png)[1],test)
    import filters,gear
    assert {'header','close','skill','title','done','pot','off','on','tea'}<=gear.REF.keys()
    assert all('svLabel'+str(i) in filters.REF for i in filters.SV_LABELS)
    assert len(filters.index())>100 and {'header','emblem','emblem_sword','bond','on','off'}<=filters.REF.keys()
    assert 'decide' in lantern.CONTROLS
    import cardlayout
    assert all(t.shape==(48,48,3) for t in cardlayout.icons().values())
    import components,emulators,bbc_assist
    assert emulators.serial('localhost:7555')=='127.0.0.1:7555' and components.TAG and bbc_assist.CURRENT
    page=(cfg.WEB/'index.html').read_text('utf-8')
    import release_update
    assert 'id="release-dialog"' in page and not release_update.newer('v0.0.1',cfg.VERSION)
    assert 'export-check' in page and cfg.VERSION in page and 'id="paper-source"' in page
    assert all(f'id="{name}"' in page for name in ('rot-timing','rot-watch-warning','desk-build'))
    assert 'window-close' in (cfg.WEB/'bootstrap.js').read_text('utf8')
    # 直接从已打包模块验证调度、站位推算和结算，无需运行任何设备。
    import formation, runstate, settlement, watch
    assert watch.Evidence is settlement.Evidence
    assert runstate.segment(dict(steps=[dict(start=1,end=9)], feeds=[dict(afterRun=4)]),1,9)[1]==4
    assert formation.position_plan(['1','2','S','4','5','6'], ['1','4','S','2','5','6'],
                                   [2,4,5,6],3)==([(4,2)],[])
    assert 'quest' not in navigation.REF
    assert {'recoverHeader','apClose','apCancel','apDecide','apRow','apGold','apSilver',
            'apAmountHeader','apAmountCancel','apAmountDecide','fruit_copper','fruit_blue','fruit_gold','fruit_silver','fruit_stone','friendTitle','friendEnd','friendApply','expHeading','bondMessage','resultTitle'}<=navigation.REF.keys()
    assert questguard.same_marker(((881,211),245),((881,211),247))
    assert not questguard.same_marker(((881,211),245),((881,310),247))
    try:check_server=App(0)
    except OSError as exc:raise ConnectionError('loopback') from exc
    with check_server as app:
        t=threading.Thread(target=app.serve_forever,daemon=True)
        t.start()
        try:
            conn=http.client.HTTPConnection(ADDR,app.server_port,timeout=12)
            conn.request('GET','/')
            assert b'actions.js' in conn.getresponse().read()
            conn.request('GET','/run-report.js')
            assert b'BDReport' in conn.getresponse().read()
            for token,expected in [('bad',403),(app.token,200)]:
                conn.request('POST',PATH,'{"op":"state"}',{'Origin':'http://'+app.host,'Content-Type':'application/json','X-Plan-Key':token})
                r=conn.getresponse()
                assert r.status==expected
                if expected==200:assert not json.loads(r.read())['busy']
                else:r.read()
            # 首装自检只对自身随机端口验证实例状态，不探测或切换用户手帐。
            assert app.idle() and not app.retiring
            conn.request('POST',PATH,'{"op":"handover-status"}',{'Origin':'http://'+app.host,
                         'Content-Type':'application/json','X-Plan-Key':app.token})
            r=conn.getresponse()
            assert r.status==200 and json.loads(r.read())=={'idle':True}
            for op in ('window-open','window-close'):
                conn.request('POST',PATH,json.dumps(dict(op=op,window='a'*32)),
                             {'Origin':'http://'+app.host,'Content-Type':'application/json','X-Plan-Key':app.token})
                r=conn.getresponse()
                assert r.status==200 and json.loads(r.read())['ok']
            assert app.close_at and app.alive()
            app.close_at=time.monotonic()-1
            assert not app.alive() and app.jobs.stop.is_set() and not app.enter()
            conn.close()
        except (OSError,http.client.HTTPException) as exc:
            raise ConnectionError('loopback') from exc
        finally:app.shutdown()
if __name__=='__main__':
    if getattr(sys,'frozen',False) and os.name=='nt':
        # 防止本应用的动态库被后续启动的 ADB、浏览器及 OCR 进程继承。
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    if '--self-check' in sys.argv:
        try:selfcheck()
        except ConnectionError:sys.exit(21)
        except ImportError:sys.exit(22)
        except (FileNotFoundError,NotADirectoryError):sys.exit(23)
        except PermissionError:sys.exit(24)
        except Exception:sys.exit(1)
    else:
        restart=update_install.take_restart()
        try:run(restart)
        except Exception as exc:
            diagnostics.error('start-up',exc)
            if restart:sys.exit(1)
            msg=str(exc) if isinstance(exc,RuntimeError) else '启动失败，请先完整解压并检查目录权限。'
            ctypes.windll.user32.MessageBoxW(0,msg,'羁绊手帐',0x10)

