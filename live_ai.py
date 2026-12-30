"""测试器的 DeepSeek 设置，使用与手帐相同的本机配置。"""
import queue
import re
import threading
import tkinter as tk
from tkinter import messagebox

import ds_recovery as ds
import engine


_FONT = 'Microsoft YaHei UI'
_INK, _MUTED, _TEAL, _DANGER = '#193342', '#536d79', '#115c55', '#ac362a'


def _call(op, key='', enabled=False, *, mask_game=None, confirmed=False, screen_flags=False):
    """只向界面返回开关状态和固定提示，不转发响应正文、路径或凭据。"""
    if op not in ('ds-status', 'ds-test', 'ds-save', 'ds-clear'):
        return None, '不支持的操作。'
    payload = dict(op=op)
    if op in ('ds-test', 'ds-save'):
        payload.update(token=key.strip(), enabled=bool(enabled))
    if op=='ds-save' and mask_game is not None:
        payload.update(maskGame=mask_game,screenConfirmed=confirmed)
    try:
        if op in ('ds-save', 'ds-clear'):
            with engine.exclusive():
                result = ds.api(payload)
        else:
            result = ds.api(payload)
        if op == 'ds-test':
            # 试用新密钥时，测试响应中的 saved 仅表示临时内存里有密钥。
            return {}, '连接成功。若修改了密钥或开关，请点「保存 AI 设置」。'
        flags = {k:result.get(k) is True for k in ('enabled', 'saved', 'env')}
        if screen_flags:
            flags.update({k:result.get(k) is True for k in ('maskGame','screenNotice')})
        return flags, {'ds-status':'', 'ds-save':'已保存，手帐和测试器共用此设置。',
                       'ds-clear':'已关闭 AI 并清除本机密钥。环境变量保持原样。'}[op]
    except RuntimeError as exc:
        msg = str(exc)
        if msg in ('密钥格式无效。', '请先填写 API Key。', '启用前请填写 DeepSeek API Key。',
                   'Windows 无法读取或保护密钥，请重新设置。', 'DeepSeek 测试响应异常。',
                   'DeepSeek 连接超时或响应无法解析。', 'DeepSeek 未返回有效判断。'):
            return None, msg
        if msg == '另一窗口正在执行，请勿重复启动。':
            return None, '请等正在运行的任务结束后再修改 AI 设置。'
        code = re.match(r'DeepSeek 请求失败 HTTP ([1-5][0-9]{2})，', msg)
        if code:
            return None, 'DeepSeek 返回 HTTP ' + code[1] + '，请检查密钥、额度或网络。'
    except Exception:
        pass
    return None, ('连接测试失败，请检查密钥和网络。' if op == 'ds-test'
                  else '无法读写本机 AI 设置，请检查文件权限或重新填写密钥。')


def _probe(token, results):
    results.put(_call('ds-test', token))


