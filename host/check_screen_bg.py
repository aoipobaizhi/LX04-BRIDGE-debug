"""Offline HUD background checks. No images, window, user settings or device required."""
import json
from unittest.mock import Mock, patch

import protocol
from pc_host import BridgeClient, HostApp
from qt_ui import HostBridge


def check():
    host = HostApp.__new__(HostApp)
    ui = host.bridge = HostBridge()
    ui.host = host
    host.connected, host._closing = True, False
    host._hud_bg_generation, host._hud_bg_pending, host._hud_bg_note = -1, None, ""
    host._hud_bg = {}
    host._log, host.root = Mock(), Mock()
    client = host.client = BridgeClient(Mock())
    sock = client.sock = Mock()
    client.alive = True
    ui.pick_image = Mock(return_value="sample.jpg")
    ui.pick_bg_slot = Mock(return_value=1)
    jobs = []
    host._run_in_worker = lambda name, work, done: jobs.append((work, done))

    def run():
        work, done = jobs.pop(0)
        done(work())

    def report(slot, version=0, alpha=100, used=(True, True, True)):
        data = dict(sel=slot, used=list(used), alpha=alpha)
        if version is not None:
            data["version"] = version
        host._on_hud_bg_status({"hudBg": data})

    def last_command():
        packet = sock.sendall.call_args.args[0]
        assert protocol.try_decode_header(packet[:protocol.HEADER.size])[0] == protocol.CONTROL
        return json.loads(packet[protocol.HEADER.size:])

    report(2, used=[True])
    assert not ui.hudBackground["ready"]
    ui.uploadHudBg()
    ui.pick_image.assert_not_called()
    report(0, used=[True, False, False])
    ui.selectHudBackground(2)
    ui.setHudOpacity(19)
    ui.setHudOpacity(101)
    assert not jobs
    with patch("pc_host.screen_mirror.encode_still", return_value=b"JPEG") as encode:
        ui.uploadHudBg()
        encode.assert_not_called()
        assert ui.hudBackground["busy"]
        ui.setHudOpacity(76)
        assert len(jobs) == 1
        run()
        ui.pick_bg_slot.assert_not_called()
        packet = sock.sendall.call_args.args[0]
        assert protocol.try_decode_header(packet[:protocol.HEADER.size])[:2] == (protocol.FILE, 1)
        assert packet[protocol.HEADER.size:] == b"JPEG"
        assert ui.hudBackground["busy"]
        report(1, 1)
        assert ui.hudBackground["sel"] == 1 and not ui.hudBackground["busy"]
        ui.uploadHudBg()
        run()
        ui.pick_bg_slot.assert_called_once()
        report(1, 1)
        assert ui.hudBackground["busy"]  # Previous image is still selected.
        report(1, 2)
        assert not ui.hudBackground["busy"]
        assert "已保存" in ui.hudBackground["note"]
        ui.selectHudBackground(-1)
        run()
        assert last_command() == dict(cmd="hud_bg", op="select", slot=-1)
        report(-1, 2)
        assert ui.hudBackground["sel"] == -1 and not ui.hudBackground["busy"]
        ui.setHudOpacity(20)
        work, done = jobs.pop()
        result = work()
        assert last_command() == dict(cmd="hud_opacity", alpha=20)
        report(-1, 2, 20)  # Status can arrive before the worker callback.
        done(result)
        assert ui.hudBackground["alpha"] == 20 and not ui.hudBackground["busy"]
        ui.selectHudBackground(0)
        run()
        host.root.after.call_args.args[1]()
        assert not ui.hudBackground["busy"] and "尚未" in ui.hudBackground["note"]
        report(1, None)
        ui.uploadHudBg()
        run()
        assert "无法确认" in ui.hudBackground["note"]
        sock.sendall.side_effect = OSError()
        ui.uploadHudBg()
        run()
        assert not ui.hudBackground["busy"] and "发送失败" in ui.hudBackground["note"]
        sock.sendall.reset_mock(side_effect=True)
        ui.uploadHudBg()
        client.generation += 1
        run()
        sock.sendall.assert_not_called()
        assert not ui.hudBackground["ready"]
        report(0)
        encode.side_effect = ValueError()
        ui.uploadHudBg()
        run()
        assert not ui.hudBackground["busy"] and "无法读取" in ui.hudBackground["note"]
        assert not client.send_file(b"x", 0, generation=0)
        assert not client.send_file(b"x" * (protocol.MAX_PAYLOAD+1), 0, generation=1)
        assert not client.send_hud_bg("delete", 0, generation=1)
        sock.sendall.assert_not_called()


if __name__ == "__main__":
    check()
    print("PASS: HUD slot, upload, replace, opacity, legacy, errors, timeout and reconnect")
