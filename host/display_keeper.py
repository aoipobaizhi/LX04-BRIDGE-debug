"""Per-logon LX04 display holder. No service, files, network or administrator rights."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import json
import mmap
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid


# Local names and the caller's default security descriptor restrict these objects to
# this interactive session. Only the holder keeps the mapping open between calls.
_PREFIX = r"Local\LX04.PCBridge.Display.1."
_SIZE = 4096
_k = c.WinDLL("kernel32", use_last_error=True)
_k.CreateMutexW.argtypes = [c.c_void_p, w.BOOL, w.LPCWSTR]
_k.CreateMutexW.restype = w.HANDLE
_k.CreateEventW.argtypes = [c.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR]
_k.CreateEventW.restype = w.HANDLE
_k.OpenEventW.argtypes = [w.DWORD, w.BOOL, w.LPCWSTR]
_k.OpenEventW.restype = w.HANDLE
_k.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
_k.WaitForSingleObject.restype = w.DWORD
for _op in (_k.ReleaseMutex, _k.SetEvent, _k.CloseHandle):
    _op.argtypes = [w.HANDLE]
    _op.restype = w.BOOL


@contextmanager
def _mutex(name, timeout=1000):
    handle = _k.CreateMutexW(None, False, _PREFIX + name)
    if not handle:
        raise c.WinError(c.get_last_error())
    acquired = False
    try:
        result = _k.WaitForSingleObject(handle, timeout)
        acquired = result in (0, 0x80)  # acquired, or previous owner died
        if not acquired and (timeout or result != 0x102):
            raise RuntimeError("扩展屏助手忙，请稍后重试")
        yield acquired
    finally:
        if acquired:
            _k.ReleaseMutex(handle)
        _k.CloseHandle(handle)


def _mapping():
    return mmap.mmap(-1, _SIZE, tagname=_PREFIX + "State")


def _publish(mapping, token, phase, device="", error=""):
    data = json.dumps([token, phase, device, error[:240]], ensure_ascii=False).encode()
    with _mutex("StateLock"):
        mapping[:len(data) + 1] = data + b"\0"


def snapshot():
    """The token identifies a particular helper, never a Windows display number."""
    with _mutex("StateLock"), _mapping() as mapping:
        raw = mapping[:].partition(b"\0")[0]
    if not raw:
        return None
    token, phase, device, error = json.loads(raw)
    if not isinstance(token, str) or len(token) != 32 or not token.isalnum():
        raise RuntimeError("扩展屏助手状态无效")
    event = _k.OpenEventW(0x00100000, False, _PREFIX + "Stop." + token)
    if not event:
        return None
    try:
        if _k.WaitForSingleObject(event, 0) == 0:
            phase = "stopping"
    finally:
        _k.CloseHandle(event)
    return token, phase, device, error


def retained():
    try:
        state = snapshot()
        return bool(state and state[1] in ("starting", "ready", "recovering"))
    except (OSError, RuntimeError, ValueError, TypeError):
        # Discovery runs during tray startup. Unavailable IPC must not prevent login.
        return False


def close(token=None):
    try:
        state = snapshot()
    except (OSError, RuntimeError, ValueError, TypeError):
        return False
    if not state or (token is not None and token != state[0]):
        return False
    # Per-incarnation events prevent a delayed close from affecting a new display.
    event = _k.OpenEventW(0x0002, False, _PREFIX + "Stop." + state[0])
    if not event:
        return False
    try:
        return bool(_k.SetEvent(event))
    finally:
        _k.CloseHandle(event)


def _launch():
    frozen = getattr(sys, "frozen", False)
    argv = [sys.executable]
    if not frozen:
        argv.append(str(Path(__file__).resolve()))
    argv.append("--display-keeper")
    env = os.environ.copy()
    if frozen:
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    opts = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, close_fds=True, env=env,
                cwd=str(Path(argv[0] if frozen else argv[1]).parent))
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        return subprocess.Popen(argv, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **opts)
    except PermissionError:
        # Some logon tasks prohibit job breakaway. Ordinary parents do not own
        # their children's lifetime, so a separate process still handles app exit.
        return subprocess.Popen(argv, creationflags=flags, **opts)


def acquire(cancelled, before_launch):
    """Serialize launch, including the interval before the child opens its mapping."""
    with _mutex("Launch", 20000):
        deadline = time.monotonic() + 18
        child = None
        while time.monotonic() < deadline:
            state = snapshot()
            if state:
                token, phase, device, error = state
                if cancelled.is_set():
                    if child is not None:
                        close(token)
                    return None
                if phase == "ready" and device:
                    return token, device, child is not None
                if phase == "error":
                    raise RuntimeError(error or "无法创建扩展屏")
            elif child is None:
                if cancelled.is_set():
                    return None
                before_launch()
                if cancelled.is_set():
                    return None
                child = _launch()
            elif child.poll() is not None:
                raise RuntimeError("扩展屏助手已退出")
            time.sleep(.08)
        raise RuntimeError("正在等待扩展屏助手就绪")


def _serve(mapping, stop, token):
    import virtual_display as vdd

    def stopped(ms=0):
        return _k.WaitForSingleObject(stop, ms) == 0

    previous = ""
    while not stopped():
        # A failed driver handle can leave a display enumerated for a short time.
        # Never create another one while the previous device is still present.
        if previous:
            try:
                if vdd._matching(previous) or not vdd.screen_mirror.list_monitors():
                    stopped(1000)
                    continue
            except OSError:
                stopped(1000)
                continue
        owner = vdd.Lease()
        try:
            owner._open_native(stopped)
            if stopped():
                break
            previous = owner._device_id
            _publish(mapping, token, "ready", previous)
            misses = 0
            while not stopped(1000):
                if owner._error:
                    break
                try:
                    present = vdd._matching(previous) or not vdd.screen_mirror.list_monitors()
                except OSError:
                    continue
                if present:
                    misses = 0
                else:
                    misses += 1
                    if misses >= 4:
                        # A removed driver's old index might now belong to a different client.
                        owner._lost = True
                        break
        except (OSError, RuntimeError) as exc:
            if not previous and not stopped():
                _publish(mapping, token, "error", error=str(exc))
                stopped(1500)
                return 1
        finally:
            try:
                _publish(mapping, token, "stopping" if stopped() else "recovering")
            finally:
                owner._stop_native()
        stopped(1500)
    return 0


def main():
    with _mutex("Owner", 0) as owner:
        if not owner:
            return 0
        token = uuid.uuid4().hex
        stop = _k.CreateEventW(None, True, False, _PREFIX + "Stop." + token)
        if not stop:
            return 1
        try:
            with _mapping() as mapping:
                _publish(mapping, token, "starting")
                return _serve(mapping, stop, token)
        finally:
            _k.CloseHandle(stop)


if __name__ == "__main__" and "--display-keeper" in sys.argv:
    raise SystemExit(main())
