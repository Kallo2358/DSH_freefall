import time
import win32gui
from hud import hud
h=win32gui.GetForegroundWindow()
for state in ['Thinking','Confirm','Working','Done','Error','Paused','Hidden']:
    hud.send(state,**({'label':'记事本 · 输入“你好世界”（演示）'} if state=='Confirm' else {}))
    time.sleep(1)
    print(state,hud.child.poll(),hud.stopped,win32gui.GetForegroundWindow()==h,flush=True)
    assert hud.child.poll() is None
hud.child.stdin.close()
print(hud.child.wait(4))
