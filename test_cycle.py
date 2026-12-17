import asyncio,json,server
from unittest.mock import AsyncMock,patch
from PIL import Image
async def test():
    with patch.object(server.gui,'GetForegroundWindow',return_value=1),patch.object(server,'window',return_value=(1,(1,1),(0,0,100,100))),patch.object(server,'visible_windows',return_value={}),patch.object(server.ImageGrab,'grab',return_value=Image.new('RGB',(200,200))),patch.object(server.hud,'send'),patch.object(server,'execute',AsyncMock(return_value={'injected':True})):
        frame=await server.freefall_window()
        for _ in range(2):
            token=json.loads(frame[0])['token']
            frame=await server.freefall_input(token,'click 20 20')
            data=json.loads(frame[0])
            assert data['injected'] and data['token']!=token
        server.ticket=(*server.ticket[:3],0,server.ticket[4])
        before=server.execute.await_count
        stale=await server.freefall_input(data["token"],"click 20 20")
        assert json.loads(stale[0])["completed"]==0 and server.execute.await_count==before
        batch=await server.freefall_input(json.loads(stale[0])["token"],"click 20 20",'type "hello"')
        assert json.loads(batch[0])["completed"]==2
        print("expired and batch OK")
        print('two simulated input/frame cycles OK')
asyncio.run(test())
