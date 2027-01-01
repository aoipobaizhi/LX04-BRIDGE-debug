"""Offline card catalogue, units, history, and JSON round-trip checks. Requires JDK 17."""
from pathlib import Path
import subprocess
import tempfile

from check_plug_hud import JAVA, PACKAGE, method


JSON = """
package org.json;
public class JSONObject extends java.util.HashMap<String,Object> {
    public boolean has(String k) {return containsKey(k);}
    public JSONArray optJSONArray(String k) {return (JSONArray)get(k);}
    public String optString(String k, String d) {return (String)getOrDefault(k,d);}
    public int optInt(String k, int d) {return (Integer)getOrDefault(k,d);}
    public long optLong(String k, long d) {return (Long)getOrDefault(k,d);}
    public boolean optBoolean(String k, boolean d) {return (Boolean)getOrDefault(k,d);}
}
"""
ARRAY = """
package org.json;
public class JSONArray extends java.util.ArrayList<Object> {
    public void put(Object v) {add(v);}
    public int length() {return size();}
    public String optString(int i, String d) {return (String)get(i);}
    public JSONObject optJSONObject(int i) {return (JSONObject)get(i);}
}
"""
TEST = """
package com.lx04.pcbridge;
import android.os.SystemClock;
class MetricTest {
    // Real formatting methods inserted here.

    public static void main(String[] args) {
        java.util.Locale.setDefault(java.util.Locale.US);
        assert HudStyle.PICK_METRICS.length == 27;
        assert HudStyle.CHART_METRICS.length == 19;
        BridgeState s = new BridgeState();
        HudStyle h = s.hudStyle;
        for (int slot = 0; slot < 4; ++slot) {
            for (String k : HudStyle.PICK_METRICS) {
                assert HudStyle.isPickable(k);
                assert !HudStyle.metricLabel(k).equals(k);
                h.setMetric(slot, k);
                h.setSubMetric(slot, k);
                h.setChartMetric(slot, k);
                HudStyle restored = new HudStyle();
                restored.applyJson(h.toStoreJson());
                assert restored.metric(slot).equals(k) : k;
                assert restored.subMetric(slot).equals(k) : k;
                assert restored.rawTitle(slot).equals(HudStyle.fallbackTitle(k, "")) : k;
                assert restored.chartMetric(slot).equals(HudStyle.isChartable(k) ? k : "") : k;
                assert restored.rev() == h.rev();
            }
            h.setChartMetric(slot, "plugW");
            assert h.chartMetric(slot).equals("plugW");
            h.resetSlot(slot);
            assert h.metric(slot).equals(HudStyle.DEFAULT_METRICS[slot]);
        }
        assert h.isClear();
        s.pcCpuName = "CPU name";
        s.pcGpuName = "GPU name";
        s.pcName = "PC";
        s.pcDiskName = "D:";
        s.pcUptime = 3660;
        s.pcDiskRead = 1024f;
        s.pcDiskWrite = 1048576f;
        s.pcVramUsed = 3072;
        s.pcVramTotal = 8192;
        s.pcGpuWatts = 0;
        s.diskRows = java.util.Collections.singletonList(new BridgeState.DiskRow("D:", 14, 21));
        assert formatMetricValue(s, "cpuN").equals("CPU name");
        assert formatMetricValue(s, "gpuN").equals("GPU name");
        assert formatMetricValue(s, "name").equals("PC");
        assert formatMetricValue(s, "diskN").equals("D:");
        assert formatMetricValue(s, "up").equals("1小时1分");
        assert formatMetricValue(s, "source").equals("Windows");
        s.argus = true;
        assert formatMetricValue(s, "source").equals("Argus");
        assert formatMetricValue(s, "vramGB").equals("3.00 / 8.00 GB");
        assert formatMetricValue(s, "diskRead").equals("1.0 KB/s");
        assert formatMetricValue(s, "diskWrite").equals("1.00 MB/s");
        assert formatMetricValue(s, "disks").equals("D:21%");
        assert formatMetricValue(s, "gpuW").equals("0 W");
        assert formatMetricValue(s, "plugW").equals("—");
        assert formatMetricValue(s, "plugToday").equals("—");
        s.pcStatsAt = SystemClock.now = 60001;
        s.plug = new BridgeState.PlugReading(0, .73f, 29, s.pcStatsAt);
        s.sparks.record(s);
        assert formatMetricValue(s, "plugW").equals("0 W");
        assert formatMetricValue(s, "plugToday").equals("0.73 kWh");
        s.pcStatsAt = SystemClock.now = 61002;
        s.sparks.record(s);
        assert formatMetricValue(s, "plugW").equals("—");
        float[] out = new float[48];
        for (String key : HudStyle.CHART_METRICS) {
            assert HudStyle.isChartable(key);
            assert s.sparks.copy(key, out) == 2 : key;
        }
        s.sparks.copy("plugW", out);
        assert out[0] == 0 && Float.isNaN(out[1]);
        s.sparks.copy("plugToday", out);
        assert out[0] == .73f && out[1] == .73f;
        s.sparks.copy("vramGB", out);
        assert out[1] == 3f;
        s.sparks.copy("diskRead", out);
        assert out[1] == 1024f;
        s.sparks.copy("diskWrite", out);
        assert out[1] == 1048576f;
        s.clearPcStats();
        assert s.sparks.copy("plugW", out) == 0;
        System.out.println("PASS: 27 metrics in four slots, labels, preferences, 19 chart series and expiry");
    }
}
"""


def main():
    methods = "\n".join(method("StatusHudView.java", "private static " + signature)
                        for signature in ("String formatMetricValue(", "float metricUsage(", "String formatPct(",
                                          "String formatTemp(", "String formatRate(", "String formatUptime("))
    with tempfile.TemporaryDirectory(prefix="lx04-cards-") as tmp:
        root = Path(tmp)
        files = {
            "JSONObject.java": JSON, "JSONArray.java": ARRAY,
            "SystemClock.java": "package android.os; public class SystemClock { public static long now; "
                                "public static long elapsedRealtime() { return now; } }",
            "Color.java": "package android.graphics; public class Color { "
                          "public static int parseColor(String s) {return 0;} }",
            "MetricTest.java": TEST.replace("// Real formatting methods inserted here.", methods),
        }
        for name, body in files.items():
            (root / name).write_text(body, encoding="utf-8")
        subprocess.run(["javac", "--release", "8", "-encoding", "UTF-8", "-d", root,
                        JAVA / "BridgeState.java", JAVA / "HudStyle.java", JAVA / "SparkHistory.java",
                        *root.glob("*.java")], check=True)
        subprocess.run(["java", "-ea", "-cp", root, PACKAGE + ".MetricTest"], check=True)


if __name__ == "__main__":
    main()
