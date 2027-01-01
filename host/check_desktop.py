"""Exercise display selection, loss, and cancellation without changing the desktop."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import screen_mirror as mirror
import virtual_display as vdd


def check_binding(main, virtual):
    adapter = SimpleNamespace(name="virtual", flags=1, description="Parsec")
    other = SimpleNamespace(name="foreign", flags=1, description="Parsec VDA")
    foreign = replace(virtual, key=other.name, top=1200)
    displays = [main, virtual, foreign]
    state = ("holder1", "ready", "owned", "")

    def devices(key=None):
        if key is None:
            return [adapter, other]
        return [SimpleNamespace(id="owned" if key == adapter.name else "other")]

    with patch.object(vdd, "_devices", devices), patch.object(mirror, "_thread_dpi"), \
         patch.object(mirror, "list_monitors", return_value=displays), \
         patch.object(vdd, "_modes", return_value={"1280×800": None}), \
         patch.object(vdd.display_scale, "options", return_value=((100,), 100)), \
         patch.object(vdd.display_keeper, "snapshot", return_value=state) as read, \
         patch.object(vdd.display_keeper, "acquire", return_value=("holder1", "owned", False)), \
         patch.object(vdd.display_keeper, "close") as close, patch.object(vdd, "_switch") as resize:
        view = vdd.Lease()
        assert view.open("800×480", "100%") == virtual.key
        assert view.current["size"] == "1280×800", "rebinding must preserve the current mode"
        adapter.name = "renumbered"
        displays[1] = replace(virtual, key=adapter.name)
        assert view.recover() == adapter.name and view.key == adapter.name
        # A foreign monitor now has the old source name. It must never become our target.
        other.name = virtual.key
        displays[2] = replace(foreign, key=other.name)
        assert view.recover() == adapter.name
        read.return_value = ("holder2", "ready", "owned", "")
        try:
            view.configure("800×480")
            raise AssertionError("settings accepted a replaced helper")
        except RuntimeError:
            pass
        close.assert_not_called()
        resize.assert_not_called()
        close.return_value = False  # the old helper exited before the close arrived
        assert view.close() is True
        close.assert_called_once_with("holder1")
        assert view.recover() == ""
        assert vdd.Lease().close() is False
        close.assert_called_once_with("holder1")


def main():
    main = mirror.Monitor("main", 1, 0, 0, 1920, 1080, True)
    virtual = mirror.Monitor("virtual", 2, 1920, 0, 1280, 800, False)
    targets = [main, virtual]
    keys = {virtual.key}
    assert vdd._independent(targets, keys) is virtual
    assert vdd._independent([main, replace(virtual, left=0)], keys) is None
    assert vdd._independent(targets, {"main"}) is None
    assert mirror._capture_target(targets, virtual.key, True) is virtual
    assert mirror._capture_target(targets, main.key, True) is None
    assert mirror._capture_target([main], virtual.key, True) is None
    assert mirror._capture_target([main], virtual.key, False) is main
    check_binding(main, virtual)
    with patch.object(mirror, "list_monitors", return_value=[main]):
        sender = mirror.ScreenSender(lambda jpeg: None)
        assert sender.start(virtual.key, extended=True) is None and not sender.running()
    lease = vdd.Lease()
    with patch.object(vdd, "_handle", return_value=42), patch.object(vdd, "_k") as kernel:
        calls = []
        def command(handle, code, index=0):
            calls.append((handle, code, index))
            if code == 0x22a00c:
                lease.close()
            return 3
        with patch.object(vdd, "_command", side_effect=command):
            lease._maintain()
        assert calls == [(42, 0x22e004, 0), (42, 0x22a00c, 0),
                         (42, 0x22a008, 3), (42, 0x22a00c, 0)]
        kernel.CloseHandle.assert_called_once_with(42)
    # A lost driver handle must not remove an index that might have been reassigned.
    lease = vdd.Lease()
    with patch.object(vdd, "_handle", return_value=42), patch.object(vdd, "_k") as kernel, \
         patch.object(vdd, "_command", side_effect=[4, OSError("device removed")]) as io:
        lease._maintain()
        assert io.call_count == 2 and lease._lost
        kernel.CloseHandle.assert_called_once_with(42)
    print("Desktop selection, rebind, cancellation, and cleanup passed")


if __name__ == "__main__":
    main()
