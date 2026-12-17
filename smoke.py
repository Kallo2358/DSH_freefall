"""Interactive smoke test confined to a new, empty, disposable EDIT window."""
import asyncio, os, threading, time, json
import win32gui as g, win32con as c, win32process
import server
from freefall.types import Frame,DisplayGeometry

title='Freefall verification '+str(os.getpid())
h=g.CreateWindowEx(c.WS_EX_TOPMOST,'EDIT',title,c.WS_OVERLAPPEDWINDOW|c.WS_VISIBLE|c.ES_MULTILINE,140,140,540,260,0,0,0,None)
if g.GetForegroundWindow()!=h:
    try: g.SetForegroundWindow(h)
    except g.error: pass
for _ in range(100):
    if g.GetForegroundWindow()==h: break
    g.PumpWaitingMessages()
    time.sleep(.05)
assert g.GetForegroundWindow()==h, "测试窗口未获得焦点"
errors=[]
async def test():
    await asyncio.sleep(.5)
    
    target=server.window(h)
    assert target[1][1]==os.getpid()
    x,y,r,b=target[2]
    frame=Frame(b'',r-x,b-y,0,display=DisplayGeometry(0,x,y,r-x,b-y,1))
    assert server.root_at(x+90,y+90)==h
    metadata,image=await server.freefall_window("")
    assert image.data.startswith(bytes([255,216]))
    token=json.loads(metadata)["token"]
    d=server.ticket[2].display
    px=round((x+90)*server.ticket[2].width/d.width_pt)
    py=round((y+90)*server.ticket[2].height/d.height_pt)
    line=f"click {px} {py}"
    def fixture_only(_,action):
        return action in [f"单击 {px} {py} 左键",'输入 "你好世界"'] and g.GetForegroundWindow()==h and server.window(h)==target and server.root_at(x+90,y+90)==h
    server.confirm=fixture_only
    result=await server.freefall_input(token,line,'type "你好世界"')
    assert isinstance(result,list),str(result)
    assert json.loads(result[0])["completed"]==2
    print("action and follow-up frame OK")
    await asyncio.sleep(.2)
    assert '你好世界' in g.GetWindowText(h)
    print('EDIT verified')
def run():
    try: asyncio.run(test())
    except BaseException as err: errors.append(err)
t=threading.Thread(target=run)
t.start()
while t.is_alive():
    g.PumpWaitingMessages()
    time.sleep(.01)
g.DestroyWindow(h)
if errors: raise errors[0]



