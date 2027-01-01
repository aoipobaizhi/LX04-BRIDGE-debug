"""Offline codec regression tests. No desktop capture or network access."""
from threading import Event, Thread
from unittest.mock import patch
import sys

import screen_mirror as m
import avc_stream as a


def cold_start():
    # Startup can exceed the ACK deadline even on a fast link. The clock
    # below is simulated, so this test does not depend on actual GPU speed.
    seen = []
    ready = Event()
    now = [1.]
    def send(data, seq, fmt):
        seen.append((data, fmt, sender._pending[seq]))
        sender.note_ack(seq)
        ready.set()
        return True
    sender = m.ScreenSender(send)
    sender._stop = Event()
    sender._latest = ((b"stale", "高清", 2), now[0])
    class SlowEncoder:
        def __init__(self, quality, fmt):
            assert not sender._pending
            self.level, self.video_format = quality, fmt
            now[0] += .6
            with sender._wake:
                sender._latest = ((b"fresh", quality, fmt), now[0])
        def encode(self, data):
            assert not sender._pending
            now[0] += .03
            return data
    with patch.object(a, "Encoder", SlowEncoder), patch.object(m, "_clock", lambda: now[0]):
        worker = Thread(target=sender._send_loop, args=(sender._stop,), daemon=True)
        sender._threads = [worker]
        worker.start()
        try:
            assert ready.wait(1), sender.error
            assert seen == [(b"fresh", 2, now[0])] and not sender._pending
            assert 0 < sender._send_s < m.FRAME_INTERVAL
        finally:
            sender.stop()
    print("PASS: slow encoder startup uses latest frame and excludes encoding from ACK time")


def switch():
    mon = m.Monitor("test", 2, 800, 0, 800, 480, False)
    video, jpeg = Event(), Event()
    healthy = True

    def send(data, seq, avc=False):
        assert data == (b"avc" if avc else b"jpeg")
        sender.note_ack(seq)
        (video if avc else jpeg).set()
        return True

    sender = m.ScreenSender(send)
    sender.video_format = lambda: int(healthy)
    sender.send_cursor = lambda *args: None
    with patch.object(m, "list_monitors", return_value=[mon]), \
         patch.object(m, "_enum_monitors", return_value=[mon]), \
         patch.object(m, "_pointer", return_value=(-1, -1, "")), \
         patch.object(m, "_Grabber") as fallback, patch.object(a, "RawCapture") as raw, \
         patch.object(a, "Encoder") as enc:
        raw.return_value.grab.return_value = (object(), "高清")
        enc.return_value.level = "高清"
        enc.return_value.video_format = 1
        enc.return_value.encode.return_value = b"avc"
        fallback.return_value.grab.return_value = b"jpeg"
        try:
            sender.start("test", extended=True)
            assert video.wait(2) and not jpeg.is_set()
            healthy = False
            assert jpeg.wait(2) and raw.return_value.close.called
            video.clear()
            healthy = True
            assert video.wait(2)
            jpeg.clear()
            enc.return_value.encode.side_effect = RuntimeError("missing encoder")
            assert jpeg.wait(2) and sender.blocked_codecs & 2
        finally:
            sender.stop()
    print("PASS: H.264, JPEG fallback on receiver failure, resume and encoder failure")


def negotiation():
    legacy = {"avcStream":True}
    speaker = {"avcStream":True,"videoV2":True}
    status = {"avcReady":True,"videoReady":14}
    assert m.choose_codec("auto",legacy,status)==1
    assert m.choose_codec("vp8",legacy,status)==1
    assert m.choose_codec("auto",{},status)==0
    assert m.choose_codec("auto",speaker,{})==0
    assert m.choose_codec("vp8",speaker,{"videoReady":"unknown"})==0
    assert [m.choose_codec(mode,speaker,status) for mode in m.VIDEO_MODES]==[2,2,3,1,0]
    assert [m.choose_codec("vp8",speaker,status,mask) for mask in (0,8,12,14)]==[3,2,1,0]
    assert m.choose_codec("auto",speaker,{"videoReady":2})==1
    assert m.choose_codec("auto",speaker,{"videoReady":8})==0
    assert m.choose_codec("avc",speaker,status,2)==0
    header = bytes.fromhex("00000001650145")
    for padding in ("0000010cffff80", "000000010c80"):
        assert a.strip_avc_padding(header+bytes.fromhex(padding))==header
    for other in ("0000010cff80ff", "00000001060680","0000010cffff800000010141"):
        payload = header+bytes.fromhex(other)
        assert a.strip_avc_padding(payload)==payload
    print("PASS: codec preferences, peer fallback and padding checks")


def roundtrip(fmt, name):
    for quality in a.BITRATES:
        encoder = a.Encoder(quality,fmt)
        decoder = a.av.CodecContext.create(name, "r")
        decoder.thread_count = 1
        count = 0
        for i in range(64):
            raw = a.av.VideoFrame(800, 480, "bgra")
            raw.planes[0].update(bytes([i*4, 100, 140, 255])*(800*480))
            payload = encoder.encode(raw)
            if i == 0 and fmt==1:
                assert payload.startswith(bytes.fromhex("0000000167"))
                assert bytes.fromhex("0000000168") in payload
            frames = decoder.decode(a.av.Packet(payload))
            assert len(frames) == 1
            assert frames[0].width == 800 and frames[0].height == 480
            assert not decoder.has_b_frames
            count += 1
        print("PASS:", name, quality, count, "frames")


if __name__ == "__main__":
    negotiation()
    cold_start()
    switch()
    if "--nvenc" in sys.argv:
        for fmt,name in enumerate(("h264","hevc","vp8"),1):
            roundtrip(fmt, name)
