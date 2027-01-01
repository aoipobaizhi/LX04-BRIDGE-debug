"""Prove that only the active virtual video stream can produce native input."""
from dataclasses import replace
import json
from unittest.mock import Mock

import protocol
from check_desktop_session import make_host, make_lease
from pc_host import BridgeClient
from screen_mirror import Monitor
from touch_route import TouchRoute


def check():
    h = make_host()
    h.client = c = BridgeClient(h._on_bridge_event)
    c.send_control = Mock()
    c.alive, c.video_sock, c.generation = True, object(), 5
    c.hello = dict(desktopTouch=True, videoSource=True)
    c.status = dict(screenMirror=True, virtualDesktop=True, desktopActive=True, desktopTouch=True, touchView=3)
    h._viewing_desktop = h._mirror_wanted = True
    h._desktop = make_lease()
    m = h.mirror
    mon = Monitor("virtual", 2, 100, 1080, 800, 480, False)
    h._desktop._target.return_value = mon
    m.target = ("virtual", True)
    m.tag_source, m._paused, m.frames = True, False, 1
    m._target, m.monitor_key, m.note_input = mon, mon.key, Mock()
    h._touch = r = TouchRoute(h)
    r._sink = sink = Mock()
    sink.feed.return_value = True
    r.sync()
    start = r._session
    c.send_control.assert_called_once_with("touch_session", view=3, session=start)
    assert start and r._verify(mon)

    def push(act, ident=1, generation=5, session=start):
        payload = dict(cmd="desktop_touch", session=session, id=ident, act=act, x=.5, y=.1)
        c._handle(protocol.Frame(protocol.EVENT, 0, 42, 0, json.dumps(payload).encode()), generation)
        h._on_bridge_event("event", payload)  # Toast port must ignore this command.

    push("down", generation=4)
    push("down", session=0)
    push("move")
    push("up")
    sink.feed.assert_not_called()
    push("down")
    push("move")
    push("up", 2)
    push("up")
    push("down")  # Do not replay contacts.
    assert [call.args[1] for call in sink.feed.call_args_list] == ["down", "move", "up"]
    assert m.note_input.call_count == 3
    push("down", 2)
    m._paused = True
    push("move", 2)
    sink.cancel.assert_called_once()
    assert r._session == 0
    m._paused = False
    r.sync()
    assert r._session and r._session != start
    push("down", 3)
    assert sink.feed.call_count == 4
    for key in ("desktopTouch", "screenMirror", "virtualDesktop", "desktopActive"):
        c.status[key] = False
        r.sync()
        assert not r._session
        c.status[key] = True
        r.sync()
        assert r._session
    for key in ("toastOverlay", "uiHidden"):
        c.status[key] = True
        r.sync()
        assert not r._session
        c.status[key] = False
        r.sync()
        assert r._session
    for target in (replace(mon, primary=True), replace(mon, key="other"), None):
        m._target = target
        r.sync()
        assert not r._session
    m._target = mon
    r.sync()
    h._desktop._target.return_value = replace(mon, left=2)
    assert not r._verify(mon)
    h._pause_desktop()
    assert not r._session
    r.close()
    print("PASS: source, connection, session, contact order, switch, overlay, main-screen exclusion")


if __name__ == "__main__":
    check()
