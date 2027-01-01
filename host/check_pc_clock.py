"""Fail if the host stops sending PC wall-clock fields to the speaker HUD."""
from __future__ import annotations

import time
from pathlib import Path
import sys
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pc_stats


def check_delivery() -> None:
    from pc_host import HostApp

    host = HostApp.__new__(HostApp)
    host.connected, host._closing = True, False
    host.client = Mock(generation=7)
    host._stats_revision, host._stats_logged = 4, True
    host._last_stats = {"cpu": 91, "source": "Argus"}
    host.pc_stats_enabled, host.disk_multi, host.extra_disks = Mock(), Mock(), Mock()
    host.pc_stats_enabled.get.return_value = True
    host.mirror, host.bridge, host.pc_line = Mock(), Mock(), Mock()
    host.mirror.running.return_value = False
    host._ui = Mock()
    send = host.client.send_control
    clock = {"now": 123456, "tz": 480}
    with patch.object(pc_stats, "clock_fields", side_effect=clock.copy):
        host._send_stats_keepalive()
        send.assert_called_once_with("pc_stats", **clock)
        send.reset_mock()
        host.pc_stats_enabled.get.return_value = False
        host._spawn_stats()
        send.assert_called_once_with("pc_stats", enabled=False, **clock)
        send.reset_mock()
        host.pc_stats_enabled.get.return_value = host._stats_busy = True
        host._spawn_stats()
        send.assert_called_once_with("pc_stats", **clock)
        send.reset_mock()

        host.disk_multi.get.return_value = True
        host.extra_disks.get.return_value = ["C:"]
        args = dict(force=False, disk="D:", generation=7, revision=4)
        snap = {"cpu": 17, "diskN": "D:", "now": 1}
        with patch.object(pc_stats, "snapshot", side_effect=lambda _, *, volumes: snap.copy()) as sample, \
             patch.object(pc_stats, "apply_argus", return_value={"D:": 0}) as argus, \
             patch.object(pc_stats, "drive_rows", return_value=[["D:", 75, 43], ["C:", 98, 55]]) as rows:
            host._push_pc_stats(**args)
            sample.assert_called_once_with("D:", volumes={})
            assert rows.call_args.args[0] == ["D:", "C:"]
            send.assert_called_once_with("pc_stats", cpu=17, diskN="D:", diskIo=0, ioDisk="C:",
                                         disks=[["D:", 0, 43], ["C:", 98, 55]], **clock)
            assert not host._stats_busy
            host._stats_revision += 1
            host._ui.call_args.args[0]()
            host.bridge.set_stats.assert_not_called()
            send.reset_mock()
            host._push_pc_stats(**args)
            sample.assert_called_once()
            host._stats_revision = 4
            argus.side_effect = lambda _, *, volumes: setattr(host.client, "generation", 8) or {}
            host._push_pc_stats(**args)
            send.assert_not_called()
            assert not host._stats_busy
            host.client.generation = 7
            argus.side_effect = None
            argus.return_value = {}
            rows.return_value = [["D:", -1, 43]]
            with patch("pc_host.time") as timer:
                timer.monotonic.side_effect = [10., 22.]
                host._push_pc_stats(**args)
            send.assert_not_called()
            host._push_pc_stats(**args)
            assert "diskIo" not in send.call_args.kwargs
            host._ui.call_args.args[0]()
            host.bridge.set_stats.assert_called_once_with(send.call_args.kwargs)
            for case in ("timeout", "disconnect", "new peer"):
                host.connected = True
                host.client.generation = 7
                host._ui.call_args.args[0]()
                assert host._last_stats["cpu"] == 17
                host.bridge.set_stats.reset_mock()
                host._expire_stats()
                host.bridge.set_stats.assert_not_called()
                if case == "disconnect":
                    host.connected = False
                elif case == "new peer":
                    host.client.generation += 1
                else:
                    host._last_stats_at -= 12
                host._expire_stats()
                host._expire_stats()
                host.bridge.set_stats.assert_called_once_with({})
                assert not host._last_stats


def main() -> None:
    fields = pc_stats.clock_fields()
    assert isinstance(fields["now"], int)
    assert isinstance(fields["tz"], int)
    assert abs(fields["now"] - int(time.time() * 1000)) < 2000
    with patch.object(pc_stats, "_sampler") as sampler:
        sampler.sample.return_value = {"cpu": 10}
        snap = pc_stats.snapshot()
    assert snap.get("now")
    assert "tz" in snap
    import inspect
    import pc_host
    spawn = inspect.getsource(pc_host.HostApp._spawn_stats)
    assert "_send_stats_keepalive" in spawn
    java = (HERE.parent / "app/src/main/java/com/lx04/pcbridge/BridgeState.java").read_text(encoding="utf-8")
    assert "12_000" in java
    assert "clientConnected && pcStatsAt" not in java
    check_delivery()
    print("ok")


if __name__ == "__main__":
    main()
