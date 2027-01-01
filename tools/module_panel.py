"""手帐源码专用的离线测试面板。命令行使用 --list、--run 或 --all。"""
import argparse
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
# 只运行审核过的离线用例。不要自动发现目录中可能操作真实设备的脚本。
GROUPS = {
    'formation': ('从者筛选与调位', 'formation batch_device lineup filtered_search cardlayout stable_home'),
    'ce': ('礼装选择与转移', 'batch_equipment bond_emblem card_feedback ce_conflict ce_paging remove_equips transfer'),
    'scripts': ('BBC 匹配与启动', 'auto_match scriptbank bbc_start'),
    'gear': ('御主装备', 'gear'),
    'supply': ('AP 补给与出击道具', 'apguard itemguard teapot supply'),
    'lantern': ('梦火与中断续接', 'lantern_resume lantern_picker'),
    'embers': ('满仓与种火处理', 'ember_engine embers overflow feedback'),
    'battle': ('监控、奖励与满绊', 'battle_monitor rotation stagegoals reward_review monitoring'),
    'widget': ('桌面小窗与暂停续跑', 'widget_status widget_phases widget_control widget_render widget_window'),
    'recovery': ('异常恢复与 AI', 'auto_recovery ds relaunch questguard'),
    'flow': ('跨段周回与自定义队伍', 'dispatch batchcfg custom_slots'),
    'platform': ('设备、诊断与兼容', 'compat diagnostics frameio instance_switch resources module_panel'),
    'live': ('实机测试器 · 模拟设备', 'live_connection live_inspect live_plan live_tasks live_journal live_flow live_recovery live_resources live_pairs live_ai live_teams live_owned live_picker live_editor live_trace live_watch live_report live_feedback'),
    'planner': ('规划与进阶选项 · JS', 'planner_upstream advanced_engine ce_exclusions support_ce shelf'),
    'web': ('编成与收益界面 · JS', 'auto_match bbc_start stagegoals custom_teams resources rewards'),
}
JS = {'planner', 'web'}


def files(key):
    suffix = '.js' if key in JS else '.py'
    return [ROOT / 'tests' / ('test_' + name + suffix) for name in GROUPS[key][1].split()]


def offline_guard(key):
    # 单实例测试仅允许访问本测试创建的回环监听端口。
    listeners = []

    def guard(event, args):
        if event in {'os.system', 'os.startfile', 'subprocess.Popen', 'os.spawn', 'os.posix_spawn'}:
            raise PermissionError('离线用例禁止启动外部程序')
        if event in {'socket.bind', 'socket.connect'}:
            sock, address = args
            if key == 'platform' and address[0] == '127.0.0.1':
                if event == 'socket.bind':
                    listeners.append(sock)
                    return
                if any(server.fileno() >= 0 and server.getsockname() == address for server in listeners):
                    return
            raise PermissionError('离线用例禁止连接真实服务或设备')

    sys.addaudithook(guard)


def worker(key):
    """仅在独立子进程内运行，避免测试间共享手帐状态或修改面板环境。"""
    if os.environ.get('BONDDESK_TEST_PROFILE') != os.environ.get('LOCALAPPDATA') or not os.environ.get('BONDDESK_TEST_PROFILE'):
        raise RuntimeError('请通过 --run 或 --all 启动隔离测试。')
    offline_guard(key)
    if not getattr(sys,'frozen',False):
        sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
    suite = unittest.defaultTestLoader.loadTestsFromNames([f.stem for f in files(key)])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return int(not result.wasSuccessful() or not result.testsRun)


