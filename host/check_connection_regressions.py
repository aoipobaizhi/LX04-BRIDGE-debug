"""Check partial reads and cancelled connects without loading Windows audio/UI."""
from __future__ import annotations

import ast
import socket
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


def main() -> None:
    tree = ast.parse(Path(__file__).with_name("pc_host.py").read_text(encoding="utf-8-sig"))
    host = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "HostApp")
    clock = SimpleNamespace(now=0.0)
    env = {"socket": socket, "time": SimpleNamespace(monotonic=lambda: clock.now),
           "threading": threading}
    names = {"connect", "disconnect", "_connect_done", "_connect_failed", "_cancel_connect",
             "_connect_worker", "_begin_revive", "_revive_worker", "_on_revived", "_handle_event"}
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_read_exact_idle"]
    nodes += [n for n in host.body if isinstance(n, ast.FunctionDef) and n.name in names]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "pc_host.py", "exec"), env)

    class Stream:
        def __init__(self, pieces):
            self.pieces = iter(pieces)

        def recv(self, size):
            clock.now += 2
            piece = next(self.pieces)
            if piece is None:
                raise socket.timeout()
            return piece

    read = env["_read_exact_idle"]
    assert read(Stream([None]), 3) is None
    assert read(Stream([b"L", None, b"XB"]), 3) == b"LXB"
    # Continuous progress must reset the inactivity deadline.
    assert read(Stream([b"L", None, b"X", None, b"B"]), 3, max_idle=5) == b"LXB"
    try:
        read(Stream([b"L"] + [None] * 16), 3)
    except ConnectionError:
        pass
    else:
        raise AssertionError("A stalled partial frame must disconnect")
    try:
        read(Stream([b"L", b""]), 3)
    except ConnectionError:
        pass
    else:
        raise AssertionError("EOF during a frame must disconnect")

    events = []
    queued = []
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def shutdown():
        started.set()
        assert release.wait(3)
        events.append("closed")

    def ui(fn):
        queued.append(fn)
        finished.set()

    label = SimpleNamespace(configure=lambda **kw: None)
    app = SimpleNamespace(
        _connecting=True, _disconnecting=False, _connect_cancelled=False, _closing=False, _reviving=False,
        client=SimpleNamespace(alive=True, sock=object(), generation=1),
        _connect_abort=threading.Event(),
        _session=False, connected=False, _xiaoai_idle=False,
        headline=label, detail=label, _start_session=lambda: events.append("started"),
        _link_label=lambda: "WiFi", _log=lambda text: None,
        _shutdown_work=shutdown, _ui=ui,
        bridge=SimpleNamespace(connectedChanged=SimpleNamespace(emit=lambda: None)),
    )
    app._cancel_connect = lambda: env["_cancel_connect"](app)
    # Keep the thread controllable so disconnect queues its first cleanup.
    workers = []
    class QueuedThread:
        def __init__(self, target, **kwargs):
            workers.append(target)
        def start(self):
            pass

    app._stop_xiaoai_watch = lambda: None
    app._draw_meter = lambda *args: None
    env["threading"] = SimpleNamespace(Thread=QueuedThread)
    env["disconnect"](app)
    assert app._connect_cancelled and not app._session and not app.connected
    assert len(workers) == 1
    env["threading"] = threading

    env["_connect_done"](app, "speaker", "late completion")
    assert started.wait(3)
    assert app._connecting and not app.connected and not app._session
    assert "started" not in events
    env["connect"](app)  # Must not start a new connection during cleanup.
    assert app._connect_cancelled
    release.set()
    assert finished.wait(3)
    queued.pop()()
    assert not app._connecting and events == ["closed"]
    # The cancellation worker may complete before the original disconnect.
    assert app._disconnecting
    workers.pop()()
    queued.pop()()
    assert not app._disconnecting and events == ["closed", "closed"]

    # A cancelled failure must not display an error or overwrite the UI.
    app._connecting = True
    app._cancel_connect = lambda: events.append("cancelled failure")
    env["_connect_failed"](app, RuntimeError("late failure"))
    assert events[-1] == "cancelled failure"
    app._connect_cancelled = False
    app._closing = True
    env["_connect_done"](app, "speaker", "completion after exit")
    assert not app.connected and "started" not in events

    app._closing = False
    env["_connect_done"](app, "speaker", "normal completion")
    assert app.connected and app._session and events[-1] == "started"

    # An ordinary disconnect must not race a rapid reconnect, even if the
    # first worker has not been scheduled yet or its UI callback is pending.
    env["threading"] = SimpleNamespace(Thread=QueuedThread)
    app._connect_worker = Mock()
    env["disconnect"](app)
    env["disconnect"](app)
    env["connect"](app)
    assert app._disconnecting and not app._connecting and len(workers) == 1
    workers.pop()()
    env["connect"](app)
    assert app._disconnecting and not workers
    queued.pop()()
    env["connect"](app)
    assert not app._disconnecting and app._connecting and workers.pop() is app._connect_worker

    # Simulate TCP disconnect while the optional video/notification channels
    # are opening. Queue disconnect *before* the normal success callback.
    for reviving in (False, True):
        a = Mock()
        a.connected = a._closing = a._disconnecting = a._connect_cancelled = False
        a._connecting = not reviving
        a._session = a._reviving = reviving
        a._begin_revive = lambda: env["_begin_revive"](a)
        a.client.alive = False
        env["_handle_event"](a, "disconnected", "")
        assert not workers
        if reviving:
            env["_on_revived"](a)
        else:
            env["_connect_done"](a, "speaker", "late success")
        assert not a.connected and a._session and a._reviving
        assert len(workers) == 1 and workers.pop() is a._revive_worker
        a._start_session.assert_not_called()
        a._sync_toast_mirror.assert_not_called()

    # Rapid repeated losses must consume the normal retry budget and back off.
    a = Mock()
    a._session = True
    a.transport.get.return_value = "wifi"
    a._wifi_open.return_value = (True, "mock")
    a.client.alive = False
    a._connect_abort.wait.return_value = False
    a.root.after.side_effect = lambda delay, fn: fn()
    env["_revive_worker"](a)
    assert a._wifi_open.call_count == 8
    assert [call.args[0] for call in a._connect_abort.wait.call_args_list] == [
        .45, .9, 1.8, 3.6, 6., 6., 6., 6.]
    a._on_revived.assert_not_called()
    a._revive_gave_up.assert_called_once()

    # Never promote a superseded generation, even when the replacement is live.
    a.client.generation = 7
    a.client.alive = True
    a._open_wifi_lan.return_value = ("", "mock")
    a._ui.side_effect = queued.append
    a.root.after.side_effect = lambda delay, fn: queued.append(fn)
    env["_connect_worker"](a)
    env["_revive_worker"](a)
    a.client.generation += 1
    for callback in queued:
        callback()
    a._connect_done.assert_not_called()
    a._on_revived.assert_not_called()
    print("PASS: partial reads, cleanup ordering, lost handshakes, bounded retries and stale completion")


if __name__ == "__main__":
    main()
