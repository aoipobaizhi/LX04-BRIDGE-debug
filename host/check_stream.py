"""Exercise the video window, cursor mapping and stream lifecycle without moving the OS mouse."""
from types import SimpleNamespace
import time
import ctypes
from unittest.mock import patch

import screen_mirror as m


def main():
    m._self_check()
    dt = m.FRAME_INTERVAL
    due = 1.
    for i in range(57):
        due = m._next_capture_at(due, due+.0008, dt)
    assert abs(due-2.) < 1e-9, "sleep overshoot drifted the video cadence"
    for start in (2.012, 2.5, 10.):
        assert m._next_capture_at(due, start, dt) == start+dt, "burst after stall or idle"
    meter = m._DeliveryMeter()
    for i in range(101):
        meter.record(1+i/50, .111 if i == 50 else .011)
    assert meter.read(3) == (50, 12, 111)
    assert meter.read(4) is None
    for i in range(11):
        meter.record(5+i/4, .01)
    assert meter.read(7.5) is None, "do not count keepalives as active streaming"
    window = m.ScreenSender(None)
    window._pending = {1:1., 2:1.018}
    assert window._window_full(1.036, False), "never queue a third JPEG"
    assert not window._window_full(1.036, True), "short gap can absorb one more video frame"
    assert window._window_full(1.060, True), "long gap must apply backpressure"
    window._send_s = .050
    assert window._window_full(1.036, True), "slow link must keep the two-frame limit"
    window._send_s = .020
    window._pending[3] = 1.036
    assert window._window_full(1.044, True), "never allow a fourth frame"
    mon = m.Monitor("screen", 2, -800, 1080, 800, 480, False)
    pos = SimpleNamespace(x=-799, y=1090)
    info = SimpleNamespace(flags=1, hCursor=1, ptScreenPos=pos)
    shapes = {1: "text"}
    assert m._pointer(mon, info, shapes) == (1, 10, "text")
    pos.x, pos.y = -1, 1559
    assert m._pointer(mon, info, {}) == (799, 479, "arrow")
    for pos.x, pos.y in [(0, 1559), (-801,1080), (-1,1560), (-1,1079)]:
        assert m._pointer(mon, info, shapes) == (-1, -1, "")
    wide = m.Monitor("wide", 1, 0, 0, 1920, 1080, True)
    pos.x, pos.y = 960, 540
    assert m._pointer(wide, info, shapes) == (400, 240, "text")
    for info.flags in (0, 2, 3):
        assert not m._pointer(wide, info, shapes)[2]
    assert "hand" in m._cursor_shapes().values()
    def read_and_clear_size(ptr):
        info = ptr._obj
        assert info.cbSize == ctypes.sizeof(info)
        info.cbSize = 0
        return True
    cursor_info = m.CURSORINFO()
    with patch.object(m.user32, "GetCursorInfo", side_effect=read_and_clear_size):
        for _ in range(20):
            assert m._read_cursor(cursor_info)
    cursor, video = [], []
    def send(buf, seq):
        video.append(seq)
        sender.note_ack(seq)
        return True
    sender = m.ScreenSender(send)
    sender.send_cursor = lambda *args: cursor.append(args)
    with patch.object(m, "list_monitors", return_value=[mon]), \
         patch.object(m, "_enum_monitors", return_value=[mon]), \
         patch.object(m, "_Grabber") as grabber, \
         patch.object(m, "_pointer", return_value=(55, 40, "hand")), \
         patch.object(m.user32, "GetCursorInfo", return_value=True):
        grabber.return_value.grab.return_value = b"same"
        sender.start("screen", extended=True)
        time.sleep(.19)
        assert video and len(video)==1 and cursor == [(55,40,"hand",True)],(video,cursor)
        grabber.assert_called_once_with(True)
        sender.pause()
        time.sleep(.08)
        assert cursor[-1]==(-1,-1,"",True)
        sender.resume()
        time.sleep(.42)
        sender.stop()
        assert cursor[-1]==(55,40,"hand",True) and len(video)==2
        sender.send_cursor = None
        sender.start("screen", extended=True)
        time.sleep(.09)
        sender.stop()
        grabber.assert_called_with(False)
    print("PASS: bounded ACK window, frame pacing, delivery stats, stale ACK, letterbox, clipping, shapes, pause, keepalive, legacy fallback")


if __name__ == "__main__":
    main()
