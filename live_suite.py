"""用独立子进程运行随包提供的离线模块测试。"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from tools import module_panel as panel

ACTIONS={'offline_all':('运行全部离线用例','在临时目录逐组运行。模拟游戏与 BBC，不改真实账号。最后两组需要本机 Node.js。',False)}
for key,(title,items) in panel.GROUPS.items():
    info='用隔离数据运行 '+str(len(items.split()))+' 份用例文件，详细日志逐条显示结果。'
    if key in panel.JS:info+=' 需要本机 Node.js。'
    ACTIONS['offline_'+key]=(title,info,False)

def worker(key):
    """窗口程序没有控制台。测试输出写入父进程创建的临时目录。"""
    folder=os.getenv('BONDDESK_TEST_PROFILE')
    if (key not in panel.GROUPS or key in panel.JS or not folder or
        not Path(folder).name.startswith('BondDesk-check-') or
        any(os.getenv(x)!=folder for x in ('LOCALAPPDATA','APPDATA','TMP','TEMP','USERPROFILE'))):
        raise RuntimeError('仅限隔离工作目录。')
    import contextlib,traceback
    with (Path(folder)/'result.txt').open('x',encoding='utf8',buffering=1) as report:
        with contextlib.redirect_stderr(report),contextlib.redirect_stdout(report):
            try:return panel.worker(key)
            except Exception:
                traceback.print_exc()
                return 1

def _one(key,log,cancel):
    js=key in panel.JS
    frozen=bool(getattr(sys,'frozen',False))
    node=shutil.which('node.exe') if js else None
    if js and not node:
        log('跳过 · 此组需本机安装 Node.js。')
        return '跳过'
    calls=([[node,str(p)] for p in panel.files(key)] if js else
           [[sys.executable,'--offline-worker',key]] if frozen else
           [[sys.executable,'-B','-X','utf8',str(panel.ROOT/'live_tester.py'),'--offline-worker',key]])
    ok=True
    for call in calls:
        if cancel():return '中止'
        with tempfile.TemporaryDirectory(prefix='BondDesk-check-') as tmp:
            path=Path(tmp)/'result.txt'
            env=os.environ.copy()
            env.update(BONDDESK_TEST_PROFILE=tmp,LOCALAPPDATA=tmp,APPDATA=tmp,TMP=tmp,TEMP=tmp,TMPDIR=tmp,
                       HOME=tmp,USERPROFILE=tmp,PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8')
            for k in ('DEEPSEEK_API_KEY','NODE_OPTIONS','NODE_PATH','PYTHONPATH'):
                env.pop(k,None)
            if js:log('用例文件 · '+Path(call[-1]).name)
            start=time.monotonic()
            sink=path.open('xb') if js else None
            pos=0
            def drain(final=False):
                nonlocal pos
                if not path.exists():return
                with path.open('rb') as read:
                    read.seek(pos)
                    for raw in iter(read.readline,b''):
                        if not raw.endswith(b'\n') and not final:break
                        pos+=len(raw)
                        s=raw.decode('utf8','replace').rstrip().replace(tmp,'[隔离目录]').replace(str(panel.ROOT),'[程序]')
                        if s:log('用例 · '+s[:500])
            try:
                with subprocess.Popen(call,cwd=panel.ROOT,env=env,stdout=sink or subprocess.DEVNULL,
                            stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
                    try:
                        while proc.poll() is None:
                            if cancel():return '中止'
                            if time.monotonic()-start>180:
                                log('本组单项运行超过 180 秒，停止该测试进程。')
                                return '失败'
                            drain()
                            time.sleep(.12)
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait()
                drain(True)
                if proc.returncode or not pos:
                    ok=False
                    log(f'测试子进程退出码 {proc.returncode}，记录 {pos} 字节。')
            finally:
                if sink:sink.close()
    return '通过' if ok else '失败'

def run(mode,log,cancel):
    keys=tuple(panel.GROUPS) if mode=='offline_all' else (mode.removeprefix('offline_'),)
    assert all(k in panel.GROUPS for k in keys)
    count={'通过':0,'失败':0,'跳过':0}
    for i,key in enumerate(keys,1):
        if cancel():return
        label=panel.GROUPS[key][0]
        start=time.monotonic()
        log(f'分组 {i}/{len(keys)} · {label} · 开始')
        try:result=_one(key,log,cancel)
        except OSError as exc:
            log('无法启动该组测试 · '+type(exc).__name__)
            result='失败'
        if result=='中止':return
        count[result]+=1
        log(f'分组 {i}/{len(keys)} · {label} · {result} · {time.monotonic()-start:.1f} 秒')
    report='离线结果 · '+'，'.join(f'{key} {n} 组' for key,n in count.items())
    if count['失败']:raise RuntimeError(report)
    log(report)
    return report
