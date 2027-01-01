"""Offline tests. All display operations are simulated, IPC uses a separate test namespace."""
import subprocess
from pathlib import Path
import sys
import threading
import time
import uuid
from unittest.mock import Mock, patch

import display_keeper as keeper
import virtual_display as vdd


def wait_until(predicate):
    end = time.monotonic() + 4
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError("timed out waiting for simulated holder")


def check_session():
    calls = []
    helpers = []

    def start_native(owner, stopped):
        assert not stopped()
        owner._device_id = "owned-monitor"
        calls.append("open")

    def launch():
        worker = threading.Thread(target=keeper.main, daemon=True)
        helpers.append(worker)
        worker.start()
        return Mock(poll=lambda: None if worker.is_alive() else 1)

    with patch.object(vdd.Lease, "_open_native", start_native), \
         patch.object(vdd.Lease, "_stop_native", lambda owner: calls.append("close")), \
         patch.object(vdd, "_matching", return_value={"DISPLAY2"}), \
         patch.object(keeper, "_launch", launch):
        assert not keeper.retained() and not keeper.close()
        cancelled = threading.Event()
        try:
            token, identity, fresh = keeper.acquire(cancelled, lambda: None)
            assert fresh and identity == "owned-monitor"
            assert keeper.retained() and keeper.main() == 0
            assert keeper.acquire(cancelled, lambda: None) == (token, identity, False)
            assert len(helpers) == 1 and calls == ["open"]
            assert not keeper.close("unrelated") and keeper.retained()
            # A different process in this login can discover the existing helper.
            probe = ("import display_keeper as d,sys; d._PREFIX=sys.argv[1]; "
                     "assert d.retained() and d.snapshot()[0]==sys.argv[2]")
            subprocess.run([sys.executable, "-B", "-c", probe, keeper._PREFIX, token],
                           cwd=Path(__file__).parent, check=True, timeout=8,
                           creationflags=subprocess.CREATE_NO_WINDOW)
            assert keeper.close(token)
            wait_until(lambda: not helpers[-1].is_alive())
            assert calls == ["open", "close"] and keeper.snapshot() is None
            second, _, fresh = keeper.acquire(cancelled, lambda: None)
            assert fresh and second != token
            assert not keeper.close(token) and keeper.retained()
            assert keeper.close()
            wait_until(lambda: not helpers[-1].is_alive())
            assert calls == ["open", "close"] * 2
            cancelled.set()
            assert not keeper.acquire(cancelled, lambda: None) and len(helpers) == 2
            cancelled.clear()

            def close_during_launch(owner, stopped):
                cancelled.set()
                assert stopped(2000), "cancelled launch left an unowned helper"

            with patch.object(vdd.Lease, "_open_native", close_during_launch):
                assert keeper.acquire(cancelled, lambda: None) is None
                wait_until(lambda: not helpers[-1].is_alive())
                assert not keeper.retained()
        finally:
            keeper.close()
            for thread in helpers:
                thread.join(timeout=2)


def check_driver_loss():
    # Simulate the old display persisting for two scans after the driver failed.
    events = []
    visibility = iter([True, True, False, False])

    def present(device):
        still_there = next(visibility)
        events.append("present" if still_there else "gone")
        return still_there

    def start(owner, stopped):
        events.append("open")
        owner._device_id = "owned-monitor"
        if events.count("open") == 1:
            owner._error = "driver reset"

    with patch.object(keeper, "_k") as kernel, patch.object(keeper, "_publish"), \
         patch.object(vdd, "_matching", side_effect=present), \
         patch.object(vdd.screen_mirror, "list_monitors", return_value=[object()]), \
         patch.object(vdd.Lease, "_open_native", start), \
         patch.object(vdd.Lease, "_stop_native", lambda owner: events.append("stop")):
        kernel.WaitForSingleObject.side_effect = lambda event, ms: (
            0 if events.count("open") == 2 else 0x102)
        assert keeper._serve(None, None, "mock") == 0
        assert events == ["open", "stop", "present", "present", "gone", "open", "stop"]


def check_launch():
    with patch.object(sys, "frozen", True, create=True), \
         patch.object(subprocess, "Popen", side_effect=[PermissionError(), Mock()]) as spawn:
        keeper._launch()
        assert spawn.call_count == 2
        first, fallback = spawn.call_args_list
        assert first.args[0] == [sys.executable, "--display-keeper"]
        assert first.kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
        assert first.kwargs["creationflags"] & subprocess.CREATE_BREAKAWAY_FROM_JOB
        assert not fallback.kwargs["creationflags"] & subprocess.CREATE_BREAKAWAY_FROM_JOB
        assert fallback.kwargs["creationflags"] & subprocess.CREATE_NO_WINDOW


def main():
    with patch.object(keeper, "_PREFIX", "Local\\LX04-Display-Test-" + uuid.uuid4().hex + "."):
        check_session()
        check_driver_loss()
        check_launch()
        with patch.object(keeper, "snapshot", side_effect=OSError("not accessible")):
            assert not keeper.retained() and not keeper.close()
    print("PASS: single keeper, process discovery, rebind, close, launch cancellation and driver recovery")


if __name__ == "__main__":
    main()
