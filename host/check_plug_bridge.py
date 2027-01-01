"""Windows plug helper bridge tests. Never launch a process or read the user's meter."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import Mock, patch

from pc_host import HostApp, _plug_fields, _read_plug
from qt_ui import HostBridge


def check_snapshot(root):
    path = root / "LX04-Bridge" / "plug" / "reading.json"
    path.parent.mkdir(parents=True)
    now = time.time()
    base = dict(enabled=True, sampled=now - 3.5, today_date=time.strftime("%Y-%m-%d"),
                today=0, watts=0, status="正常", ignored="local")
    with patch.dict(os.environ, LOCALAPPDATA=str(root)), patch("pc_host.time.time", return_value=now):
        assert not _read_plug()
        for data in (b"[", b"null", b"[]", b"\xff", b'{"enabled":1}',
                     b'{"enabled":false}', b'{"enabled":true}' + b" " * 8192):
            path.write_bytes(data)
            assert not _read_plug()
        path.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        assert _plug_fields(_read_plug()) == dict(plugEnabled=True, plugAge=3, plugW=0, plugToday=0)
        for invalid in (-1, True, None, "3", [], 10001, float("inf"), float("nan")):
            result = _plug_fields(dict(base, watts=invalid, today=invalid))
            assert result == {"plugEnabled": True}
        for stamp in (0, True, None, now + 10, float("nan"), float("inf")):
            assert _plug_fields(dict(base, sampled=stamp)) == {"plugEnabled": True}
        assert _plug_fields(dict(base, sampled=now - 30)) == {"plugEnabled": True, "plugToday": 0}
        assert "plugToday" not in _plug_fields(dict(base, today_date="1970-01-01"))
        host = HostApp.__new__(HostApp)
        host._closing, host.root, host.bridge = False, Mock(), HostBridge()
        host._poll_plug()
        host.root.after.assert_called_once_with(1000, host._poll_plug)
        state = host.bridge.plugState
        assert state["enabled"] and "0 W" in state["detail"] and "0.00 kWh" in state["detail"]
        path.unlink()
        host._poll_plug()
        assert not host.bridge.plugState["enabled"] and not host._plug


def check_delivery():
    host = HostApp.__new__(HostApp)
    host.connected, host._closing, host._stats_logged = True, False, True
    host._stats_revision = 2
    host.client, host.mirror, host.pc_stats_enabled = Mock(generation=1), Mock(), Mock()
    host.disk_multi, host._ui = Mock(), Mock()
    host.disk_multi.get.return_value = False
    host._disk_card_in_style = lambda: False
    host.mirror.running.return_value = False
    host._plug = dict(enabled=True, sampled=time.time(), watts=425, today=2.1,
                      today_date=time.strftime("%Y-%m-%d"), status="local")
    with patch("pc_host.pc_stats.snapshot", return_value={"cpu": 24, "gpuW": 29}), \
            patch("pc_host.pc_stats.drive_rows", return_value=[]), \
            patch("pc_host.pc_stats.apply_argus", return_value={}):
        host._push_pc_stats(force=False, disk="C:", generation=1, revision=2)
        sent = host.client.send_control.call_args.kwargs
        assert sent["gpuW"] == 29 and sent["plugW"] == 425 and sent["plugToday"] == 2.1
        assert "status" not in sent and "sampled" not in sent and sent["plugEnabled"] is True
        host._send_stats_keepalive()
        assert not any(k.startswith("plug") for k in host.client.send_control.call_args.kwargs)


def check_launch(root):
    host = HostApp.__new__(HostApp)
    host._log, host.bridge = Mock(), HostBridge()
    host.bridge.host = host
    with patch("pc_host.HOST_DIR", root), patch("pc_host.subprocess.Popen") as spawn:
        for built in (False, True):
            target = root / ("LX04-Plug/LX04-Plug.exe" if built else "plug/plug_main.py")
            target.parent.mkdir()
            target.touch()
            with patch.object(sys, "frozen", built, create=True):
                host._launch_plug(False)
                prefix = [str(target)] if built else [sys.executable, str(target)]
                assert spawn.call_args.args[0] == prefix + ["--background", "--parent", str(os.getpid())]
                assert not spawn.call_args.kwargs.get("shell")
                host.bridge.setupPlug()
                assert spawn.call_args.args[0] == prefix + ["--setup", "--parent", str(os.getpid())]
                target.unlink()
                spawn.reset_mock()
                host._launch_plug(False)
                spawn.assert_not_called()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check_snapshot(Path(tmp))
        check_launch(Path(tmp))
    check_delivery()
    print("PASS: read-only meter snapshot, stale data, daily rollover, PC packet, helper lifecycle")