def run_group(key):
    """一个分组失败不影响后续分组。异常、依赖缺失与超时都应明确显示。"""
    paths = files(key)
    missing = [p.name for p in paths if not p.is_file()]
    if missing and (key in JS or not getattr(sys,'frozen',False)):
        return False, '缺少用例文件 ' + ', '.join(missing)
    if key in JS and not shutil.which('node'):
        return False, '此分组需要 Node.js，请检查 PATH。'
    lines = []
    passed = True
    try:
        with tempfile.TemporaryDirectory(prefix='BondDesk-check-') as tmp:
            env = os.environ.copy()
            env.update(BONDDESK_TEST_PROFILE=tmp, LOCALAPPDATA=tmp, APPDATA=tmp, TMP=tmp, TEMP=tmp, TMPDIR=tmp,
                       HOME=tmp, USERPROFILE=tmp, PYTHONDONTWRITEBYTECODE='1')
            for name in ('DEEPSEEK_API_KEY', 'NODE_OPTIONS', 'PYTHONPATH'):
                env.pop(name, None)
            if key in JS:
                calls = [[shutil.which('node'), str(p)] for p in paths]
            else:
                calls = [[sys.executable, '-B', '-X', 'utf8', str(Path(__file__).resolve()), '--worker', key]]
            for call in calls:
                lines.append(Path(call[-1]).name)
                try:
                    result = subprocess.run(call, cwd=ROOT, env=env, timeout=180,
                                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                            text=True, encoding='utf-8', errors='replace',
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    lines.append(result.stdout.rstrip())
                    if result.returncode:
                        passed = False
                        lines.append(f'退出码 {result.returncode}')
                except subprocess.TimeoutExpired:
                    passed = False
                    lines.append('执行超过 180 秒，已结束该测试进程。')
    except OSError as exc:
        return False, '\n'.join(lines + [str(exc)])
    return passed, '\n'.join(lines)


def run(keys, report):
    failed = 0
    for key in keys:
        report(key, '运行中', '')
        start = time.monotonic()
        try:
            ok, text = run_group(key)
        except Exception as exc:
            ok, text = False, f'启动失败 · {exc}'
        failed += int(not ok)
        report(key, '通过' if ok else '失败', f'用时 {time.monotonic() - start:.1f} 秒\n{text}')
    report('', f'共 {len(keys)} 组，通过 {len(keys)-failed} 组，失败 {failed} 组', '')
    return int(bool(failed))


def gui():
    import tkinter as tk
    from tkinter import ttk, scrolledtext

    window = tk.Tk()
    window.title('羁绊手帐 · 离线模块测试')
    window.geometry('980x630')
    window.minsize(820, 560)
    frame = ttk.Frame(window, padding=16)
    frame.pack(fill='both', expand=True)
    frame.columnconfigure(1, weight=1)
    frame.rowconfigure(2, weight=1)
    teal = '#105d58'
    ttk.Label(frame, text='离线模块测试', foreground=teal, font=('Microsoft YaHei UI', 16, 'bold')).grid(
        row=0, column=0, sticky='w')
    ttk.Label(frame, text='使用临时配置和模拟数据，无需启动 BBC 和模拟器。选择左侧模块查看用例和失败详情。').grid(
        row=1, column=0, columnspan=2, sticky='w', pady=(5, 15))
    table = ttk.Treeview(frame, columns=('name', 'state'), show='headings', selectmode='browse',
                         height=len(GROUPS))
    table.heading('name', text='模块')
    table.heading('state', text='结果')
    table.column('name', width=194)
    table.column('state', width=72, anchor='center')
    table.grid(row=2, column=0, sticky='nsew', padx=(0, 12))
    table.tag_configure('失败', foreground='#ac2722')
    table.tag_configure('通过', foreground=teal)
    table.tag_configure('运行中', foreground='#155ddc')
    for key, (label, _) in GROUPS.items():
        table.insert('', 'end', iid=key, values=(label, '未运行'))
    details = scrolledtext.ScrolledText(frame, wrap='word', padx=10, pady=10, width=50, height=15,
                                        font=('Consolas', 10), relief='solid', borderwidth=1)
    details.grid(row=2, column=1, sticky='nsew')
    status = ttk.Label(frame, text='可双击模块直接运行', foreground=teal)
    status.grid(row=3, column=0, sticky='w', pady=(14, 0))
    bar = ttk.Frame(frame)
    bar.grid(row=3, column=1, sticky='e', pady=(14, 0))
    log = {}
    events = queue.Queue()

    def display(*_):
        if not table.selection():
            return
        key = table.selection()[0]
        text = log.get(key) or '\n'.join(f.name for f in files(key))
        details.configure(state='normal')
        details.delete('1.0', 'end')
        details.insert('end', GROUPS[key][0] + '\n\n' + text)
        details.configure(state='disabled')
        if table.set(key, 'state') == '失败':
            details.see('end')

    def poll():
        while not events.empty():
            key, state, text = events.get()
            if not key:
                status.configure(text=state)
                single.state(['!disabled'])
                all_tests.state(['!disabled'])
                return
            table.item(key, tags=(state,))
            table.set(key, 'state', state)
            if state == '运行中':
                status.configure(text=GROUPS[key][0] + '…')
            log[key] = text
            display()
        window.after(100, poll)

    def start(keys):
        if not keys or single.instate(['disabled']):
            return
        single.state(['disabled'])
        all_tests.state(['disabled'])
        for key in keys:
            log.pop(key, None)
            table.set(key, 'state', '等待')
            table.item(key, tags=())
        threading.Thread(target=run, args=(keys, lambda *row: events.put(row))).start()
        poll()

    single = ttk.Button(bar, text='运行选中模块', command=lambda: start(table.selection()))
    single.pack(side='left', padx=8)
    all_tests = ttk.Button(bar, text='运行全部', command=lambda: start(tuple(GROUPS)))
    all_tests.pack(side='left')
    table.bind('<<TreeviewSelect>>', display)
    table.bind('<Double-1>', lambda event: start(table.selection()) if table.identify_row(event.y) else None)
    table.selection_set('formation')
    window.mainloop()


def main():
    parser = argparse.ArgumentParser(description='羁绊手帐 · 离线模块测试')
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--list', action='store_true', help='列出模块和用例文件')
    options.add_argument('--run', nargs='+', choices=GROUPS, help='按顺序运行选定模块')
    options.add_argument('--all', action='store_true', help='运行所有分组')
    options.add_argument('--worker', choices=GROUPS.keys() - JS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        return worker(args.worker)
    if args.list:
        for key, (label, _) in GROUPS.items():
            print(f'{key:<11} {label}   ' + ' '.join(f.name for f in files(key)))
        return 0
    if args.run or args.all:
        return run(args.run or GROUPS, lambda k, s, t: print(GROUPS[k][0] if k else '', s, t, flush=True))
    gui()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
