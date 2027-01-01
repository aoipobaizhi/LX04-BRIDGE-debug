"""Run the Android plug receiver and label layout against a fake clock, without a device."""
from pathlib import Path
import shutil
import subprocess
import tempfile

PACKAGE = "com.lx04.pcbridge"
JAVA = Path(__file__).resolve().parents[1] / "app/src/main/java" / PACKAGE.replace(".", "/")


def method(filename, signature):
    source = (JAVA / filename).read_text(encoding="utf-8")
    start = source.index(signature)
    return source[start:source.index("\n    }", start) + 6]


HARNESS = r"""
package com.lx04.pcbridge;
import android.os.SystemClock;
import org.json.JSONObject;
import java.util.Locale;

class HudStyle {}
class SparkHistory {
    void clear() {}
    void record(BridgeState state) {}
}
class MainActivity { static void refreshHud() {} }

class PlugTest {
    static final BridgeState STATE = new BridgeState();
    static java.util.List<BridgeState.DiskRow> diskRows(Object unused) {
        return java.util.Collections.emptyList();
    }
    // Estimate header layout using 1 em CJK glyphs and 0.6 em Latin glyphs.
    static class Paint {
        float size = 11;
        void setColor(int value) {}
        void setTextSize(float size) { this.size = size; }
        float measureText(String s) {
            float w = 0;
            for (char c : s.toCharArray()) w += c > 255 ? size : size * .6f;
            return w;
        }
    }
    static class Canvas {
        String labels = "";
        float limit;
        Canvas(float limit) { this.limit = limit; }
        void drawText(String label, float x, float y, Paint p) {
            assert x >= 110 && x + p.measureText(label) < limit && y == 27;
            labels += label;
            limit = x;
        }
    }
    int colDim, colText;
    boolean lightTheme;
    Paint text = new Paint(), dim = new Paint();
    float dp(float size) { return size; }

    // Real Android methods inserted here.

    static JSONObject stats() {
        return new JSONObject().put("cpu", 25).put("gpuW", 63).put("plugEnabled", true);
    }

    public static void main(String[] args) {
        Locale.setDefault(Locale.GERMANY);
        SystemClock.now = 60000;
        applyPcStats(stats().put("diskN", "C:").put("diskRead", 120).put("diskWrite", 45)
                .put("ioDisk", "D:").put("ioRead", 0).put("ioWrite", 2048));
        assert STATE.pcDiskRead == 120 && STATE.pcDiskWrite == 45;
        assert STATE.footerDisk.name.equals("D:") && STATE.footerDisk.read == 0
                && STATE.footerDisk.write == 2048;
        applyPcStats(new JSONObject().put("now", 42000));
        assert STATE.footerDisk.name.equals("D:");
        applyPcStats(stats().put("ioDisk", "F:").put("ioWrite", 12));
        assert Float.isNaN(STATE.footerDisk.read) && STATE.footerDisk.write == 12;
        applyPcStats(stats().put("ioDisk", "").put("diskRead", 99));
        assert STATE.footerDisk.name.isEmpty() && Float.isNaN(STATE.footerDisk.read);
        applyPcStats(stats().put("ioDisk", "malformed").put("ioRead", 100));
        assert STATE.footerDisk.name.isEmpty() && Float.isNaN(STATE.footerDisk.read);
        applyPcStats(stats().put("plugW", 0).put("plugToday", 0).put("plugAge", 28.5));
        assert STATE.footerDisk == null;
        assert STATE.plug.wattsAt(61500).equals("0") && STATE.plug.today.equals("今日 0.00 kWh");
        SystemClock.now = 61501;
        applyPcStats(new JSONObject().put("now", 41000));
        assert STATE.hasPcStats() && STATE.plug.wattsAt(SystemClock.now).equals("—");
        assert STATE.pcGpuWatts == 63;
        applyPcStats(stats().put("plugW", 5));
        assert STATE.plug.wattsAt(SystemClock.now).equals("—") && STATE.plug.today.equals("今日 — kWh");
        for (double v : new double[] {-1, 10001, Double.NaN, Double.POSITIVE_INFINITY}) {
            applyPcStats(stats().put("plugW", v).put("plugAge", 0));
            assert STATE.plug.wattsAt(SystemClock.now).equals("—");
        }
        applyPcStats(stats().put("plugW", 204.5).put("plugAge", 0).put("plugToday", 1.21));
        PlugTest p = new PlugTest();
        Canvas full = new Canvas(375);
        assert p.drawPlug(full, STATE.plug, 375) == full.limit;
        assert full.labels.equals("插座 204.5 W今日 1.21 kWh") : full.labels;
        Canvas compact = new Canvas(228);
        p.drawPlug(compact, STATE.plug, 228);
        assert compact.labels.equals("插座 204.5 W");
        applyPcStats(stats().put("plugEnabled", false));
        assert STATE.plug == null;
        applyPcStats(stats());
        applyPcStats(new JSONObject().put("cpu", 50));
        assert STATE.plug == null;
        applyPcStats(stats().put("ioDisk", "E:").put("ioRead", 223));
        STATE.clearPeerData();
        assert STATE.plug == null && STATE.footerDisk == null;
        System.out.println("PASS: plug watts, today, zero, stale, layout, disable, legacy host, disconnect");
    }
}
"""

JSON_STUB = """
package org.json;
public class JSONObject {
    private final java.util.Map<String,Object> data = new java.util.HashMap<>();
    public JSONObject put(String key, Object value) { data.put(key, value); return this; }
    public boolean has(String key) { return data.containsKey(key); }
    public boolean isNull(String key) { return data.get(key) == null; }
    public String optString(String key, String alt) { return (String)data.getOrDefault(key, alt); }
    public Object optJSONArray(String key) { return null; }
    public int optInt(String key, int alt) { return alt; }
    public long optLong(String key, long alt) { return alt; }
    public boolean optBoolean(String key, boolean alt) { return (Boolean)data.getOrDefault(key, alt); }
    public double optDouble(String key, double alt) {
        return ((Number)data.getOrDefault(key, alt)).doubleValue();
    }
}
"""


def main():
    methods = "\n".join((
        method("BridgeService.java", "private static void applyPcStats("),
        method("BridgeService.java", "private static float optNum("),
        method("StatusHudView.java", "private float drawPlug("),
    ))
    with tempfile.TemporaryDirectory(prefix="lx04-plug-") as tmp:
        root = Path(tmp)
        (root / "PlugTest.java").write_text(
            HARNESS.replace("// Real Android methods inserted here.", methods), encoding="utf-8")
        (root / "JSONObject.java").write_text(JSON_STUB, encoding="utf-8")
        (root / "SystemClock.java").write_text(
            "package android.os; public class SystemClock { public static long now; "
            "public static long elapsedRealtime() { return now; } }", encoding="utf-8")
        subprocess.run([shutil.which("javac") or "javac", "--release", "8", "-encoding", "UTF-8",
                        "-d", root, JAVA / "BridgeState.java", *root.glob("*.java")], check=True)
        subprocess.run([shutil.which("java") or "java", "-ea", "-cp", root,
                        PACKAGE + ".PlugTest"], check=True)


if __name__ == "__main__":
    main()