class _Dialog(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.withdraw()
        self.title('DeepSeek 设置 · AI 辅助恢复')
        self.transient(parent)
        self.configure(bg='white')
        self.resizable(False, False)
        self.waiting = False
        self._pending = None
        self.enabled = tk.BooleanVar(self)
        self.mask_game = tk.BooleanVar(self)
        self.screen_seen = self.was_masked = False
        self.protocol('WM_DELETE_WINDOW', self.destroy)
        self.bind('<Escape>', self._close)

        def label(box, text, color=_INK, size=14, weight='normal', **kwargs):
            return tk.Label(box, text=text, bg=box['bg'], fg=color, font=(_FONT,-size,weight),
                            justify='left', anchor='w', wraplength=504, bd=0, **kwargs)

        def button(box, text, cmd, fg=_TEAL, bg='#e5f1f0'):
            return tk.Button(box, text=text, command=cmd, fg=fg, bg=bg, activebackground='#c4dfdb',
                             activeforeground=_INK, bd=0, relief='flat', font=(_FONT,-14,'bold'),
                             padx=12, pady=7, cursor='hand2', disabledforeground='#839aa1')

        header = tk.Frame(self, bg='#e5f1f0', padx=22, pady=14)
        header.pack(fill='x')
        label(header, 'DeepSeek  ·  AI 辅助恢复', _TEAL, 19, 'bold').pack(fill='x')
        self.state_label = label(header, '', _TEAL, 13)
        self.state_label.pack(fill='x', pady=(5,0))
        body = tk.Frame(self, bg='white', padx=22, pady=16)
        body.pack(fill='both')
        self.switch = tk.Checkbutton(body, variable=self.enabled, text='启用 AI 辅助操作恢复',
                                     command=self._changed, font=(_FONT,-15,'bold'), bd=0,
                                     fg=_INK, bg='white', activebackground='white', anchor='w')
        self.switch.pack(fill='x')
        self.mask_switch=tk.Checkbutton(body,variable=self.mask_game,text='发送前遮挡游戏信息',
                                      command=self._changed,font=(_FONT,-14),bd=0,bg='white',anchor='w')
        self.mask_switch.pack(fill='x')
        label(body, '与手帐共用。AI 恢复默认向 DeepSeek 发送完整游戏画面、关卡名及恢复步骤，可能包含昵称、好友留言和资源数量。遮挡仅隐藏部分信息。不会截取 Windows 桌面。', _MUTED, 13).pack(fill='x', pady=(4,10))
        label(body, 'DeepSeek API Key', _INK, 14, 'bold').pack(fill='x')
        self.entry = tk.Entry(body, show='●', exportselection=False, font=(_FONT,-16), width=40,
                              relief='flat', highlightthickness=1, highlightbackground='#b9cece',
                              highlightcolor=_TEAL)
        self.entry.pack(fill='x', ipady=6, pady=(6,5))
        self.entry.bind('<KeyRelease>', self._changed)
        label(body, '可在此粘贴新密钥。留空沿用本机密钥，其次使用环境变量。已有密钥不会回显。保存时使用 Windows 加密保护。', _MUTED, 13).pack(fill='x')
        label(body, '测试连接只发送探测文本，不发游戏截图，可能消耗少量额度。测试成功后仍需保存。', _MUTED, 13).pack(fill='x', pady=(9,0))
        self.feedback = label(body, '', _TEAL, 14, height=2)
        self.feedback.pack(fill='x', pady=(6,5))
        bar = tk.Frame(body, bg='white')
        bar.pack(fill='x')
        self.clear_button = button(bar, '清除本机密钥', self.clear_key, _DANGER, '#fff0ed')
        self.clear_button.pack(side='left')
        self.save_button = button(bar, '保存 AI 设置', self.save, 'white', _TEAL)
        self.save_button.pack(side='right')
        self.test_button = button(bar, '测试连接', self.probe)
        self.test_button.pack(side='right', padx=8)
        self._result(*_call('ds-status',screen_flags=True))
        self.update_idletasks()
        width = max(552, self.winfo_reqwidth())
        height = self.winfo_reqheight()
        x = parent.winfo_rootx() + (parent.winfo_width()-width)//2
        y = parent.winfo_rooty() + (parent.winfo_height()-height)//2
        self.geometry(f'{width}x{height}+{max(0,x)}+{max(0,y)}')
        self.deiconify()
        self.grab_set()
        self.entry.focus_set()

    def _close(self, event):
        self.destroy()
        return 'break'

    def destroy(self):
        if getattr(self,'_pending',None):
            self.after_cancel(self._pending)
            self._pending = None
        super().destroy()

    def _changed(self, event=None):
        if not self.waiting:
            self.feedback.configure(text='修改后请点「保存 AI 设置」。', fg=_MUTED)

    def _result(self, flags, message):
        if flags:
            self.entry.delete(0, 'end')
            self.enabled.set(flags['enabled'])
            self.screen_seen=flags.get('screenNotice',False)
            self.was_masked=flags.get('maskGame',False)
            self.mask_game.set(self.was_masked)
            if flags['enabled'] and not self.screen_seen:
                message='保存并确认发送范围前，沿用旧版遮挡。'
            self.state_label.configure(text='   ·   '.join((
                '已启用' if flags['enabled'] else '已关闭',
                '本机已保存密钥' if flags['saved'] else '本机未保存密钥',
                '检测到环境变量' if flags['env'] else '未设置环境变量')))
        self.feedback.configure(text=message, fg=_DANGER if flags is None else _TEAL)

    def save(self):
        if not self.waiting:
            mask=self.mask_game.get()
            confirm=self.enabled.get() and (not self.screen_seen or (self.was_masked and not mask))
            if confirm:
                scope=('已选择遮挡，仍可能保留部分玩家信息。' if mask else
                       '默认发送完整游戏画面，可能包含昵称、好友信息、留言和资源数量。')
                if not messagebox.askokcancel('确认启用 AI 辅助恢复',scope+'\n\n出现异常时，手帐会向 DeepSeek 在线服务发送游戏画面、关卡名和恢复步骤，按 API 用量计费。不会截取 Windows 桌面。\n\n确认保存吗？',parent=self):
                    self.feedback.configure(text='已取消，原设置保持不变。',fg=_MUTED)
                    return
            self._result(*_call('ds-save',self.entry.get(),self.enabled.get(),mask_game=mask,
                                confirmed=confirm,screen_flags=True))

    def clear_key(self):
        if self.waiting:
            return
        if messagebox.askyesno('清除本机密钥', '将关闭手帐和测试器共用的 AI 功能，并删除当前 Windows 用户保存的 DeepSeek 密钥。环境变量保持不变。确定清除吗？',
                               icon='warning', parent=self, default='no'):
            self._result(*_call('ds-clear'))

    def _busy(self, busy):
        self.waiting = busy
        for w in (self.test_button,self.save_button,self.clear_button,self.entry,self.switch,self.mask_switch):
            w.configure(state='disabled' if busy else 'normal')

    def probe(self):
        if self.waiting:
            return
        results = queue.Queue()
        token = self.entry.get()
        self._busy(True)
        self.feedback.configure(text='正在测试 DeepSeek 连接…', fg=_MUTED)
        threading.Thread(target=_probe, args=(token,results), daemon=True).start()

        def receive():
            self._pending = None
            try:
                response = results.get_nowait()
            except queue.Empty:
                self._pending = self.after(90, receive)
                return
            self._busy(False)
            self._result(*response)
        self._pending = self.after(90, receive)


def open_dialog(parent):
    """非阻塞地打开设置，调用者可使用返回的窗口进行界面自检。"""
    for child in parent.winfo_children():
        if isinstance(child,_Dialog):
            child.lift()
            child.focus_set()
            return child
    return _Dialog(parent)
