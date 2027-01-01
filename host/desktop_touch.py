"""Single-contact Windows touch for the active LX04 virtual display only."""
from __future__ import annotations

from collections import deque
import ctypes as c
from ctypes import wintypes as w
from dataclasses import replace
import threading
import time


# winuser.h. A contact ends at its last update, including when cancelled.
_CONTACT = 0x0002 | 0x0004  # INRANGE | INCONTACT
_DOWN = 0x10000 | _CONTACT
_MOVE = 0x20000 | _CONTACT
_UP = 0x40000
_CANCEL = 0x8000 | _UP
_REFRESH = .03
_TIMEOUT = 1.2


class _Pointer(c.Structure):
    _fields_ = [("pointerType", w.UINT), ("pointerId", w.UINT), ("frameId", w.UINT),
                ("pointerFlags", w.DWORD), ("sourceDevice", w.HANDLE), ("hwndTarget", w.HWND),
                ("ptPixelLocation", w.POINT), ("ptHimetricLocation", w.POINT),
                ("ptPixelLocationRaw", w.POINT), ("ptHimetricLocationRaw", w.POINT),
                ("dwTime", w.DWORD), ("historyCount", w.UINT), ("InputData", w.INT),
                ("dwKeyStates", w.DWORD), ("PerformanceCount", c.c_uint64),
                ("ButtonChangeType", w.UINT)]


class _Touch(c.Structure):
    _fields_ = [("pointerInfo", _Pointer), ("touchFlags", w.DWORD), ("touchMask", w.DWORD),
                ("rcContact", w.RECT), ("rcContactRaw", w.RECT),
                ("orientation", w.UINT), ("pressure", w.UINT)]


class _Native:
    """Only created on the input thread after the first verified down."""
    def __init__(self):
        user = c.WinDLL("user32", use_last_error=True)
        init = user.InitializeTouchInjection
        init.argtypes = [w.UINT, w.DWORD]
        init.restype = w.BOOL
        self.inject = user.InjectTouchInput
        self.inject.argtypes = [w.UINT, c.POINTER(_Touch)]
        self.inject.restype = w.BOOL
        if not init(1, 1):  # TOUCH_FEEDBACK_DEFAULT
            raise c.WinError(c.get_last_error())

    def send(self, flags, point):
        touch = _Touch()
        info = touch.pointerInfo
        info.pointerType = 2  # PT_TOUCH
        info.pointerId = 0  # The single slot registered by InitializeTouchInjection(1) is zero-based.
        info.pointerFlags = flags
        info.ptPixelLocation = w.POINT(*point)
        # Let Windows timestamp the frames. Calls < 0.1 ms apart may need retry.
        for attempt in range(4):
            if self.inject(1, c.byref(touch)):
                return
            error = c.get_last_error()
            if error != 21 or attempt == 3:  # ERROR_NOT_READY
                raise c.WinError(error)
            time.sleep(.001)


def _pixel(monitor, x, y):
    """Reverse the capture letterbox, rejecting black bars and invalid input."""
    from screen_mirror import Monitor, TARGET_W, TARGET_H, letterbox
    if (not isinstance(monitor, Monitor) or monitor.primary or not monitor.key or
            monitor.width <= 0 or monitor.height <= 0 or
            not all(type(v) in (int, float) and 0 <= v <= 1 for v in (x, y))):
        return None
    left, top, width, height = letterbox(monitor.width, monitor.height)
    px = min(TARGET_W - 1, int(x * TARGET_W + 1e-5)) - left
    py = min(TARGET_H - 1, int(y * TARGET_H + 1e-5)) - top
    if not (0 <= px < width and 0 <= py < height):
        return None
    return (monitor.left + round(px * (monitor.width - 1) / max(1, width - 1)),
            monitor.top + round(py * (monitor.height - 1) / max(1, height - 1)))


def _retained(monitor):
    import display_keeper
    import virtual_display
    state = display_keeper.snapshot()
    return bool(state and state[1] == "ready" and monitor.key in virtual_display._matching(state[2]))


