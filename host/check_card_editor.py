"""Exercise the real editor lifecycle without touching a saved user layout."""
import gc
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from check_screen_tab import (apply_fluent_style, QApplication, QFontDatabase, QTest,
                              QPointF, Qt, fixture, walk, QQmlApplicationEngine,
                              bind_qml_assets, register_hud_types, hud_preview)
from qt_ui import HudEditor


def test():
    apply_fluent_style()
    app = QApplication.instance() or QApplication([])
    for font in ("msyh.ttc", "msyhbd.ttc"):
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + font)
    apply_fluent_style()
    bridge = fixture()
    engine = QQmlApplicationEngine()
    bridge.engine = engine
    errors = []
    engine.warnings.connect(lambda batch: errors.extend(w.toString() for w in batch))
    engine.rootContext().setContextProperty("host", bridge)
    bind_qml_assets(engine)
    register_hud_types()
    revisions = []
    def receive(state, reset=False):
        revisions.append(state["rev"])
    with TemporaryDirectory() as tmp, patch.object(hud_preview, "PREVIEW_FILE", Path(tmp)/"preview.json"):
        bridge.show_hud_window(receive)
        win = bridge._hud_win
        QTest.qWait(180)
        gc.collect()
        assert win.isVisible()
        editor = bridge._hud_editor
        def click(name):
            item = next(obj for obj in walk(win.contentItem()) if obj.isVisible() and obj.objectName()==name)
            pos = item.mapToScene(QPointF(item.width()/2,item.height()/2)).toPoint()
            QTest.mouseClick(win,Qt.LeftButton,Qt.NoModifier,pos)
            QTest.qWait(300)
        click("chooseCard")
        click("pick_cpuT")
        assert editor.session.state["cards"][0]["metric"] == "cpuT"
        click("moveRight")
        assert editor.session.state["cards"][1]["metric"] == "cpuT"
        assert set(x["key"] for x in editor.gallery) == set(hud_preview.METRIC_LABEL)
        for i, entry in enumerate(editor.gallery):
            key = entry["key"]
            idx = i % 4
            editor.replaceCard(idx,key)
            state = editor.session.state
            card = state["cards"][idx]
            assert card["metric"]==key and card["key"] == hud_preview.DEFAULT_SLOTS[idx][0]
            decoded = hud_preview.state_from_payload(hud_preview.control_payload(state),False)
            assert decoded["cards"][idx]["metric"]==key
        editor.setTitle(1, "即时关闭")
        win.close()
        QTest.qWait(120)
        assert len(revisions)>=2 and all(a<b for a,b in zip(revisions,revisions[1:]))
        assert hud_preview.live_state()["cards"][1]["title"] == "即时关闭"
        bridge.show_hud_window(receive)
        QTest.qWait(250)
        assert bridge._hud_win.isVisible() and bridge._hud_editor.session.state["cards"][1]["title"]=="即时关闭"
        bridge._hud_win.close()
        QTest.qWait(150)
        assert not errors,errors
    print("PASS: Qt editor ownership, picker, all metrics, swap, fast close and reopen")


if __name__ == "__main__":
    test()
