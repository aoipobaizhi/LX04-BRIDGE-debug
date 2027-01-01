"""Use loopback and synthetic input only. No LX04 or active desktop needed."""
import ctypes
import socket
import threading
import time
from unittest.mock import Mock, patch

import avc_stream as avc
import pc_host as host
import protocol
import screen_mirror as screen
from qt_ui import Var


def loopback():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.settimeout(2)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        peer = socket.create_connection(listener.getsockname(), timeout=2)
        try:
            return listener.accept()[0], peer
        except OSError:
            peer.close()
            raise


def video():
    ack = threading.Event()
    client = host.BridgeClient(lambda kind, seq: ack.set() if (kind, seq) == ("video_ack", 5) else None)
    client.alive = True
    client.VIDEO_TIMEOUT = 0.18
    old, peer = loopback()
    with old, peer:
        client._attach_video(old)
        time.sleep(0.42)
        assert client.video_sock is old, "status mode closed a healthy channel"
        assert client.send_video(bytes(128), 5)
        header = protocol.encode(protocol.VIDEO_ACK, b"", seq=5)
        peer.sendall(header[:3])
        time.sleep(0.02)
        peer.sendall(header[3:])
        assert ack.wait(1)
        time.sleep(0.4)
        assert client.video_sock is old, "ACK did not reset the watchdog"
        assert client.send_video(bytes(128), 6, True)
        client._video_thread.join(1.5)
        assert client.video_sock is None and client.alive, "stalled video must not stop audio"
    new, peer = loopback()
    with new, peer:
        client._attach_video(new)
        client.close_video(old)
        assert client.video_sock is new and client.send_video(bytes(128), 7)
        client.close_video()
        client._video_thread.join(1)
        assert not client._video_thread.is_alive()
    print("PASS: idle socket, split ACK, stalled stream, replacement socket")


def startup():
    app = host.HostApp.__new__(host.HostApp)
    app._closing = app._connect_cancelled = app._connecting = app._reviving = False
    app.transport = Var("wifi")
    app.wifi_ip = Var("192.0.2.1")
    app.wifi_token = Var("test-only")
    app.wifi_code = Var("")
    app.client, app._log, app._wifi_auth = Mock(), Mock(), Mock()
    app._connect_abort = Mock()
    wait = app._connect_abort.wait
    wait.return_value = False
    app.client.connect.side_effect = [OSError(), OSError(), None]
    app._open_wifi_lan(True)
    assert [a.args[0] for a in wait.call_args_list] == [3, 8]
    assert app.client.connect.call_count == 3 and app._wifi_auth.call_count == 1
    for auto, cancel, rejected, expected in (
            (True, False, False, 5), (False, False, False, 1),
            (True, True, False, 1), (True, False, True, 1)):
        app.client.reset_mock()
        wait.reset_mock()
        wait.return_value = cancel
        app.client.connect.side_effect = None if rejected else OSError("offline")
        app._wifi_auth.side_effect = RuntimeError("reject")
        try:
            app._open_wifi_lan(auto)
        except (RuntimeError, ConnectionError):
            pass
        else:
            raise AssertionError("unexpected successful connection")
        assert app.client.connect.call_count == expected
        if expected == 5:
            assert [a.args[0] for a in wait.call_args_list] == [3, 8, 15, 30]
    app._session = app.connected = True
    with patch.object(host.threading, "Thread") as worker:
        app._begin_revive()
        worker.assert_not_called()
    app.root, app._handle_event, app._touch = Mock(), Mock(), Mock()
    app.client.generation = 1
    app._on_bridge_event("disconnected", "")
    app.client.generation = 2
    app.root.after.call_args.args[1]()
    app._handle_event.assert_not_called()
    print("PASS: network retries, manual attempt, cancellation, pairing refusal, stale reconnect")


def desktop():
    mon = screen.Monitor("test", 2, 0, 1000, 800, 480, False)
    # Exercise the real pixel comparison without acquiring a desktop DC.
    capture = avc.RawCapture.__new__(avc.RawCapture)
    pixels = ctypes.create_string_buffer(800 * 480 * 4)
    capture.bits = ctypes.addressof(pixels)
    capture.view = memoryview(pixels).cast("B")
    capture.box = capture.last = capture.src = capture.dc = None
    capture.last_at = capture.active_until = 0.
    quality = screen.pick_quality("高清")
    with patch.object(avc, "gdi"), patch.object(avc.time, "perf_counter") as now:
        now.return_value = 1.
        assert capture.grab(mon, quality) and not capture.idle
        now.return_value = 3.
        assert capture.grab(mon, quality) and capture.idle
        now.return_value = 3.02
        assert capture.grab(mon, quality) is None and capture.idle
        capture.view[0] = 100
        assert capture.grab(mon, quality) and not capture.idle
        now.return_value = 3.1
        assert capture.grab(mon, quality), "decoder still needs the final frames"
    sender = screen.ScreenSender(lambda *args: True)
    sender.video_format = lambda: 1
    sender.send_cursor = lambda *args: None
    with patch.object(screen, "list_monitors", return_value=[mon]), \
         patch.object(screen, "_enum_monitors", return_value=[mon]), \
         patch.object(screen, "_read_cursor", return_value=False) as cursor, \
         patch.object(screen, "_cursor_shapes", return_value={}), \
         patch.object(screen, "_Grabber"), patch.object(avc, "RawCapture") as raw:
        capture = raw.return_value
        capture.grab.return_value = None
        def measure(idle):
            capture.idle = idle
            time.sleep(0.12)
            first = capture.grab.call_count
            t = time.monotonic()
            time.sleep(0.8)
            return (capture.grab.call_count-first)/(time.monotonic()-t)
        try:
            sender.start("test", extended=True)
            active = measure(False)
            before = cursor.call_count
            idle = measure(True)
            assert cursor.call_count - before > 25, "idle throttled the cursor"
            resumed = measure(False)
            assert 0 < idle < 24 and min(active,resumed) > idle*1.4, (active,idle,resumed)
            print("PASS: simulated captures/s active, idle, resumed", *(round(n,1) for n in (active,idle,resumed)))
        finally:
            sender.stop()


if __name__ == "__main__":
    video()
    startup()
    desktop()
