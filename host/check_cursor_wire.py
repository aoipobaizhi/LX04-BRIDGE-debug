"""Run actual PC cursor polling, control framing and mode gating against a local sink."""
import time,json,ctypes as c
from types import SimpleNamespace
from unittest.mock import patch

import protocol, screen_mirror as m, pc_host as h
packets=[]
def collect(packet):
    msg,flags,seq,tms,n=protocol.try_decode_header(packet[:16])
    assert msg==protocol.CONTROL and n==len(packet)-16
    body=json.loads(packet[16:])
    assert body['cmd']=='cursor' and body['extended'] is True
    packets.append((body['x'],body['y'],body['shape']))
app=h.HostApp.__new__(h.HostApp)
app.client=h.BridgeClient(lambda *args: None)
app.client.sock=SimpleNamespace(sendall=collect)
app.connected=app._viewing_desktop=True
app.mirror=m.ScreenSender(lambda buf,seq: app.mirror.note_ack(seq) or True)
app.mirror.send_cursor=app._send_cursor
mon=m.Monitor("secondary",2,1120,1080,800,480,False)
count=0
def simulate(ref):
    global count
    i=ref._obj
    assert i.cbSize==c.sizeof(i)
    i.cbSize=0
    i.flags=1
    i.hCursor=42
    i.ptScreenPos.x=1120+count*10
    i.ptScreenPos.y=1220
    count+=1
    return 1
with patch.object(m,'list_monitors',return_value=[mon]), patch.object(m,'_enum_monitors',return_value=[mon]), patch.object(m.user32,'GetCursorInfo',side_effect=simulate), patch.object(m,"_Grabber") as g:
    g.return_value.grab.return_value=b"frame"
    app.mirror.start(mon.key,extended=True)
    until=time.monotonic()+4
    while count<82 and time.monotonic()<until:time.sleep(.02)
    app.mirror.stop()
    assert packets==[(x,140,'arrow') for x in range(0,800,10)]+[(-1,-1,'')],len(packets)
print("OK, 80 updates followed by hide, actual host and control encoding with synthetic coordinates.")
