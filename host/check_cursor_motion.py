"""Test the cursor fast path, reliable fallback and Android renderer without a device."""
import base64
from pathlib import Path
import struct
import subprocess
import tempfile
from unittest.mock import patch
import cursor_sprite as sprite


def test_link():
    sent = []
    udp = []
    def send(*args, **payload):
        sent.append((args, payload))
    active = False
    with patch.object(sprite.socket, "socket") as sock, patch.object(sprite.time, "perf_counter") as clock:
        sock.return_value.send.side_effect=udp.append
        link = sprite.MotionLink("127.0.0.1",lambda:active)
        clock.return_value=1
        link.update(send,(30,30,"arrow"),True,{"icon":1},False)
        key = base64.b64decode(sent[0][1]["motion"])
        assert len(key)==16 and not udp
        clock.return_value=1.02
        link.update(send,(34,47,"arrow"),True,{"icon":1},False)
        assert len(udp)==1 and len(sent)==2
        assert struct.unpack("<4s16sQhh",udp[-1])==(b"LXC1",key,1020,34,47)
        active=True
        clock.return_value=1.04
        link.update(send,(47,61,"arrow"),True,{"icon":1},False)
        assert len(udp)==2 and len(sent)==2
        clock.return_value=1.07
        link.update(send,(47,61,"arrow"),True,{"icon":1},True)
        assert sent[-1][1]["still"] and len(sent)==3
        clock.return_value=1.08
        link.update(send,(48,63,"hand"),True,{"icon":2},False)
        assert base64.b64decode(sent[-1][1]["motion"])!=key
        sock.return_value.send.side_effect=OSError("blocked")
        clock.return_value=1.09
        link.update(send,(55,71,"hand"),True,{"icon":2},False)
        assert link.sock is None and sent[-1][1]["motion"]=="" and len(sent)==5
        link.update(send,(-1,-1,""),True,{},False)
        assert sent[-1][0][2]==""

        # Three samples within one Windows GetTickCount64 tick must survive.
        # A slow cursor-icon render should not change the point's timestamp.
        clock.return_value = 3.055
        for i in range(3):
            link.update(send,(10+i,31,"arrow"),True,{},False,
                        sampled_at=3.0005+i*.007)
        assert [msg["tick"] for _,msg in sent[-3:]] == [3000,3007,3014]


CHECK="""package com.lx04.pcbridge;
public class CursorCheck {
    public static void main(String[] args) {
        CursorMotion p = new CursorMotion();
        assert p.accept(1000,100,10,1,false);
        assert p.accept(1010,140,10,6,false);
        assert p.hasPendingSample();
        p.sampleAt(15);
        assert p.x()>=100 && p.x()<=140 && p.y()==10;
        assert !p.accept(1004,112,10,14,false);
        assert !p.accept(1010,140,10,15,false);
        p.sampleAt(30);
        assert p.x()==140 && !p.hasPendingSample();
        assert p.accept(1040,140,10,42,true);
        p.sampleAt(66);
        assert p.x()==140;
        p.clear();
        assert !p.hasPendingSample();
        assert p.accept(70,781,456,300,false);
        assert p.accept(78,799,479,308,false);
        p.sampleAt(312);
        assert p.x()<=799 && p.y()<=479;
        assert p.accept(78,799,479,315,true);
        p.sampleAt(341);
        assert p.x()==799 && p.y()==479;
        p.clear();
        assert p.accept(0,25,87,10,false);
        p.sampleAt(11);
        assert p.x()==25;
        for (int sign : new int[]{-1,1}) {
            p.clear();
            int origin=sign>0?10:700, prev=origin;
            for (int ms=0;ms<620;ms++) {
                if (ms%7==0 && ms<560 && (ms/7)%9!=0) {
                    p.accept(1000+ms,origin+sign*ms,150,ms+10,false);
                }
                if (ms%17==0 && ms>=17) {
                    p.sampleAt(ms+10);
                    assert (p.x()-prev)*sign>=0;
                    assert (p.x()-origin)*sign<=ms;
                    prev=p.x();
                }
            }
            assert p.x()==origin+sign*553;
        }
    }
}"""


def main():
    test_link()
    src=Path(__file__).resolve().parents[1]/"app/src/main/java/com/lx04/pcbridge/CursorMotion.java"
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        (root/"CursorCheck.java").write_text(CHECK, encoding="utf8")
        subprocess.run(["javac","-encoding","UTF-8","--release","8","-d",".",str(src),"CursorCheck.java"],
                       cwd=root,check=True)
        subprocess.run(["java","-ea","-cp",".","com.lx04.pcbridge.CursorCheck"],cwd=root,check=True)
    print("PASS: UDP, TCP fallback, shape change, stop, reordering, edge clamping, no overshoot or reverse jumps")


if __name__=="__main__":
    main()
