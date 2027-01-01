#!/usr/bin/env python3
"""Fail if Qt's built-in FluentWinUI3 style cannot load the host QML."""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from PySide6.QtCore import QObject, QPointF
from PySide6.QtQuick import QQuickItem
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication

from qt_ui import HostBridge, HudEditor, QtLoop, apply_fluent_style, bind_qml_assets, qml_dir, register_hud_types


def main() -> None:
    pack = (HERE.parent / "build_host_exe.py").read_text(encoding="utf-8")
    assert '"--onedir"' in pack and '"--onefile"' not in pack
    apply_fluent_style()
    app = QApplication.instance() or QApplication([])
    apply_fluent_style()
    assert QQuickStyle.name() == "FluentWinUI3", QQuickStyle.name()
    loop = QtLoop()
    hit: list[int] = []
    threading.Thread(target=lambda: loop.after(0, lambda: hit.append(1)), daemon=True).start()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and not hit:
        app.processEvents()
        time.sleep(0.01)
    assert hit, "QtLoop.after from a worker thread must run on the GUI loop"
    bridge = HostBridge()
    mirror = SimpleNamespace(running=lambda: True, video_format=lambda: 2,
                             delivery_stats=lambda: (46, 23, 128))
    bridge.host = SimpleNamespace(mirror=mirror, video_mode="auto",
                                  client=SimpleNamespace(status={"videoCodec": 2, "videoWaitMs": 27}))
    assert "H.265" in bridge.videoFormat and "解码等待 27 ms" in bridge.videoFormat
    assert "收帧 46 帧/秒" in bridge.videoFormat and "平均 23 ms，最慢 128 ms" in bridge.videoFormat
    live_text = bridge.videoFormat
    bridge.host.client.status.clear()
    assert "正在等待" in bridge.videoFormat
    mirror.video_format = lambda: 0
    mirror.delivery_stats = lambda: None
    assert "JPEG" in bridge.videoFormat and "帧/秒" not in bridge.videoFormat
    bridge.host = SimpleNamespace(connected=True, mirror=SimpleNamespace(running=lambda:False),
                                  _desktop=None, _viewing_desktop=False, desktop_error="",
                                  desktop_options={}, toast=SimpleNamespace(showing=lambda:False),
                                  _usb_link=False, hw=SimpleNamespace(muted=False),
                                  loopback=SimpleNamespace(muted=False),
                                  client=SimpleNamespace(status={}, video_sock=None, toast_sock=None))
    muted = []
    def on_mute():
        muted.append(bridge.micMuted)
    bridge.muteChanged.connect(on_mute)
    for value in (False, True, True, False):
        bridge.host.client.status["micMuted"] = value
        bridge.sync_screen()
    assert muted == [False, True, False], muted
    bridge.muteChanged.disconnect(on_mute)
    bridge.host = None
    assert bridge.deviceModel.rowCount() == 0
    assert bridge.diagUsb == "off" and bridge.diagAdb == "off"
    from pc_host import _log_level
    from qt_ui import Var, _fmt_rate
    assert _log_level("连接失败: boom") == "ERROR"
    assert _log_level("警告：串音") == "WARN"
    assert _log_level("USB 设备: 无") == "INFO"
    assert _fmt_rate(2048).endswith("KB/s")
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("host", bridge)
    bind_qml_assets(engine)
    register_hud_types()
    qml = qml_dir() / "Main.qml"
    engine.load(str(qml))
    roots = engine.rootObjects()
    assert roots, qml
    win = roots[0]
    dummy = SimpleNamespace(connected=True, _session=True, _connecting=False,
                            _viewing_desktop=False, mirror=SimpleNamespace(running=lambda:False),
                            pc_stats_enabled=Var(True),
                            _reviving=False, _disconnecting=False, transport=Var("wifi"),
                            adb="", mic_enabled=Var(False), spk_enabled=Var(False),
                            client=SimpleNamespace(video_sock=object(), toast_sock=object(),
                                                   status={"micMuted": True}),
                            desktop_error="", _usb_link=False, hw=SimpleNamespace(muted=False),
                            loopback=SimpleNamespace(muted=False), wifi_ip=Var("192.0.2.1"),
                            wifi_token=Var(""))
    bridge.host = dummy
    bridge.connectedChanged.emit()
    assert bridge.micMuted and bridge.diagUsb == "ok" and bridge.diagAdb == "off"
    assert not bridge.diagHint
    dummy.transport.set("wifiadb")
    assert bridge.diagUsb == "ok" and bridge.diagAdb == "error"
    dummy.transport.set("usb")
    assert bridge.diagUsb == "error"
    dummy.transport.set("wifi")
    win.setProperty("uptimeSec", 123)
    bridge.set_headline("音箱扬声器已静音")
    assert win.property("uptimeSec") == 123, "mute should not reset connection uptime"
    dummy.connected = False
    bridge.connectedChanged.emit()
    assert win.property("uptimeSec") == 0 and bridge.waitingToReconnect
    assert win.findChild(QObject, "connectButton").property("text") == "立即重试"
    assert win.findChild(QObject, "disconnectButton").property("text") == "停止重连"
    dummy._disconnecting = True
    bridge.connectedChanged.emit()
    assert not bridge.waitingToReconnect and bridge.disconnecting
    bridge.host = None
    bridge.connectedChanged.emit()
    icon_font = win.findChild(QObject, "lucideFont")
    assert icon_font is not None and icon_font.property("name")
    from PySide6.QtGui import QFont, QRawFont
    raw_font = QRawFont.fromFont(QFont(icon_font.property("name")))
    for code in (0xE0F5, 0xE122, 0xE11D, 0xE154, 0xE0CC, 0xE0F9,
                 0xE06C, 0xE193, 0xE1B2, 0xE076, 0xE115, 0xE226):
        assert raw_font.supportsCharacter(code), hex(code)
    font = win.property("font")
    assert font is not None and ("YaHei" in font.family() or "雅黑" in font.family()), font.family() if font else None
    assert bool(win.property("navOpen")) is True
    win.setProperty("navOpen", False)
    app.processEvents()
    assert bool(win.property("navOpen")) is False
    assert win.findChild(QObject, "navToggle") is not None
    assert win.findChild(QObject, "aboutPage") is not None
    assert win.findChild(QObject, "aboutLicense") is not None
    assert win.findChild(QObject, "installPanel") is not None
    assert win.findChild(QObject, "installVbStatus") is not None
    assert win.findChild(QObject, "installHifiStatus") is not None
    assert win.findChild(QObject, "installAfterStatus") is not None
    assert win.findChild(QObject, "diagBox") is not None
    assert win.findChild(QObject, "previewBox") is not None
    preview = win.findChild(QObject, "previewBox")
    screen_scroll = win.findChild(QQuickItem, "screenPage")
    pages = screen_scroll.parent()
    pages.setProperty("currentIndex", 2)
    requests = []
    dummy._desktop, dummy._viewing_desktop, dummy._desktop_restoring = object(), True, False
    dummy.desktop_options = {"size": "800×480", "sizes": ["800×480"], "scales": ["100%"]}
    dummy.request_display = requests.append
    dummy.pc_stats_enabled = Var(False)
    dummy.mirror, dummy.toast = SimpleNamespace(running=lambda: False), SimpleNamespace(showing=lambda: False)
    dummy._disconnecting = False
    bridge.host = dummy
    bridge.connectedChanged.emit()
    bridge.sync_screen()
    app.processEvents()
    close_button = win.findChild(QQuickItem, "closeExtendedDesktop")
    view_button = win.findChild(QQuickItem, "viewExtendedDesktop")
    hint = win.findChild(QQuickItem, "desktopStatusHint")
    from PySide6.QtCore import QMetaObject, Qt
    assert close_button.isVisible() and close_button.isEnabled()
    assert not view_button.isEnabled() and not bridge.viewingDesktop
    assert "已保留" in bridge.screenMode and "已保留" in hint.property("text")
    assert not win.findChild(QQuickItem, "desktopPanel").isEnabled()
    QMetaObject.invokeMethod(close_button, "clicked", Qt.ConnectionType.DirectConnection)
    assert requests == ["close_extended"] and not dummy.pc_stats_enabled.get()
    dummy._desktop, dummy._desktop_restoring = None, True
    bridge.sync_screen()
    assert close_button.isVisible() and close_button.isEnabled()
    assert "恢复" in bridge.screenMode and "恢复" in hint.property("text")
    dummy._desktop, dummy._desktop_restoring = object(), False
    dummy.desktop_error = "模拟错误"
    bridge.sync_screen()
    assert not view_button.isEnabled() and "重试" in view_button.property("text")
    dummy.connected = True
    bridge.connectedChanged.emit()
    bridge.sync_screen()
    assert view_button.isEnabled() and "模拟错误" in hint.property("text")
    QMetaObject.invokeMethod(view_button, "clicked", Qt.ConnectionType.DirectConnection)
    assert requests == ["close_extended", "extended"]
    dummy.desktop_error = ""
    dummy.mirror = mirror
    bridge.sync_screen()
    assert "使用中" in bridge.screenMode and "使用中" in hint.property("text")
    dummy._viewing_desktop = False
    bridge.sync_screen()
    assert "已保留" in hint.property("text")
    bridge.host = None
    bridge.connectedChanged.emit()
    bridge.screenChanged.emit()
    delivery = win.findChild(QQuickItem, "videoDelivery")
    assert delivery is not None
    delivery.setProperty("text", live_text)
    bridge.set_labels("quality", ["流畅", "清晰", "高清", "最高"])
    for nav_open in (True, False):
        win.setProperty("navOpen", nav_open)
        for width in (560, 800, 922, 1200):
            win.setWidth(width)
            pages.setProperty("currentIndex", 2)
            app.processEvents()
            available = screen_scroll.property("availableWidth")
            assert screen_scroll.property("width") <= pages.property("width") + 1
            assert screen_scroll.property("contentWidth") <= available + 1
            assert preview.property("width") <= available + 1
            right = delivery.mapToScene(QPointF(delivery.width(), 0)).x()
            assert right <= width - 12, (width, right)
            assert not delivery.property("truncated")
    win.setWidth(800)
    pages.setProperty("currentIndex", 0)
    app.processEvents()
    assert win.findChild(QObject, "logFilter") is not None
    area = win.findChild(QObject, "logArea")
    assert area is not None
    bridge.logLine.emit("12:00:00  INFO  hello-log")
    app.processEvents()
    assert "hello-log" in str(area.property("text") or "")
    assert win.findChild(QObject, "micMeter") is not None
    assert win.findChild(QObject, "xiaoaiYieldSwitch") is not None
    assert win.findChild(QObject, "sysRotationRow") is not None
    assert win.findChild(QObject, "uiHiddenSwitch") is not None
    assert bridge.xiaoaiYield is False
    assert bridge.diagUsb == "off"
    assert bridge.diagVb == "off"
    assert bridge.diagHifi == "off"
    assert bridge.diagAfter == "off"
    assert bridge.installOkCount == 0
    assert win.findChild(QObject, "installVbStatus").property("text") == "未检测"
    bridge.refresh_diag()
    deadline = time.monotonic() + 5
    while not bridge._diag_scanned and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    assert bridge.diagVb in ("ok", "warn")
    assert bridge.diagHifi in ("ok", "warn")
    assert bridge.diagAfter in ("ok", "warn")
    assert 0 <= bridge.installOkCount <= 3
    note = "已安装" if bridge.diagVb == "ok" else "未安装"
    assert win.findChild(QObject, "installVbStatus").property("text") == note
    assert bridge.statCpu == ""
    assert win.findChild(QObject, "usbBox") is not None
    assert win.property("scrollTick") == 0
    QMetaObject.invokeMethod(win, "noteScroll", Qt.ConnectionType.DirectConnection)
    app.processEvents()
    assert int(win.property("scrollTick") or 0) >= 1
    box = win.findChild(QObject, "usbBox")
    assert box is not None
    app.processEvents()
    assert int(box.property("count") or 0) == 0
    bridge.set_labels("device", ["SERIAL-1", "SERIAL-2"])
    app.processEvents()
    assert list(bridge.deviceModel.stringList()) == ["SERIAL-1", "SERIAL-2"]
    assert int(box.property("count") or 0) == 2, box.property("count")
    win.close()
    register_hud_types()
    editor = HudEditor()
    engine.rootContext().setContextProperty("hud", editor)
    from PySide6.QtQml import QQmlComponent
    from PySide6.QtCore import QUrl
    hud_qml = qml_dir() / "HudPreview.qml"
    comp = QQmlComponent(engine, QUrl.fromLocalFile(str(hud_qml)))
    assert comp.status() == QQmlComponent.Status.Ready, comp.errorString()
    hudwin = comp.create(engine.rootContext())
    assert hudwin is not None, comp.errorString()
    hudwin.setWidth(1100)
    hudwin.setHeight(720)
    app.processEvents()
    view = hudwin.findChild(QObject, "hudView")
    assert view is not None
    assert view.property("editor") is not None
    assert float(view.property("height") or 0) >= 160
    hudwin.close()
    editor.closePreview()
    print("ok", QQuickStyle.name(), qml)


if __name__ == "__main__":
    main()
