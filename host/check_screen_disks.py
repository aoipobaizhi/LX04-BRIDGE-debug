"""Offline multi-drive style, picker, transport and preview checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication

import hud_preview as hud
import pc_host
from qt_ui import HostBridge, Var


def fixture():
    host = pc_host.HostApp.__new__(pc_host.HostApp)
    host.bridge = bridge = HostBridge()
    bridge.host = host
    host.disk_multi, host._disk_card_available = Var(False), True
    host.extra_disks, host.light_theme = Var([]), Var(False)
    host.disk_var = Var("C:  System", lambda: bridge._sync_combo("disk"))
    host.connected, host._closing = True, False
    host._stats_busy, host._stats_revision = False, 0
    host._routes_ready, host._hud_from_apk = True, False
    host.pc_stats_enabled = Var(True)
    host.client, host.root = Mock(), Mock()
    host._save_routes, host._spawn_stats = Mock(), Mock()
    host._after_paint = lambda fn: fn()
    return host, bridge


def check_style():
    host, bridge = fixture()
    changed = Mock()
    bridge.diskMultiChanged.connect(changed)
    state = hud.default_state()
    state["cards"][0].update(title="自定义", value_size=40)
    state["cards"][3].update(metric="diskIo", title="硬盘", chart=False)
    hud.replace_state(state)
    bridge.setDiskMulti(True)
    assert bridge.diskMulti and bridge.diskCardAvailable
    sent = host.client.send_control.call_args
    assert sent.args == ("hud_style",) and sent.kwargs["rev"] > 0
    assert sent.kwargs["cards"][3]["metric"] == "disks"
    assert "single_disk_metric" not in sent.kwargs["cards"][3]
    assert sent.kwargs["cards"][0]["title"] == "自定义"
    host._spawn_stats.assert_called_once_with(force=True)
    active = hud.live_state()
    assert active["cards"][3]["single_disk_metric"] == "diskIo"
    sent.kwargs["rev"] += 1
    host._apply_hud_from_apk({"hudStyle": sent.kwargs})
    bridge.setDiskMulti(False)
    result = hud.live_state()
    assert result["cards"] == state["cards"]
    assert result["rev"] > active["rev"] and not bridge.diskMulti
    session = hud.open_session(on_change=host._on_hud_style_change)
    try:
        session.set_metric_label(3, hud.metric_label("cpuT"))
        assert not bridge.diskCardAvailable and not bridge.diskMulti
        before = host.client.send_control.call_count
        bridge.setDiskMulti(True)
        assert before == host.client.send_control.call_count
        assert hud.live_state()["cards"][3]["metric"] == "cpuT"
        session.set_metric_label(1, hud.metric_label("diskGB"))
        bridge.setDiskMulti(True)
        assert bridge.diskCardAvailable and bridge.diskMulti
        assert session.state["cards"][1]["metric"] == "disks"
        host._apply_hud_from_apk({"hudStyle": {"reset": True, "rev": result["rev"]+20}})
        assert not bridge.diskMulti and bridge.diskCardAvailable
        assert changed.call_count >= 5
    finally:
        hud.close_session()


def check_slots():
    host, bridge = fixture()
    host._disk_letters = ["C:", "D:", "E:", "F:"]
    host.extra_disks.set(["E:  Old label", "", "-"])
    bridge.set_labels("disk", ["C:  System", "D:", "E:  Renamed", "F:"])
    assert bridge.diskSlotModel.stringList() == ["自动", "不使用", "D:", "E:", "F:"]
    assert bridge.diskSlotIndexes == [3, 0, 1]
    assert host._disk_slots("C:") == ["C:", "E:", "D:"]
    bridge.setDiskSlotIndex(1, 3)
    assert bridge.diskSlotIndexes == [0, 3, 1]
    assert host._disk_slots("C:") == ["C:", "D:", "E:"]
    bridge.setDiskIndex(2)
    assert bridge.diskSlotModel.stringList() == ["自动", "不使用", "C:", "D:", "F:"]
    assert bridge.diskSlotIndexes == [0, 2, 1]
    assert host._disk_slots("E:") == ["E:", "D:", "C:"]
    bridge.setDiskSlotIndex(0, 1)
    bridge.setDiskSlotIndex(1, 1)
    assert host._disk_slots("E:") == ["E:"]
    host._stats_busy = True
    host._spawn_stats.reset_mock()
    bridge.setDiskSlotIndex(0, 2)
    bridge.setDiskSlotIndex(1, 3)
    host._stats_busy = False
    for callback in host.root.after.call_args_list:
        callback.args[1]()
    host._spawn_stats.assert_called_once_with(force=True)
    assert host._disk_slots("E:") == ["E:", "C:", "D:"]


def check_preview():
    host, bridge = fixture()
    bridge.set_stats({"disks": [["C:", 0, 47], ["D:", 45.7, 18], ["E:", -1, -1]], "diskIo": 0})
    hud.set_live_samples(bridge.hudSamples)
    assert hud.metric_sample("diskIo") == "0%"
    card = dict(hud.default_state()["cards"][3], metric="disks")
    canvas = Mock()
    hud._draw_card(canvas, 0, 0, 180, 300, card, hud.palette(False))
    text = [item.kwargs["text"] for item in canvas.create_text.call_args_list]
    assert text == ["磁盘", "I/O", "C:", "0%", "D:", "46%", "E:", "—"], text
    bridge.set_stats({})
    hud.set_live_samples(bridge.hudSamples)
    canvas.reset_mock()
    hud._draw_card(canvas, 0, 0, 180, 300, card, hud.palette(True))
    assert canvas.create_text.call_args.kwargs["text"] == "等待磁盘数据"


def check_delivery():
    host, bridge = fixture()
    host._stats_logged = True
    host.mirror = Mock()
    host._ui = Mock()
    host._disk_letters = ["C:", "D:", "E:"]
    host.client.generation = 9
    bridge.set_labels("disk", ["C:  System", "D:  Backup", "E:"])
    counters = {"C:": 10, "D:": 42, "E:": 68}

    def snapshot(letter, *, volumes):
        volumes.update({k: dict(diskIo=v, diskRead=v*1024, diskWrite=v*2048)
                        for k, v in counters.items()})
        a = counters[letter]
        return dict(cpu=8, diskN=letter, disk=a, diskRead=a*1024, diskWrite=a*1024*2)

    def send():
        host.client.send_control.reset_mock()
        host._push_pc_stats(force=True, disk=host._selected_disk(), generation=9, revision=host._stats_revision)
        assert host.client.send_control.call_args.args == ("pc_stats",)
        return host.client.send_control.call_args.kwargs

    hud.replace_state(hud.default_state())
    with patch.object(pc_host.pc_stats, "snapshot", side_effect=snapshot), \
         patch.object(pc_host.pc_stats, "apply_argus", return_value={}), \
         patch.object(pc_host.pc_stats, "_disk_usage", return_value=(58, 58, 100)), \
         patch.object(pc_host.pc_stats, "drive_io", return_value=counters):
        first = send()
        assert first["diskN"] == "C:" and first["diskRead"] == 10240 and "disks" not in first
        assert (first["ioDisk"], first["ioRead"], first["ioWrite"]) == ("C:", 10*1024, 10*2048)
        assert "volumes" not in first
        bridge.setDiskIndex(1)
        main = send()
        assert main["diskN"] == "D:" and main["diskIo"] == 42 and main["diskWrite"] == 86016
        assert main["diskRead"] == 43008 and "disks" not in main
        assert main["ioDisk"] == "D:" and main["ioRead"] == main["diskRead"]
        bridge.setDiskMulti(True)
        bridge.setDiskSlotIndex(0, 3)  # E: before C:
        multi = send()
        assert multi["disks"] == [["D:", 42, 42], ["E:", 68, 58], ["C:", 10, 58]]
        assert (multi["ioDisk"], multi["ioRead"], multi["ioWrite"]) == ("E:", 68*1024, 68*2048)
        counters["C:"] = 84
        assert send()["ioDisk"] == "C:" and send()["diskN"] == "D:"
        counters["C:"] = 10
        bridge.setDiskIndex(0)
        bridge.setDiskSlotIndex(1, 1)
        bridge.setDiskSlotIndex(2, 1)
        assert send()["disks"] == [["C:", 10, 10], ["E:", 68, 58]]
        counters["D:"] = 99
        assert send()["ioDisk"] == "E:"  # D: hidden
        bridge.setDiskSlotIndex(0, 1)
        only_c = send()
        assert only_c["ioDisk"] == "C:" and len(only_c["disks"]) == 1
        bridge.setDiskSlotIndex(0, 3)
        bridge.setDiskMulti(False)
        assert "disks" not in send() and send()["ioDisk"] == "C:"
        state = hud.default_state()
        hud.store_sub_metrics(state["cards"][2], ["disks"])
        host._sync_disk_card(state)
        assert not bridge.diskMulti and send()["disks"] == [["C:", 10, 10], ["E:", 68, 58]]


def check_footer():
    rates = pc_host.pc_stats.footer_rates
    v = {"C:": dict(diskIo=1, diskRead=20000, diskWrite=0),
         "D:": dict(diskIo=85, diskRead=1000, diskWrite=512),
         "E:": dict(diskIo=85, diskRead=300, diskWrite=200),
         "_Total": dict(diskIo=100, diskRead=50000)}
    assert rates(v, "E:", "C:") == {"ioDisk":"D:", "ioRead":1000, "ioWrite":512}
    v["E:"]["diskIo"] = 90
    assert rates(v, "D:", "C:") == {"ioDisk":"E:", "ioRead":300, "ioWrite":200}
    v["E:"]["diskWrite"] = float("nan")
    assert rates(v, "D:", "C:") == {"ioDisk":"E:", "ioRead":300}
    idle = {k:dict(diskIo=0, diskRead=0, diskWrite=0) for k in ("D:", "C:")}
    assert rates(idle, "D:", "C:") == {"ioDisk":"D:", "ioRead":0, "ioWrite":0}
    assert rates(idle, "F:", "C:")["ioDisk"] == "C:"
    assert rates({}, "D:", "C:") == {"ioDisk":""}
    assert rates({"D:":dict(diskIo=-1, diskRead=-1)}, "", "D:") == {"ioDisk":"D:"}
    assert rates({"E:":dict(diskWrite=99), "D:":dict(diskRead=9)}, "", "D:") == {
        "ioDisk":"E:", "ioWrite":99}


def check_metrics():
    host, bridge = fixture()
    sample = dict(cpu=8, cpuT=45, gpu=17, gpuT=44, gpuW=21, gpuFan=0, vram=25,
                  vramU=2048, vramT=8192, ram=40, ramU=4, ramT=10, disk=42, diskU=42,
                  diskT=100, diskIo=23, diskN="D:", disks=[["D:", 23, 42]], netD=1024,
                  netU=800, cores=8, gpuN="GPU", cpuN="CPU", diskRead=0, diskWrite=2097152,
                  ioDisk="E:", ioRead=1024, ioWrite=0,
                  plugEnabled=True, plugW=0, plugToday=0, plugAge=1, up=3600, source="Argus")
    with patch("qt_ui.socket.gethostname", return_value="PC"):
        bridge.set_stats(dict(sample, now=1))
        bridge.set_stats(dict(sample, now=2))
        bridge.set_stats(dict(sample, now=2))
        hud.set_live_samples(bridge.hudSamples)
        assert len(hud.METRICS) == 27 and len(hud.CHART_METRICS) == 19
        assert len(bridge.hudSamples["history"]["cpu"]) == 2
        assert hud.metric_sample("plugW") == "0 W" and hud.metric_sample("plugToday") == "0.00 kWh"
        assert hud.metric_sample("disks") == "D:42%"
        assert hud.metric_sample("name") == "PC" and hud.metric_sample("up") == "1小时0分"
        assert hud.metric_sample("vramGB") == "2.00 / 8.00 GB"
        assert hud.metric_sample("diskRead") == "0 B/s" and hud.metric_sample("diskWrite") == "2.00 MB/s"
        for index, key in enumerate(hud.METRIC_LABEL):
            assert hud.metric_sample(key) != "—", key
            state = hud.default_state()
            card = state["cards"][index % 4]
            card["metric"] = key
            hud.store_sub_metrics(card, [key])
            got = hud.state_from_payload(hud.control_payload(state), False)["cards"][index % 4]
            assert got["metric"] == key and hud.display_sub_metrics(got) == [key]
            canvas = Mock()
            hud._draw_card(canvas, 0, 0, 180, 366, card, hud.palette(False))
            assert canvas.create_text.call_count > 0
        canvas = Mock()
        hud._draw_hud_body(canvas, hud.palette(False), hud.default_state()["cards"], 800, 480)
        labels = [item.kwargs["text"] for item in canvas.create_text.call_args_list]
        assert "E: 读取  1.0 KB/s" in labels and "E: 写入  0 B/s" in labels
        assert "插座 0 W" in labels and "今日 0.00 kWh" in labels
        assert not set(labels).intersection({"USB ADB", "麦克风", "扬声器"})
        bridge.set_stats(dict(sample, now=3, diskN="C:", plugAge=32))
        assert len(bridge.hudSamples["history"]["diskWrite"]) == 1 and not bridge.hudSamples["plugW"]


if __name__ == "__main__":
    app = QApplication.instance() or QApplication([])
    with TemporaryDirectory() as folder, patch.object(hud, "PREVIEW_FILE", Path(folder)/"preview.json"):
        check_style()
        check_slots()
        check_preview()
        check_delivery()
        check_footer()
        check_metrics()
    print("PASS: disk style round trip, remote edits, auto/unused slots, preview, refresh")
