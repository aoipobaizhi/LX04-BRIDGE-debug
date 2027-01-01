"""Regression checks for the optional local telemetry and HDR capture fallback."""
import gc
from unittest.mock import Mock, patch
from types import SimpleNamespace
import pc_stats
import argus_stats
import dxgi_grab
import screen_mirror


def check_windows_counters():
    engines = [
        ("pid_1_luid_0x0_0x1_phys_0_eng_0_engtype_3D", 1.0),
        ("pid_1_luid_0x0_0x1_phys_0_eng_1_engtype_VideoEncode", 45.0),
        ("pid_2_luid_0x0_0x1_phys_0_eng_1_engtype_VideoEncode", 12.0),
        ("pid_3_luid_0x0_0x2_phys_0_eng_1_engtype_VideoEncode", 43.0),
        ("pid_4_luid_0x0_0x1_phys_1_eng_1_engtype_VideoEncode", 44.0),
    ]
    assert pc_stats._busiest_engine(engines) == 57
    assert pc_stats._busiest_engine([("unrecognized", 0)]) == 0
    assert pc_stats._busiest_engine([("other", float("nan"))]) is None
    assert pc_stats._busiest_engine([]) is None

    # No real PDH query, volume, GPU driver or Argus process is accessed.
    fake = Mock()
    fake.PdhOpenQueryW.return_value = fake.PdhAddEnglishCounterW.return_value = 0
    fake.PdhCollectQueryData.return_value = 0
    with patch.object(pc_stats, "pdh", fake), \
         patch.object(pc_stats, "_pdh_array") as array, \
         patch.object(pc_stats, "_disk_usage", return_value=(30., 3., 10.)) as usage:
        q = pc_stats._PdhQuery()
        paths = [call.args[1] for call in fake.PdhAddEnglishCounterW.call_args_list]
        assert r"\LogicalDisk(*)\% Disk Time" in paths
        assert r"\PhysicalDisk(_Total)\% Disk Time" not in paths
        assert r"\LogicalDisk(*)\Disk Read Bytes/sec" in paths
        assert r"\LogicalDisk(*)\Disk Write Bytes/sec" in paths
        volumes = [("_Total", 92.), ("D:", 0.), ("C:", 68.), ("E:", -1.)]
        array.side_effect = lambda h: (volumes if h is q.volumes else engines if h is q.gpu else
                [("_Total", 5120), ("D:", 4096), ("C:", 1024)] if h is q.disk_read else
                [("_Total", 128), ("D:", 0), ("C:", 128)] if h is q.disk_write else [])
        s = pc_stats._Sampler.__new__(pc_stats._Sampler)
        s._pdh, s._mahm, s._cpu_model = q, SimpleNamespace(read=lambda: None), ""
        s._cpu_usage, s._ram, s._net = lambda: 5, lambda: (20, 2, 10), lambda: (0, 0)
        s._uptime, s._cores = lambda: 123, lambda: 8
        s._nvml = s._adl = SimpleNamespace(read=lambda: None)
        with patch.object(pc_stats, "_sampler", s):
            per_drive = {}
            sample = pc_stats.snapshot("D:", volumes=per_drive)
            assert pc_stats.footer_rates(per_drive, "", "D:") == {
                "ioDisk":"C:", "ioRead":1024, "ioWrite":128}
            assert sample["gpu"] == 57 and sample["diskIo"] == 0
            assert sample["diskRead"] == 4096 and sample["diskWrite"] == 0
            assert pc_stats.drive_rows(["D:", "C:", "E:"], sample) == [
                ["D:", 0., 30.], ["C:", 68., 30.], ["E:", -1., 30.]]
            assert usage.call_count == 3
            assert pc_stats.drive_rows(["C:"])[0][1] == 68
            assert fake.PdhCollectQueryData.call_count == 2  # initial + snapshot
            c = pc_stats.snapshot("C:")
            assert c["diskIo"] == 68 and c["diskRead"] == 1024 and c["diskWrite"] == 128
            usage.return_value = None
            e = pc_stats.snapshot("E:")
            assert e["diskN"] == "E:" and not {"diskIo", "diskRead", "diskWrite", "disk"}.intersection(e)
            fake.PdhCollectQueryData.return_value = 1
            assert "diskIo" not in pc_stats.snapshot("D:", volumes=per_drive)
            assert per_drive == {}
            assert pc_stats.drive_rows(["D:"])[0][1] == -1
            fake.PdhOpenQueryW.assert_called_once()
        del s, q
        gc.collect()
        fake.PdhCloseQuery.assert_called_once()


