"""Offline touch regression checks. No live display, app, or injected input."""
from dataclasses import replace
import threading
import time
from unittest.mock import Mock, patch

import desktop_touch as dt
from screen_mirror import Monitor
import virtual_display


EXT = Monitor("virtual", 2, 1120, 1080, 800, 480, False)
MAIN = Monitor("physical", 1, 0, 0, 1920, 1080, True)


def wait_for(test):
    deadline = time.perf_counter() + 2.
    while not test():
        if time.perf_counter() > deadline:
            raise AssertionError("timed out waiting for simulated touch")
        time.sleep(.002)


def coordinates():
    pixel = dt._pixel
    assert pixel(EXT, 0, 0) == (1120, 1080)
    assert pixel(EXT, 1, 1) == (1919, 1559)
    assert pixel(EXT, .5, .5) == (1520, 1320)
    assert pixel(MAIN, .1, .2) is None
    for value in (-.001, 1.001, False, "0", None, float("nan"), float("inf")):
        assert pixel(EXT, value, .1) is None and pixel(EXT, .1, value) is None
    wide = replace(EXT, left=-1280, top=-720, width=1280, height=720)
    assert pixel(wide, .5, 14 / 480) is None
    assert pixel(wide, 0, 15 / 480) == (-1280, -720)
    assert pixel(wide, 1, 464 / 480) == (-1, -1)
    assert pixel(wide, .5, 465 / 480) is None
    tall = replace(EXT, left=-600, top=-800, width=600, height=800)
    assert pixel(tall, 219 / 800, .5) is None
    assert pixel(tall, 220 / 800, 0) == (-600, -800)
    assert pixel(tall, 579 / 800, 1) == (-1, -1)
    assert pixel(tall, 580 / 800, .5) is None


def windows_layout():
    # Exercise the ctypes wrapper with a fake native function, including NOT_READY.
    assert dt.c.sizeof(dt._Pointer) == (96 if dt.c.sizeof(dt.c.c_void_p) == 8 else 88)
    assert dt.c.sizeof(dt._Touch) == dt.c.sizeof(dt._Pointer) + 48
    api = object.__new__(dt._Native)
    api.inject = Mock(side_effect=[False, True, False])
    with patch.object(dt.c, "get_last_error", side_effect=[21, 87]):
        api.send(dt._DOWN, (-333, 1120))
        count, ptr = api.inject.call_args.args
        info = dt.c.cast(ptr, dt.c.POINTER(dt._Touch)).contents.pointerInfo
        assert count == 1 and api.inject.call_count == 2
        assert (info.pointerType, info.pointerId, info.pointerFlags) == (2, 0, 0x10006)
        assert (info.ptPixelLocation.x, info.ptPixelLocation.y) == (-333, 1120)
        try:
            api.send(dt._MOVE, (-333, 1120))
        except OSError as exc:
            assert exc.winerror == 87
        else:
            raise AssertionError("injection failure was ignored")


def transactions():
    events, errors = [], []
    verify = Mock(return_value=True)
    touch = dt.DesktopTouch(verify, errors.append)
    with (patch.object(dt, "_Native") as factory,
          patch("screen_mirror.list_monitors", return_value=[MAIN, EXT]) as monitors):
        factory.return_value.send.side_effect = lambda flags, point: events.append((flags, point))
        try:
            assert not touch.feed(MAIN, "down", .5, .5)
            assert not touch.feed(EXT, "move", .5, .5)
            assert not touch.feed(EXT, "up", .5, .5)
            assert not factory.called
            assert touch.feed(EXT, "down", .1, .1)
            assert touch.feed(EXT, "up", .1, .1)
            wait_for(lambda: events and events[-1][0] == dt._UP)
            assert events[0] == (dt._DOWN, (1200, 1128))
            assert events[-2:] == [(dt._MOVE, (1200, 1128)), (dt._UP, (1200, 1128))]
            verify.assert_called_once_with(EXT)
            events.clear()
            assert touch.feed(EXT, "down", .25, .35)
            wait_for(lambda: len(events) >= 2)
            assert events[1] == (dt._MOVE, events[0][1]), "stationary hold needs updates"
            assert touch.feed(EXT, "move", .5, .5)
            wait_for(lambda: (dt._MOVE, (1520, 1320)) in events)
            assert touch.feed(EXT, "up", .6, .5)
            wait_for(lambda: events[-1][0] == dt._UP)
            assert events[-2:] == [(dt._MOVE, (1600, 1320)), (dt._UP, (1600, 1320))]
            assert not errors

            # Stale, overlapping and non-virtual displays never see a down.
            events.clear()
            verify.return_value = False
            assert touch.feed(EXT, "down")
            wait_for(lambda: len(errors) == 1)
            verify.return_value = True
            for index, changed in enumerate(([], [replace(EXT, primary=True)],
                                             [replace(EXT, left=0)], [EXT, replace(MAIN, height=1300)]), 2):
                monitors.return_value = changed
                assert touch.feed(EXT, "down")
                wait_for(lambda: len(errors) == index)
                assert not events

            monitors.return_value = [MAIN, EXT]
            assert touch.feed(EXT, "down")
            wait_for(lambda: events)
            monitors.return_value = [MAIN]
            wait_for(lambda: events[-1][0] == dt._CANCEL and len(errors) == 6)
            assert all(flag != dt._UP for flag, _ in events)
            assert not touch.feed(EXT, "up")

            # Switching pages while a lease check blocks invalidates queued input.
            monitors.return_value = [MAIN, EXT]
            events.clear()
            entered, resume = threading.Event(), threading.Event()
            def slow_check(_):
                entered.set()
                return resume.wait(timeout=1)
            verify.side_effect = slow_check
            assert touch.feed(EXT, "down")
            assert entered.wait(timeout=1)
            touch.cancel()
            resume.set()
            verify.side_effect = None
            with patch.object(dt, "_TIMEOUT", .12):
                assert touch.feed(EXT, "down", .5, .5)
                wait_for(lambda: events and events[-1][0] == dt._CANCEL)
                assert events[0] == (dt._DOWN, (1520, 1320))
                assert sum(flag == dt._DOWN for flag, _ in events) == 1
                assert not touch.feed(EXT, "up")

            factory.return_value.send.side_effect = OSError("simulated input error")
            assert touch.feed(EXT, "down")
            wait_for(lambda: len(errors) == 7)
            assert "simulated input error" in errors[-1]
            factory.return_value.send.side_effect = lambda flags, point: events.append((flags, point))
            events.clear()
            assert touch.feed(EXT, "down")
            wait_for(lambda: events)
        finally:
            touch.close()
        assert events[-1][0] == dt._CANCEL and not touch.feed(EXT, "down")
        assert not touch._thread.is_alive()


if __name__ == "__main__":
    coordinates()
    windows_layout()
    transactions()
    print("PASS: touch coordinates, Win32 packets, drag, hold, expiry, cancellation, target checks")
