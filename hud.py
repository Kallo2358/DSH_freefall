"""Private stdio link to a non-activating Freefall companion, one per MCP process."""
import json
from pathlib import Path
import secrets
import subprocess
import sys
import threading


class Companion:
    def __init__(self):
        self.child = None
        self.ident = None
        self.reply = threading.Event()
        self.allowed = False
        self.stopped = False
        self.kill = None
        self.point = None
        self.hwnds = set()
        self.pid = None

    def reset(self):
        self.stopped = False

    def is_own_window(self, hwnd):
        return int(hwnd) in self.hwnds if hwnd else False

    def read(self, child):
        try:
            for line in child.stdout:
                data = json.loads(line)
                if child != self.child:
                    continue
                if data.get('ready'):
                    self.pid = data.get('pid')
                    self.hwnds = {int(h) for h in data.get('hwnds', []) if h}
                    continue
                if data.get('key') == 'stop':
                    self.stopped = True
                    self.allowed = False
                    if self.kill:
                        self.kill.trigger('用户已停止')
                    self.reply.set()
                    continue
                if data.get('id') != self.ident:
                    continue
                self.allowed = data.get('key') == 'allow'
                self.reply.set()
        finally:
            try:
                import ctypes
                ctypes.windll.user32.SystemParametersInfoW(0x0057, 0, None, 0)
            except Exception:
                pass
            if child == self.child:
                self.hwnds = set()
                self.pid = None
                self.stopped = True
                if self.kill:
                    self.kill.trigger('悬浮控件已关闭')
                self.reply.set()

    def _ensure_child(self):
        if not self.child or self.child.poll() is not None:
            self.hwnds = set()
            self.pid = None
            self.child = subprocess.Popen(
                [sys.executable, '-X', 'utf8', str(Path(__file__).with_name('companion.py'))],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                encoding='utf8',
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            threading.Thread(target=self.read, args=(self.child,), daemon=True).start()

    def send(self, state, **kwargs):
        self._ensure_child()
        self.ident = secrets.token_hex(12)
        payload = json.dumps(dict(id=self.ident, state=state, **kwargs), ensure_ascii=False) + '\n'
        try:
            self.child.stdin.write(payload)
            self.child.stdin.flush()
        except OSError:
            self.child = None
            self._ensure_child()
            self.child.stdin.write(payload)
            self.child.stdin.flush()

    def confirm(self, title, action, *, center_top=False):
        if self.stopped:
            return False
        self.allowed = False
        self.reply.clear()
        if center_top:
            options = {'center_top': True}
        else:
            options = {} if self.point is None else {'point': self.point}
        title = ' '.join(str(title).split())[:55].replace(' - Notepad', ' - 记事本')
        action = ' '.join(str(action).split())[:80]
        self.send('Confirm', label=f'{title}  ·  {action}', banner=action, **options)
        return self.reply.wait(33) and self.allowed and not self.stopped

    def confirm_task(self, summary):
        summary = ' '.join(str(summary).split())[:70]
        return self.confirm('Freefall 桌面操控（本次任务）', summary, center_top=True)


hud = Companion()