check_windows_counters()
with patch.object(argus_stats.client, "overview", return_value={
        "disks": [{"volumes": ["D:\\"], "activePercent": 0}]}):
    selected = {"diskN": "D:", "diskIo": 92, "diskRead": 16, "diskWrite": 0}
    assert pc_stats.apply_argus(selected) == {"D:": 0}
    assert selected == {"diskN": "D:", "diskIo": 0, "source": "Argus",
                        "diskRead": 16, "diskWrite": 0}

snap = {"cpu": 8, "gpu": 90, "gpuN": "RTX 2060", "diskN":"C:", "diskRead": 700}
data = {
    "cpu":{"usagePercent":12.2}, "memory":{"usedPercent": 33},
    "gpus":[{"name":"other", "usagePercent":99},
            {"name":"NVIDIA GeForce RTX 2060", "usagePercent":0,
             "dedicatedUsedMiB":1024,"dedicatedTotalMiB":4096,"sharedUsedMiB":3000}],
    "disks":[{"volumes":["D:","E:"],"readKiBps":10,"writeKiBps":1.25,"activePercent":5},
             {"volumes":["C:"],"readKiBps":2.5,"writeKiBps":0,"activePercent":22}],
    "processes":{"private":"not for the HUD"},
}
with patch.object(argus_stats.client,"overview",return_value=None):
    original = snap.copy()
    assert not pc_stats.apply_argus(snap) and snap == original
with patch.object(argus_stats.client,"overview",return_value=data):
    per_drive = {"D:":{"diskIo":25, "diskRead":50, "diskWrite":0}}
    assert pc_stats.apply_argus(snap, volumes=per_drive) == {"C:":22}
    assert per_drive["C:"] == {"diskIo":22, "diskRead":2560, "diskWrite":0}
    assert pc_stats.footer_rates(per_drive, "", "C:") == {
        "ioDisk":"D:", "ioRead":50, "ioWrite":0}
    assert snap["vram"] == 25 and snap["vramU"] == 1024 and snap["vramT"] == 4096
    assert snap["gpu"] == 0 and snap["diskRead"] == 2560 and snap["diskIo"] == 22
    assert snap["diskWrite"] == 0
    partition = {"diskN": "D:", "diskRead": 512, "diskWrite": 256, "diskIo": 3}
    pc_stats.apply_argus(partition)
    assert partition["diskRead"] == 512 and partition["diskWrite"] == 256 and partition["diskIo"] == 3
    assert snap["source"] == "Argus" and "processes" not in snap
with patch.object(argus_stats.client,"overview",return_value={"gpus":[{"name":"unknown","usagePercent": 22}]}):
    assert pc_stats.apply_argus(snap) == {} and snap["gpu"] == 0
g = screen_mirror._Grabber()
mon = SimpleNamespace(key="test",width=1920,height=1080)
capture = Mock(key="test")
capture.blit.side_effect = dxgi_grab.UnsupportedFormat(10)
g._dxgi = capture
assert not g._blit_dxgi(mon) and not g._blit_dxgi(mon)
capture.close.assert_called_once()
assert g._dxgi is None and g._gdi_only_key == "test"
print("Argus, VRAM, disk and mirror checks passed")
