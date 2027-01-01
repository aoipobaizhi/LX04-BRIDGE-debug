"""Check Windows icon extraction and on-wire caching with a simulated hover, no mouse movement."""
import base64
import ctypes as c
import json
import struct
import time
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtGui import QImage
import protocol, screen_mirror as m, pc_host as h, cursor_sprite as sp


def main():
    anih = struct.pack("<4sI9I",b"anih",36,36,3,3,0,0,0,0,6,1)
    rate = struct.pack("<4sI3I",b"rate",12,1,6,12)
    assert sp._timing(b"RIFF1234ACON"+anih+rate) == [17,100,200]
    m._thread_dpi()
    arrow = m.user32.LoadCursorW(None,32512)
    hand = m.user32.LoadCursorW(None,32649)
    assert arrow and hand and arrow != hand
    packets=[]
    def collect(packet):
        msg,flags,seq,tms,n=protocol.try_decode_header(packet[:16])
        if msg==protocol.CONTROL and n==len(packet)-16:
            packets.append(json.loads(packet[16:]))
    app=h.HostApp.__new__(h.HostApp)
    app.client=h.BridgeClient(lambda *args: None)
    app.client.sock=SimpleNamespace(sendall=collect)
    app.connected=app._viewing_desktop=True
    app.mirror=m.ScreenSender(lambda buf,seq: app.mirror.note_ack(seq) or True)
    app.mirror.send_cursor=app._send_cursor
    app.mirror.cursor_art=True
    mon=m.Monitor("secondary",2,1120,1080,800,480,False)
    count=0
    def simulate(ref):
        nonlocal count
        i=ref._obj
        assert i.cbSize==c.sizeof(i)
        i.cbSize=0
        i.flags=1
        i.hCursor=hand if 20<=count<50 else arrow
        i.ptScreenPos.x=1120+count*10
        i.ptScreenPos.y=1220
        count+=1
        return 1
    with patch.object(m,'list_monitors',return_value=[mon]), patch.object(m,'_enum_monitors',return_value=[mon]), \
            patch.object(m.user32,'GetCursorInfo',side_effect=simulate), patch.object(m,"_Grabber") as g:
        g.return_value.grab.return_value=b"frame"
        app.mirror.start(mon.key,extended=True)
        until=time.monotonic()+5
        while count<82 and time.monotonic()<until:time.sleep(.02)
        app.mirror.stop()
    assert len(packets)==81 and packets[-1]['x']==-1
    assert [i for i,p in enumerate(packets) if "art" in p]==[0,20]
    assert [p.get('icon') for p in packets]==[1]*20+[2]*30+[1]*30+[None]
    for i,handle in [(0,arrow),(20,hand)]:
        art=packets[i]['art']
        w,hgt,hx,hy=sp._geometry(handle)
        assert (hx,hy)==(art["x"],art["y"])
        png=base64.b64decode(art["png"])
        img=QImage.fromData(png)
        assert not img.isNull() and img.hasAlphaChannel()
        assert img.width()==w and img.height()==hgt*len(art["ms"])
        rgba=img.convertToFormat(QImage.Format_RGBA8888)
        data=bytes(rgba.constBits())
        assert 0 in data[3::4] and max(data[3::4])>0
        print(packets[i]["shape"], "size",w,hgt,"ms",art["ms"],"hotspot",hx,hy,"bytes",len(png))
    print("PASS: two cursor strips for 80 positions, reuse on return, hide on exit")


if __name__=="__main__":
    main()
