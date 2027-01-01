"""Switch video sources without creating, stealing or dropping a retained display."""
from unittest.mock import Mock, patch
from pc_host import HostApp
from screen_mirror import Monitor


class Sender:
    target = None
    error = ""

    def start(self, key, *, extended):
        self.target = (key, extended)
        return Monitor(key, 2, 0, 1080, 800, 480, not extended)

    def running(self):
        return self.target is not None

    def stop(self):
        self.target = None


def make_host():
    host = HostApp.__new__(HostApp)
    host.client = Mock(generation=1, hello={}, status={})
    host.connected = True
    host._closing = host._mirror_wanted = host._viewing_desktop = False
    host._session = host._reviving = host._disconnecting = False
    host._desktop = None
    host._desktop_saved = ("800×480", "100%")
    host._desktop_restoring = host._desktop_reading = False
    host._desktop_change = host._desktop_poll = host._desktop_retry_at = 0
    host._desktop_peer = None
    host._desktop_close_id = host._desktop_retry_id = host._desktop_attempt = 0
    host._desktop_sync_at = 0.
    host.mirror = Sender()
    host._touch = Mock()
    host.bridge = Mock()
    host.toast = Mock()
    host._draw_meter = Mock()
    host._ui = Mock()
    host._refresh_monitors = Mock()
    host._selected_monitor_key = lambda: "physical"
    host._log = Mock()
    host._spawn_stats = Mock()
    host._save_routes = Mock()
    host.monitor_var = Mock()
    host.pc_stats_enabled = Mock()
    host.pc_stats_enabled.get.return_value = True
    host.desktop_error = ""
    host.desktop_options = {}
    return host


def make_lease():
    lease = Mock(key="virtual", current={"size": "800×480", "scale": "100%"})
    lease.settings.return_value = lease.current
    lease.recover.return_value = lease.open.return_value = lease.key
    return lease


def check_switching():
    host, lease = make_host(), make_lease()
    host._open_desktop = Mock(side_effect=lambda: setattr(host, "_desktop", lease))
    mode = host._apply_mirror_request
    mode(True, True, True)
    assert host._desktop is lease and host._viewing_desktop
    mode(False, False, True)
    host.desktop_options = {"size": "800×480"}
    host._start_mirror()
    assert not host.mirror.running(), "late callback cannot start video in status mode"
    mode(True, True, True)
    assert host.mirror.target == ("virtual", True)
    mode(False, False, True)
    assert not host.mirror.running() and not host._viewing_desktop
    count = host._spawn_stats.call_count
    mode(False, False, True)
    assert host._spawn_stats.call_count == count, "repeated status must not flood stats"
    mode(True, False, True)
    assert host.mirror.target == ("physical", False)
    mode(True, True, True)
    assert host.mirror.target == ("virtual", True)
    host._open_desktop.assert_called_once()
    lease.close.assert_not_called()
    mode(False, False, True)
    mode(False, False, False)
    mode(False, False, False)
    assert host._desktop is lease and not host.mirror.running()
    mode(True, True)
    mode(False, False)
    host._open_desktop.assert_called_once()
    assert host._desktop is lease, "legacy clients cannot implicitly release the display"
    lease.close.assert_not_called()


def check_disconnect():
    host, lease = make_host(), make_lease()
    host._desktop, host.desktop_options = lease, lease.current
    host._apply_mirror_request(True, True, True)
    assert host.mirror.target == ("virtual", True)
    host._handle_event("disconnected", "")
    assert not host.connected and not host.mirror.running()
    assert not host._viewing_desktop and not host._mirror_wanted
    assert host._desktop is lease
    lease.close.assert_not_called()
    host.client.send_control.reset_mock()
    host.request_display("close_extended")
    host.client.send_control.assert_not_called()
    lease.close.assert_called_once()
    assert host._desktop is None and not host.desktop_options


def check_close_nonce():
    host, lease = make_host(), make_lease()
    host._desktop, host.desktop_options = lease, lease.current
    status = dict(screenMirror=False, virtualDesktop=False, desktopActive=False)
    for nonce in (0, -1, True, "18", None):
        host._desktop_status(dict(status, desktopClose=nonce))
    assert host._desktop is lease
    lease.close.assert_not_called()
    close = dict(status, desktopClose=1_800_000_000_123)
    host._desktop_status(close)
    assert host._desktop is None
    lease.close.assert_called_once()
    replacement = make_lease()
    host._desktop, host.desktop_options = replacement, replacement.current
    host._desktop_status(close)
    host._desktop_status(status)
    host._desktop_status(close)
    host._desktop_status(dict(close, desktopClose=1_800_000_000_122))
    replacement.close.assert_not_called()
    assert host._desktop is replacement, "replayed close removed the next display"
    host._desktop_status(dict(close, desktopClose=1_800_000_000_124))
    replacement.close.assert_called_once()


