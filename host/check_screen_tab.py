"""Exercise the real Screen QML with offscreen Qt input and a simulated host."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QUICK_BACKEND"] = "software"
os.environ["QML_DISABLE_DISK_CACHE"] = "1"

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFontDatabase, QFontMetricsF
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import hud_preview
from qt_ui import HostBridge, Var, apply_fluent_style, bind_qml_assets, qml_dir, register_hud_types
from screen_mirror import QUALITY_KEYS, VIDEO_MODES


def fixture():
    host = SimpleNamespace(
        connected=True, _desktop=object(), _viewing_desktop=True, _desktop_restoring=False,
        desktop_error="", _usb_link=False, _session=True, adb="", video_mode="auto",
        _hud_bg=dict(sel=0, used=[True, True, False], alpha=80),
        _hud_bg_generation=1, _hud_bg_pending=None, _hud_bg_note="",
        client=SimpleNamespace(generation=1, status={"videoCodec": 2, "videoWaitMs": 38},
                               video_sock=object(), toast_sock=object()),
        toast=SimpleNamespace(showing=lambda: False), hw=SimpleNamespace(muted=False),
        loopback=SimpleNamespace(muted=False), transport=Var("wifi"), extra_disks=Var([]),
        pc_stats_enabled=Var(True), disk_multi=Var(True),
        desktop_options=dict(size="1440×900", scale="125%", sizes=["800×480", "1000×600", "1440×900"],
                             scales=["100%", "125%", "150%"], busy=False),
        mirror=SimpleNamespace(running=Mock(return_value=True), video_format=lambda: 2,
                               delivery_stats=lambda: (53, 15, 243), _activity=Mock()),
    )
    for name in ("mic_enabled spk_enabled set_default_spk volume_sync light_theme upside_down "
                 "sys_rotation ui_hidden toast_mirror xiaoai_yield minimize_to_tray device_var "
                 "inject_var spk_dev_var disk_var monitor_var quality_var mic_var gain_label_var "
                 "gain_var wifi_ip wifi_code wifi_token").split():
        setattr(host, name, Var(False))
    for name in ("request_display change_desktop _save_routes _on_quality_change _on_pc_stats_change "
                 "_on_monitor_change _on_disk_change _on_light_theme_change _on_upside_down_change "
                 "_on_ui_hidden_change _open_hud_preview _upload_hud_bg _spawn_stats "
                 "_on_sys_rotation_change _change_hud_bg refresh_screen_sources apply_hud _on_toast_mirror_change").split():
        setattr(host, name, Mock())
    host.set_disk_multi = Mock(side_effect=host.disk_multi.set)
    bridge = HostBridge()
    bridge.refresh_diag = Mock()  # No hardware discovery or COM workers.
    bridge.bind(host)
    for key, labels in (("monitor", ["主屏 · 3840 × 2160", "副屏 · 1920 × 1080"]),
                        ("quality", QUALITY_KEYS), ("disk", ["C:", "D:", "E:", "F:"])):
        getattr(host, key + "_var").set(labels[0])
        bridge.set_labels(key, labels)
    bridge.sync_screen()
    return bridge


def walk(item):
    yield item
    for child in item.childItems():
        yield from walk(child)


def cells(root):
    """Check each visible control once, including delegates owned by a Repeater."""
    for item in root.childItems():
        if not item.isVisible():
            continue
        if (item.inherits("QQuickAbstractButton") or item.inherits("QQuickComboBox")
                or item.inherits("QQuickSlider") or item.inherits("QQuickLabel")
                or item.objectName() == "previewBox"):
            yield item
        else:
            yield from cells(item)


def check_layout(view, case):
    origin = view.property("contentItem")
    seen = []
    for item in cells(origin):
        name = item.objectName() or item.property("text") or item.metaObject().className()
        rect = item.mapRectToItem(origin, QRectF(0, 0, item.width(), item.height()))
        assert (rect.isValid() and rect.left() >= -1 and rect.right() <= view.width() + 1
                and rect.top() >= -1 and rect.bottom() <= view.property("contentHeight") + 1), (
                    case, name, rect, view.width(), view.property("contentHeight"))
        # Allow a pixel of rounding at shared edges. A long monitor name may elide.
        inner = rect.adjusted(.5, .5, -.5, -.5)
        for other, bounds in seen:
            assert not inner.intersects(bounds), (case, "overlap", name, rect, other, bounds)
        seen.append((name, inner))
        if not item.inherits("QQuickComboBox"):
            for text in walk(item):
                if text.isVisible() and text.inherits("QQuickText") and text.property("text"):
                    glyphs = text.mapRectToItem(origin, text.boundingRect())
                    assert rect.adjusted(-1, -1, 1, 1).contains(glyphs), (case, name, rect, glyphs)
                    assert (not text.property("truncated")
                            and text.property("contentWidth") <= text.width() + 1
                            and text.property("contentHeight") <= text.height() + 1), (
                                case, "clipped", name, text.property("text"), text.boundingRect())
    assert len(seen) >= 6, (case, "screen unexpectedly empty", seen)


def exercise(win, bridge):
    host = bridge.host

    def click(item):
        assert item.isVisible() and item.isEnabled(), item.objectName()
        point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
        assert 0 <= point.x() < win.width() and 0 <= point.y() < win.height(), point
        QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, point)
        QTest.qWait(50)

    nav = win.findChild(QQuickItem, "navPane")
    click(next(i for i in walk(nav) if i.property("pageIndex") == 2))
    page = win.findChild(QQuickItem, "screenPage")
    assert page and page.isVisible()
    view = page.property("contentItem")

    def control(name):
        item = next((i for i in walk(page) if i.objectName() == name), None)
        assert item is not None, name
        return item

    def press(name):
        item = control(name)
        y = item.mapToItem(view.property("contentItem"), QPointF(0, item.height() / 2)).y()
        limit = view.property("contentHeight") - view.height()
        view.setProperty("contentY", max(0, min(limit, round(y - view.height() / 2))))
        QTest.qWait(25)
        assert 0 <= item.mapToItem(view, QPointF(0, item.height() / 2)).y() <= view.height(), name
        click(item)
        return item

    def choose(name, index):
        item = press(name)
        assert item.property("down"), (name, "popup did not open")
        QTest.qWait(150)
        popup = next(i for i in walk(win.contentItem()) if i.isVisible() and i.inherits("QQuickPopupItem"))
        row = next(i for i in walk(popup) if i.inherits("QQuickItemDelegate") and i.property("index") == index)
        click(row)
        QTest.qWait(150)
        assert not item.property("down") and item.property("currentIndex") == index, name

    assert control("videoModeBox").isVisible()
    for tab, sample in (("screenHudTab", "diskBox"), ("screenDeviceTab", "uiHiddenSwitch"),
                        ("screenStreamTab", "videoModeBox")):
        press(tab)
        assert control(sample).isVisible(), tab
        for opened in (True, False):
            win.setProperty("navOpen", opened)
            for w, h in ((560, 420), (800, 600), (922, 660), (1200, 800)):
                win.resize(w, h)
                QTest.qWait(55)
                assert page.mapToScene(QPointF(page.width(), page.height())).x() <= w + 1
                assert page.mapToScene(QPointF(page.width(), page.height())).y() <= h + 1
                assert page.property("contentWidth") <= page.property("availableWidth") + 1
                check_layout(view, (tab, opened, w, h))

    win.setProperty("navOpen", True)
    win.resize(560, 420)
    QTest.qWait(70)
    choose("desktopScale", 2)
    host.change_desktop.assert_called_with("scale", "150%")
    choose("desktopSize", 0)
    host.change_desktop.assert_called_with("size", "800×480")
    host.desktop_options = dict(host.desktop_options, busy=True)
    bridge.sync_screen()
    assert not control("desktopSize").isEnabled() and not control("desktopScale").isEnabled()
    host.desktop_options = dict(host.desktop_options, busy=False, scale="100%", scales=["100%"], size="800×480")
    bridge.sync_screen()
    assert not control("desktopScale").isEnabled()
    press("showStats")
    host.request_display.assert_called_with("status")
    assert control("diskBox").isVisible()
    host._viewing_desktop = False
    host.mirror.running.return_value = False
    bridge.sync_screen()
    press("showMirror")
    host.request_display.assert_called_with("mirror")
    assert control("monitorBox").isVisible()
    press("refreshMonitors")
    host.refresh_screen_sources.assert_called_once()
    choose("monitorBox", 1)
    host._on_monitor_change.assert_called_once()
    choose("videoModeBox", 1)
    assert host.video_mode == VIDEO_MODES[1]
    press("quality3")
    assert host.quality_var.get() == QUALITY_KEYS[3]
    host._on_quality_change.assert_called_once()
    host.desktop_error = "扩展屏暂时不可用，请稍后重试。"
    bridge.sync_screen()
    press("viewExtendedDesktop")
    host.request_display.assert_called_with("extended")
    host.desktop_error = ""
    host.connected = False
    bridge.connectedChanged.emit()
    bridge.hudBackgroundChanged.emit()
    bridge.sync_screen()
    assert not control("viewExtendedDesktop").isEnabled() and not control("showMirror").isEnabled()
    press("closeExtendedDesktop")
    host.request_display.assert_called_with("close_extended")
    press("screenHudTab")
    assert not control("uploadHudButton").isEnabled()
    host.connected = True
    bridge.connectedChanged.emit()
    bridge.hudBackgroundChanged.emit()
    bridge.sync_screen()
    choose("diskBox", 1)
    host._on_disk_change.assert_called_once()
    choose("diskSlot0", 3)
    assert host.extra_disks.get() == ["E:", "", ""]
    choose("diskSlot1", 3)
    assert host.extra_disks.get() == ["", "E:", ""]
    choose("diskSlot2", 1)
    assert host.extra_disks.get() == ["", "E:", "-"]
    press("diskMultiSwitch")
    host.set_disk_multi.assert_called_once_with(False)
    assert not host.disk_multi.get()
    press("editHudButton")
    host._open_hud_preview.assert_called_once()
    press("syncHudButton")
    host.apply_hud.assert_called_once()
    host.request_display.assert_called_with("status")
    assert not control("hudBg2").isEnabled()
    press("hudBg1")
    host._change_hud_bg.assert_called_with("select", 1)
    press("hudBgDefault")
    host._change_hud_bg.assert_called_with("select", -1)
    press("hudOpacity")
    op, alpha = host._change_hud_bg.call_args.args
    assert op == "alpha" and 20 <= alpha < 80
    press("uploadHudButton")
    host._upload_hud_bg.assert_called_once()
    host._hud_bg_pending = object()
    bridge.hudBackgroundChanged.emit()
    assert not control("uploadHudButton").isEnabled()
    assert not control("hudOpacity").isEnabled()
    press("screenDeviceTab")
    press("lightThemeSwitch")
    assert host.light_theme.get()
    press("rotation1")
    assert host.sys_rotation.get() == 2
    press("upsideDownSwitch")
    assert host.upside_down.get()
    press("toastMirrorSwitch")
    assert host.toast_mirror.get()
    press("uiHiddenSwitch")
    assert host.ui_hidden.get()


def main():
    apply_fluent_style()
    app = QApplication.instance() or QApplication([])
    # Qt's Windows offscreen plugin can otherwise measure every Chinese glyph at zero.
    for font in ("msyh.ttc", "msyhbd.ttc"):
        QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"]) / "Fonts" / font))
    apply_fluent_style()
    assert QFontMetricsF(app.font()).horizontalAdvance("屏幕") > 0, "Missing Chinese font"
    bridge = fixture()
    engine = QQmlApplicationEngine()
    warnings = []
    engine.warnings.connect(lambda batch: warnings.extend(w.toString() for w in batch))
    engine.rootContext().setContextProperty("host", bridge)
    bind_qml_assets(engine)
    register_hud_types()
    with patch.object(hud_preview, "live_state", hud_preview.default_state):
        engine.load(str(qml_dir() / "Main.qml"))
        win = engine.rootObjects()[0]
        try:
            win.show()
            QTest.qWait(100)
            exercise(win, bridge)
            assert not warnings, warnings
        finally:
            win.hide()
            bridge.host = None
            win.close()
    print("PASS: Screen tab, 24 layouts, pointer input and popup selection")


if __name__ == "__main__":
    main()
