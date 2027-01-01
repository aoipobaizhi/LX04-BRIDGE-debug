"""Read only Argus get_overview over the local stdio MCP transport."""
from __future__ import annotations

import atexit
import json
import math
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time

_EXE = Path(os.environ.get("ProgramW6432", r"C:\Program Files")) / "Argus" / "argus.exe"


def _number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _receive(proc, replies):
    try:
        with proc.stdout as stream:
            while True:
                line = stream.readline(1024 * 1024)
                if not line or not line.endswith(b"\n"):
                    break
                msg = json.loads(line)
                if isinstance(msg, dict) and "id" in msg:
                    replies.put(msg)
    except (OSError, ValueError):
        pass
    finally:
        replies.put({})


class Argus:
    def __init__(self):
        self.proc = None
        self.next_try = 0.0
        self.seq = 0
        self.lock = threading.Lock()

    def close(self):
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            proc.stdin.close()
            proc.wait(timeout=0.4)
        except (OSError, subprocess.TimeoutExpired):
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass

    def _request(self, method, params, notify=False):
        self.seq += 1
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            msg["id"] = self.seq
        self.proc.stdin.write((json.dumps(msg) + "\n").encode())
        self.proc.stdin.flush()
        if notify:
            return
        reply = self.replies.get(timeout=1.5)
        if reply.get("id") != self.seq or "result" not in reply:
            raise ValueError("Invalid Argus reply")
        return reply["result"]

    def overview(self):
        with self.lock:
            if time.monotonic() < self.next_try:
                return None
            try:
                if self.proc is None or self.proc.poll() is not None:
                    self.close()
                    if not _EXE.is_file():
                        self.next_try = time.monotonic() + 60
                        return None
                    self.proc = subprocess.Popen(
                        [str(_EXE), "--mcp"], cwd=_EXE.parent,
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                    self.replies = queue.SimpleQueue()
                    threading.Thread(target=_receive, args=(self.proc, self.replies),
                                     name="lx04-argus", daemon=True).start()
                    self._request("initialize", {
                        "protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "LX04 PC Bridge", "version": "169"}})
                    self._request("notifications/initialized", {}, notify=True)
                result = self._request("tools/call", {"name": "get_overview", "arguments": {}})
                if result.get("isError"):
                    raise ValueError("Argus unavailable")
                data = result.get("structuredContent") or json.loads(result["content"][0]["text"])
                age = data.get("sampleAgeSeconds")
                if _number(age) and age <= 5:
                    return data
            except (OSError, ValueError, AttributeError, TypeError, KeyError, IndexError, queue.Empty):
                self.close()
                self.next_try = time.monotonic() + 15
            return None


def readings(data, gpu_name, short_name, selected=None, *, volumes_out=None):
    """Whitelist metrics. Do not forward full MCP responses or process data."""
    out = {}
    cpu = data.get("cpu") or {}
    mem = data.get("memory") or {}
    for src, key, dest, scale in (
        (cpu, "usagePercent", "cpu", 1), (cpu, "packageCelsius", "cpuT", 1),
        (mem, "usedPercent", "ram", 1), (mem, "usedMiB", "ramU", 1024),
        (mem, "totalMiB", "ramT", 1024)
    ):
        if _number(src.get(key)):
            out[dest] = round(src[key] / scale, 2)
    cards = data.get("gpus") or []
    gpu = next((g for g in cards if short_name(g.get("name") or "").casefold()
                == gpu_name.casefold()), None)
    if gpu is None and len(cards) == 1 and not gpu_name:
        gpu = cards[0]
    if gpu:
        for field, dest in (("usagePercent", "gpu"), ("celsius", "gpuT"), ("watts", "gpuW")):
            if _number(gpu.get(field)):
                out[dest] = gpu[field]
        if gpu.get("name"):
            out["gpuN"] = short_name(gpu["name"])
        used, total = gpu.get("dedicatedUsedMiB"), gpu.get("dedicatedTotalMiB")
        if _number(used) and _number(total) and total > 0:
            out.update(vramU=used, vramT=total, vram=round(100 * used / total, 1))
    disks = data.get("disks") or []
    busy = {}
    for d in disks:
        # Physical-drive counters cannot distinguish partitions. Leave the
        # per-volume Windows samples intact if Argus reports a shared disk.
        volumes = d.get("volumes") or []
        if (not isinstance(volumes, list) or len(volumes) != 1
                or not isinstance(volumes[0], str)
                or not re.fullmatch(r"[A-Za-z]:[\\/]?", volumes[0])):
            continue
        letter = volumes[0][:2].upper()
        sample = {}
        for field, dest in (("readKiBps", "diskRead"), ("writeKiBps", "diskWrite")):
            if _number(d.get(field)):
                sample[dest] = round(d[field] * 1024)
        if letter == selected:
            out.update(sample)
        if _number(d.get("activePercent")):
            sample["diskIo"] = busy[letter] = min(100, d["activePercent"])
        if volumes_out is not None and sample:
            volumes_out[letter] = sample
    return out, busy


client = Argus()
atexit.register(client.close)
