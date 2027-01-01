"""Fail if idle-yield debounce or host wiring regresses."""
from __future__ import annotations

import inspect
import sys
from pathlib import Path
from unittest.mock import Mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pc_host
import win_endpoint
from qt_ui import HostBridge


def check_audio_controls() -> None:
    host = pc_host.HostApp
    app = Mock()
    app._push_audio_controls = host._push_audio_controls.__get__(app)
    app._audio_controls_rev = 0
    app.sink.gain = 1.
    app.transport.get.return_value = "wifi"
    app.volume_sync.get.return_value = False
    app.connected = False
    send = app.client.send_control
    host._mic_route_job(app)
    host._spk_route_job(app)
    send.assert_not_called()
    app.connected = app._session = app.client.alive = True
    previous = -1
    for mask, job in ((0, host._start_session), (1, host._mic_route_job),
                      (3, host._spk_route_job), (2, host._mic_route_job),
                      (0, host._spk_route_job), (2, host._on_revived)):
        app.mic_enabled.get.return_value = bool(mask & 1)
        app.spk_enabled.get.return_value = bool(mask & 2)
        send.reset_mock()
        job(app)
        first = send.call_args_list[0]
        assert first.args == ("audio_controls",)
        assert first.kwargs["mask"] == mask and first.kwargs["rev"] > previous
        previous = first.kwargs["rev"]
        if job in (host._mic_route_job, host._spk_route_job):
            assert send.call_count == 1, "switch sync must only signal visibility"


def check_wifi_mic() -> None:
    host = pc_host.HostApp
    app = Mock()
    app.connected = app._apk_mic = True
    app._xiaoai_idle = app.hw.running.return_value = False
    app.mic_enabled.get.return_value = app.spk_enabled.get.return_value = False
    app.transport.get.return_value = "wifi"
    app._hw_stop_args.return_value = ()
    app.sink.gain = 1.
    app.sink.callback_error = app.loopback.error = ""
    app._link_label = host._link_label.__get__(app)
    app._apply_mute_headline = host._apply_mute_headline.__get__(app)
    host._apply_mic_route(app, on=False)
    app.client.send_control.assert_called_once_with("stop_mic")
    assert not app._apk_mic

    def status(recording=True, muted=False):
        host._handle_event(app, "status", dict(usbConnected=False, recording=recording,
                                                micMuted=muted, level=.4))
        return (app.headline.configure.call_args.kwargs["text"],
                app.detail.configure.call_args.kwargs["text"])

    title, detail = status(muted=True)
    assert title == "WiFi 直连" and "麦克风传输已关闭" in detail and app.sink.peak == 0
    assert not any(s in detail for s in ("USB", "硬件麦", "拾音中"))
    app._apk_mic = app.mic_enabled.get.return_value = True
    assert "未开始采集" in status(recording=False)[1]
    title, detail = status()
    assert "音箱应用麦克风" in detail and "拾音中" in detail and app.sink.peak == .4
    title, detail = status(muted=True)
    assert "已静音" in title and "麦静音" in detail and "拾音中" not in detail
    app._xiaoai_idle = True
    title, detail = status(muted=True)
    assert "可呼出小爱" in title and "已交还小爱" in detail and app.sink.peak == 0


def main() -> None:
    check_audio_controls()
    check_wifi_mic()
    g = win_endpoint.CaptureYield(idle_needed=3)
    assert g.held
    assert g.on_busy(True) is None
    assert g.on_busy(False) is None
    assert g.on_busy(False) is None
    assert g.on_busy(False) == "yield"
    assert not g.held
    assert g.on_busy(False) is None
    assert g.on_busy(True) == "grab"
    assert g.held
    assert g.on_busy(True) is None
    g.reset(False)
    assert not g.held
    assert g.on_busy(True) == "grab"
    g.reset(True)
    assert g.on_busy(False) is None
    assert g.on_busy(True) is None
    apply = inspect.getsource(pc_host.HostApp._apply_mic_route)
    assert "_yield_xiaoai_mic" in apply
    assert "_grab_xiaoai_mic" in apply
    assert "xiaoai_yield" in apply
    assert "out_rate != 48000" in apply
    connect = inspect.getsource(pc_host.HostApp.connect)
    assert "take_speaker_mic" not in connect
    revive = inspect.getsource(pc_host.HostApp._revive_worker)
    assert "_xiaoai_held" in revive
    revived = inspect.getsource(pc_host.HostApp._on_revived)
    assert "start_mic" not in revived
    assert "_apply_mic_route" in revived
    hello = inspect.getsource(pc_host.HostApp._handle_event)
    assert "_apk_mic" in hello
    assert "音箱采样率变为" in hello
    grab = inspect.getsource(pc_host.HostApp._grab_xiaoai_mic)
    assert "_apk_mic" in grab
    import adb_usb
    take = inspect.getsource(adb_usb.take_speaker_mic)
    assert 'last == "stopped"' in take
    assert '{"stopped", "stopping"}' not in take
    save = inspect.getsource(pc_host.HostApp._save_routes)
    assert "xiaoai_yield" in save
    qml = (HERE / "qml" / "Main.qml").read_text(encoding="utf-8")
    assert "空闲时交还小爱麦" in qml
    assert "xiaoaiYieldSwitch" in qml
    bridge = HostBridge()
    assert bridge.xiaoaiYield is False
    assert bridge.xiaoaiIdle is False
    print("ok")


if __name__ == "__main__":
    main()