def _current(monitor):
    import screen_mirror
    import virtual_display
    # list_monitors uses physical coordinates on this worker, never on the UI thread.
    return virtual_display._independent(screen_mirror.list_monitors(), {monitor.key}) == monitor


class DesktopTouch:
    """Queue normalized, full-video coordinates from an authenticated stream.

    verify(monitor) must check the host's current desktop lease on each down.
    All native calls, including cancellation and press-and-hold updates, run
    on one worker. The receiver can invalidate pending work without blocking.
    """
    def __init__(self, verify=None, on_error=None):
        self._verify = verify or _retained
        self._on_error = on_error
        self._cv = threading.Condition()
        self._queue = deque()
        self._thread = self._native = None
        self._epoch = 0
        self._closed = False
        self._expected = None
        self._monitor = self._point = None
        self._received = 0.

    def feed(self, monitor, action, x=0., y=0.):
        """True means accepted for delivery. A cancelled drag never becomes a tap."""
        if action == "cancel":
            self.cancel()
            return True
        point = _pixel(monitor, x, y)
        with self._cv:
            if self._closed:
                return False
            if (point is None or action not in ("down", "move", "up") or
                    (action != "down" and monitor != self._expected) or len(self._queue) >= 32):
                self.cancel()
                return False
            if action == "down":
                if self._expected is not None:
                    self.cancel()
                self._expected = replace(monitor)
                if self._thread is None:
                    self._thread = threading.Thread(target=self._run, name="LX04-touch", daemon=True)
                    self._thread.start()
            elif action == "move" and self._queue and self._queue[-1][0] == "move":
                self._queue.pop()  # newest move wins when the transport delivers a burst
            self._queue.append((action, self._expected, point, time.perf_counter()))
            if action == "up":
                self._expected = None
            self._cv.notify()
            return True

    def cancel(self):
        with self._cv:
            self._epoch += 1
            self._expected = None
            self._queue.clear()
            if self._thread and not self._closed:
                self._queue.append(("cancel", None, None, 0.))
                self._cv.notify()

    def close(self):
        with self._cv:
            self._closed = True
            self.cancel()
            self._cv.notify()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.5)

    def _release(self):
        point, self._point = self._point, None
        self._monitor = None
        if point is not None:
            try:
                self._native.send(_CANCEL, point)
            except OSError:
                # Windows itself cancels all contacts on a display change.
                pass

    def _deliver(self, epoch, action, monitor, point, received):
        if action == "cancel":
            self._release()
            return
        if action == "down":
            self._release()
            if not self._verify(monitor):
                raise RuntimeError("请等待扩展屏连接后再触控")
        elif monitor != self._monitor:
            return
        if not _current(monitor):
            raise RuntimeError("扩展屏位置或分辨率已变更，请等待画面更新")
        if self._native is None:
            self._native = _Native()
        with self._cv:
            if epoch != self._epoch:
                return
            if time.perf_counter() - received >= _TIMEOUT:
                self._release()
                self.cancel()
                return
            self._native.send(_DOWN if action == "down" else _MOVE, point)
            self._monitor, self._point, self._received = monitor, point, received
            if action == "up":
                # Windows requires UP at exactly the most recent UPDATE coordinate.
                self._native.send(_UP, point)
                self._monitor = self._point = None

    def _run(self):
        try:
            while True:
                with self._cv:
                    if not self._closed and not self._queue:
                        self._cv.wait(_REFRESH if self._point else None)
                    if self._closed:
                        return
                    if self._queue:
                        event = self._queue.popleft()
                    elif self._point is not None:
                        # Native refreshes must not extend the sender's timeout.
                        event = ("move", self._monitor, self._point, self._received)
                    else:
                        continue
                    epoch = self._epoch
                try:
                    self._deliver(epoch, *event)
                except Exception as exc:
                    self._release()
                    with self._cv:
                        if epoch != self._epoch:
                            continue
                        self.cancel()
                    if self._on_error:
                        try:
                            self._on_error("扩展屏触控失败：" + str(exc))
                        except Exception:
                            pass
        finally:
            self._release()