def check_retry():
    host, lease = make_host(), make_lease()
    host._desktop, host.desktop_options = lease, lease.current
    host.mirror.error = "mock capture failed"
    host.mirror.start = Mock(return_value=None)
    host._recover_desktop = Mock()
    with patch("pc_host.time") as timer:
        timer.monotonic.return_value = 100.
        host._apply_mirror_request(True, True, True)
        assert host.desktop_error and host._desktop is lease
        assert host._desktop_retry_at > 100.
        host._poll_desktop()
        host._recover_desktop.assert_not_called()
        timer.monotonic.return_value = host._desktop_retry_at + .1
        host._poll_desktop()
        host._recover_desktop.assert_called_once()
    host._recover_desktop.reset_mock()
    host._apply_mirror_request(False, False, False)
    host._apply_mirror_request(True, True, True)
    host._recover_desktop.assert_called_once()
    host._recover_desktop.reset_mock()
    host.request_display("extended")
    host._recover_desktop.assert_called_once()
    host._recover_desktop.reset_mock()
    retry = dict(screenMirror=True, virtualDesktop=True, desktopActive=True, desktopRetry=100)
    host._desktop_status(retry)
    host._desktop_status(retry)
    host._recover_desktop.assert_called_once()
    host._pause_desktop()
    assert not host._viewing_desktop and not host._desktop_retry_at
    assert host._desktop is lease
    lease.close.assert_not_called()


def queue_recovery(host):
    # Run the worker inline, holding its GUI completion while the session changes.
    callbacks = []
    host._ui = callbacks.append
    with patch("pc_host.threading.Thread") as thread:
        def inline(**kwargs):
            return Mock(start=kwargs["target"])
        thread.side_effect = inline
        host._recover_desktop()
        host._recover_desktop()
    assert len(callbacks) == 1, "a pending recovery may not be launched twice"
    return callbacks[0]


def check_recovery_callbacks():
    host, lease = make_host(), make_lease()
    host._desktop, host.desktop_options = lease, lease.current
    host._mirror_wanted = host._viewing_desktop = True
    lease.recover.side_effect = RuntimeError("driver busy")
    queue_recovery(host)()
    lease.recover.assert_called_once_with(*host._desktop_saved)
    assert host.desktop_error and host._desktop_retry_at and not host._desktop_restoring
    assert host._desktop is lease and not host.mirror.running()
    lease.close.assert_not_called()
    lease.recover.side_effect = None
    finish = queue_recovery(host)
    host._handle_event("disconnected", "")
    host.client.send_control.reset_mock()
    finish()
    assert host._desktop is lease and not host.mirror.running()
    assert not host._desktop_retry_at and not host._desktop_restoring
    host.client.send_control.assert_not_called()
    host.connected = True
    host.client.generation += 1
    host._desktop_status(dict(screenMirror=False, desktopActive=False))
    host.client.send_control.assert_called_with("desktop_state", active=True)
    host._desktop_status(dict(screenMirror=True, virtualDesktop=True, desktopActive=True))
    assert host.mirror.target == ("virtual", True)
    host._desktop_problem("display lost")
    finish = queue_recovery(host)
    replacement = make_lease()
    host._desktop = replacement
    host.desktop_options = {"size": "1000×600"}
    host.client.send_control.reset_mock()
    finish()
    assert host._desktop is replacement and host.desktop_options["size"] == "1000×600"
    assert not host.mirror.running(), "late recovery started the wrong screen"
    host.client.send_control.assert_not_called()
    lease.close.assert_not_called()
    replacement.close.assert_not_called()


def main():
    # No desktop driver, display keeper or real renderer is used by these tests.
    with patch("pc_host.virtual_display.Lease", side_effect=AssertionError("unexpected lease")), \
         patch("pc_host.virtual_display.close_retained"), \
         patch("pc_host.virtual_display.retained", return_value=False):
        check_switching()
        check_disconnect()
        check_close_nonce()
        check_retry()
        check_recovery_callbacks()
    print("PASS: retained display, retries, reconnect, stale callbacks and explicit close")


if __name__ == "__main__":
    main()
