"""羁绊手帐。Windows 本机模式，不依赖单独的 Python 安装。"""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import os,sys,json,secrets,threading,time,subprocess,ctypes,re,http.client,hashlib,csv
import deskcfg as cfg
from rotation_host import Jobs
from planbundle import LIMIT
from device import require

ADDR='127.0.0.1'
PORT=18673
PATH='/api/rotation'
SESSION=cfg.USER/'local.session'
TYPES={'.png':'image/png','.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8',
       '.css':'text/css; charset=utf-8','.svg':'image/svg+xml','.txt':'text/plain; charset=utf-8'}
STATIC=set('index.html app.js app-update.js catalog.js engine.js data-update.js quest-index.js quest-classes.js quests.js portrait-data.js style.css actions.js rotation.css app.svg desk.css bootstrap.js'.split())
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
        self.send_header('Permissions-Policy','camera=(), microphone=(), geolocation=()')
        self.end_headers()
        self.wfile.write(raw)
    def do_GET(self):
        if not self.allowed():return self.reply(403)
        name='index.html' if self.path=='/' else self.path[1:]
        if name not in STATIC and not re.fullmatch(r'(portraits/(svt|ce)|class-icons/class)-[0-9]{1,15}\.png',name):
            return self.reply(404)
        p=cfg.WEB/name
        if not p.is_file() or not p.resolve().is_relative_to(cfg.WEB.resolve()):return self.reply(404)
        self.reply(200,p.read_bytes(),TYPES[p.suffix],p.suffix=='.png')
    def do_POST(self):
        host='http://'+self.server.host
        if (not self.allowed() or self.path!=PATH or self.headers.get('Origin')!=host or
            self.headers.get_content_type()!='application/json' or self.headers.get('Transfer-Encoding') or
            not secrets.compare_digest(self.headers.get('X-Plan-Key','').encode(),self.server.token.encode())):
            return self.reply(403,{'error':'请重新打开羁绊手帐。'})
        try:
            length=int(self.headers['Content-Length'])
            require(0<length<=LIMIT,'方案过大，请分批规划。')
            data=json.loads(self.rfile.read(length).decode('utf8'))
            require(isinstance(data,dict),'不支持此请求。')
            res=self.server.jobs.api(data)
        except (ValueError,csv.Error,RuntimeError) as exc:return self.reply(400,dict(error=str(exc)[:300]))
        except Exception:return self.reply(400,dict(error='无法完成操作，请检查数据和设置。'))
        self.reply(200,res)
class App(ThreadingHTTPServer):
    allow_reuse_address=False
    def __init__(self,port=PORT):
        self.jobs=Jobs()
        self.token=secrets.token_hex(32)
        super().__init__((ADDR,port),Gateway)
        self.host=ADDR+':'+str(self.server_port)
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

def reopen():
    try:
        value=SESSION.read_text('ascii')
        if not re.fullmatch('[a-f0-9]{64}',value):return False
        nonce=secrets.token_hex(16)
        c=http.client.HTTPConnection(ADDR,PORT,timeout=3)
        c.request('POST',PATH,json.dumps({'op':'instance','challenge':nonce}),
                  {'Content-Type':'application/json','Origin':f'http://{ADDR}:{PORT}','X-Plan-Key':value})
        r=c.getresponse()
        if r.status!=200 or json.loads(r.read(300))!=nonce:return False
        c.close()
        present(value)
        return True
    except Exception:return False

def run():
    cfg.USER.mkdir(parents=True,exist_ok=True)
    try:app=App()
    except OSError:
        if reopen():return
        raise RuntimeError('本机端口 18673 已被占用，请关闭占用它的程序后重试。')
    with app:
        SESSION.write_text(app.token,'ascii')
        try:
            present(app.token)
            app.timeout=2
            while app.jobs.busy or time.monotonic()-app.jobs.last<180:app.handle_request()
        finally:
            if SESSION.exists() and SESSION.read_text('ascii')==app.token:SESSION.unlink()

def selfcheck():
    # 仅供构建时检查发布包。不会读取或写入模拟器、浏览器配置或实际周回进度。
    import tkinter, cv2, numpy, lantern, navigation, bridge, cevision, device, questguard
    assert all((cfg.WEB/f).is_file() for f in STATIC)
    assert len(cevision._gallery(cfg.WEB,119))>1 and len(device.anchors())>=5
    import filters
    assert len(filters.index())>100 and {'header','emblem','bond','on','off'}<=filters.REF.keys()
    assert 'decide' in lantern.CONTROLS
    assert 'quest' not in navigation.REF
    assert questguard.normalized('关卡 ９０＋＋')!=questguard.normalized('关卡 90+')
    assert questguard.normalized('追忆战 α')!=questguard.normalized('追忆战 β')
    with App(0) as app:
        t=threading.Thread(target=app.serve_forever,daemon=True)
        t.start()
        try:
            conn=http.client.HTTPConnection(ADDR,app.server_port,timeout=12)
            conn.request('GET','/')
            assert b'actions.js' in conn.getresponse().read()
            for token,expected in [('bad',403),(app.token,200)]:
                conn.request('POST',PATH,'{"op":"state"}',{'Origin':'http://'+app.host,'Content-Type':'application/json','X-Plan-Key':token})
                r=conn.getresponse()
                assert r.status==expected
                if expected==200:assert not json.loads(r.read())['busy']
                else:r.read()
        finally:app.shutdown()
if __name__=='__main__':
    if getattr(sys,'frozen',False) and os.name=='nt':
        # 防止本应用的动态库被后续启动的 ADB、浏览器及 OCR 进程继承。
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    if '--self-check' in sys.argv:
        try:selfcheck()
        except Exception:sys.exit(1)
    else:
        try:run()
        except Exception as exc:
            msg=str(exc) if isinstance(exc,RuntimeError) else '启动失败，请先完整解压并检查目录权限。'
            ctypes.windll.user32.MessageBoxW(0,msg,'羁绊手帐',0x10)

