"""Bind a single contact to one live, negotiated extended-screen stream."""
import secrets
import threading

from desktop_touch import DesktopTouch


class TouchRoute:
    def __init__(self, host):
        self.host = host
        self._lock = threading.RLock()
        self._sink = DesktopTouch(verify=self._verify, on_error=self._failure)
        self._binding = None
        self._session = self._last = self._contact = 0

    def _stream(self):
        h = self.host
        c, m, lease = h.client, h.mirror, h._desktop
        s = c.status
        if (not h.connected or h._closing or not c.alive or c.video_sock is None or
                not h._viewing_desktop or not h._mirror_wanted or not lease or h.desktop_error or
                h._desktop_restoring or h.desktop_options.get("busy") or not m.running() or
                not m.tag_source or m._paused or not m.frames or not m._target or m._target.primary or
                not lease.key or m.monitor_key != lease.key or m._target.key != lease.key or
                c.hello.get("desktopTouch") is not True or c.hello.get("videoSource") is not True or
                s.get("screenMirror") is not True or s.get("virtualDesktop") is not True or
                s.get("desktopActive") is not True or s.get("desktopTouch") is not True or
                s.get("toastOverlay") or s.get("uiHidden") or type(s.get("touchView")) is not int or
                s["touchView"] <= 0):
            return None
        return (c.generation, s["touchView"], lease, m._target)

    def _verify(self, monitor):
        binding = self._binding
        return bool(binding and binding == self._stream() and monitor == binding[3]
                    and binding[2]._target(monitor.key) == monitor)

    def _failure(self, message):
        binding = self._binding
        def report():
            with self._lock:
                if not binding or binding != self._binding:
                    return
                self._session = 0  # Leave regular navigation enabled until the next stream.
                self._sink.cancel()
                self.host._log(message)
                self.host.client.send_control("touch_session", view=binding[1], session=0, failed=True)
        self.host._ui(report)

    def reset(self):
        with self._lock:
            if self._binding is not None:
                self._sink.cancel()
            self._binding = None
            self._session = self._last = self._contact = 0

    def close(self):
        self.reset()
        self._sink.close()

    def sync(self):
        # The UI thread processes status after the receiver. Never grant access from an
        # old status packet that was queued before a switch, reconnect or resize.
        with self._lock:
            binding = self._stream()
            if binding == self._binding:
                return
            self.reset()
            if binding:
                self._binding = binding
                self._session = secrets.randbits(52) + 1
                self.host.client.send_control("touch_session", view=binding[1], session=self._session)

    def receive(self, generation, event):
        # Called only by the paired main connection. No UI or driver calls on this thread.
        with self._lock:
            if (not self._session or type(event.get("session")) is not int or
                    event["session"] != self._session or generation != self._binding[0]):
                return
            if self._binding != self._stream():
                self.reset()
                return
            ident, act = event.get("id"), event.get("act")
            if type(ident) is not int or ident <= 0:
                return
            if act == "down":
                if ident <= self._last:
                    return
                self._contact = self._last = ident
            elif ident != self._contact or act not in ("move", "up", "cancel"):
                return
            accepted = self._sink.feed(self._binding[3], act, event.get("x"), event.get("y"))
            if not accepted or act in ("up", "cancel"):
                self._contact = 0
            if accepted:
                self.host.mirror.note_input()
