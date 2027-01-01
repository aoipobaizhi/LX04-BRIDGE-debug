"""Session-scoped Windows desktop extension. Never use the primary as fallback."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
import threading
import time
import uuid

import display_scale
import display_keeper
import screen_mirror

_k = c.WinDLL("kernel32", use_last_error=True)
_user = c.WinDLL("user32", use_last_error=True)
_cfg = c.WinDLL("cfgmgr32")
_k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
_k.CreateFileW.restype = w.HANDLE
_k.DeviceIoControl.argtypes = [w.HANDLE, w.DWORD, c.c_void_p, w.DWORD, c.c_void_p, w.DWORD, c.POINTER(w.DWORD), c.c_void_p]
_k.CloseHandle.argtypes = [w.HANDLE]
_user.EnumDisplayDevicesW.argtypes = [w.LPCWSTR,w.DWORD,c.c_void_p,w.DWORD]
_user.EnumDisplaySettingsW.argtypes = [w.LPCWSTR,w.DWORD,c.c_void_p]
_user.ChangeDisplaySettingsExW.argtypes = [w.LPCWSTR,c.c_void_p,w.HWND,w.DWORD,c.c_void_p]


class _Device(c.Structure):
    _fields_ = [("cb", w.DWORD), ("name", w.WCHAR*32), ("description", w.WCHAR*128),
                ("flags", w.DWORD), ("id", w.WCHAR*128), ("key", w.WCHAR*128)]


def _devices(name=None):
    for i in range(64):
        d = _Device()
        d.cb = c.sizeof(d)
        if not _user.EnumDisplayDevicesW(name, i, c.byref(d), 0):
            break
        yield d


def _adapters():
    return [d for d in _devices() if "parsec" in d.description.casefold()]


def _matching(device_id):
    """Monitor instance identity survives Windows renumbering DISPLAYn sources."""
    return {d.name for d in _adapters() if device_id and
            any(child.id == device_id for child in _devices(d.name))}


def retained():
    return display_keeper.retained()


def close_retained():
    return display_keeper.close()


def _handle():
    # Parsec VDD device interface and command layout documented by nomi-san/parsec-vdd.
    guid = (c.c_byte * 16).from_buffer_copy(uuid.UUID("00b41627-04c4-429e-a26e-0265cf50c8fa").bytes_le)
    size = w.ULONG()
    if _cfg.CM_Get_Device_Interface_List_SizeW(c.byref(size), guid, None, 0) or size.value < 2:
        raise RuntimeError("需要安装 Parsec Virtual Display Driver")
    paths = c.create_unicode_buffer(size.value)
    if _cfg.CM_Get_Device_Interface_ListW(guid, None, paths, size, 0) or not paths.value:
        raise RuntimeError("无法找到 Parsec 虚拟显示设备")
    handle = _k.CreateFileW(paths.value, 0xc0000000, 3, None, 3, 0x80, None)
    if handle == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    return handle


def _command(handle, code, index=0):
    data = c.create_string_buffer(index.to_bytes(2, "big"), 32)
    result, count = w.DWORD(), w.DWORD()
    if not _k.DeviceIoControl(handle, code, data, len(data), c.byref(result), 4, c.byref(count), None):
        raise c.WinError(c.get_last_error())
    if code == 0x22e004 and (count.value < 4 or result.value >= 16):
        raise RuntimeError("Parsec 未能分配虚拟显示器")
    return result.value


def _independent(monitors, keys):
    for m in monitors:
        if m.key not in keys or m.primary or m.width <= 0 or m.height <= 0:
            continue
        if all(other.key == m.key or m.left + m.width <= other.left or
               other.left + other.width <= m.left or m.top + m.height <= other.top or
               other.top + other.height <= m.top for other in monitors):
            return m
    return None


class _Mode(c.Structure):
    # Public display portion of DEVMODEW, including the complete trailing fields.
    _fields_ = [("device", w.WCHAR*32), ("spec", w.WORD), ("version", w.WORD),
                ("size", w.WORD), ("extra", w.WORD), ("fields", w.DWORD),
                ("x", w.LONG), ("y", w.LONG), ("orient", w.DWORD), ("fixed", w.DWORD),
                ("padding", c.c_byte*76), ("bits", w.DWORD), ("width", w.DWORD),
                ("height", w.DWORD), ("flags", w.DWORD), ("hz", w.DWORD), ("tail", c.c_byte*32)]


def _modes(key):
    # Use the advertised 32-bit modes and prefer 60 Hz at each resolution.
    modes = {}
    for i in range(2048):
        dm = _Mode()
        dm.size = c.sizeof(dm)
        if not _user.EnumDisplaySettingsW(key, i, c.byref(dm)):
            break
        if dm.bits == 32 and dm.width >= 800 and dm.height >= 480 and 48 <= dm.hz <= 75:
            name = f"{dm.width}×{dm.height}"
            if name not in modes or abs(dm.hz - 60) < abs(modes[name].hz - 60):
                modes[name] = dm
    return dict(sorted(modes.items(), key=lambda pair: (pair[1].width, pair[1].height)))


def _preferred(modes):
    return next((s for s in ("800×480", "1000×600", "1440×900", "1280×800") if s in modes),
                next(iter(modes), ""))


def _switch(key, dm, attach=None):
    # Omit DM_POSITION when resizing an existing display to keep the Windows layout.
    dm.fields = 0x00080000 | 0x00100000 | 0x00400000
    if attach:
        dm.fields |= 0x20
        dm.x, dm.y = attach
    for flags in (2, 0):  # CDS_TEST, then apply temporarily
        if _user.ChangeDisplaySettingsExW(key, c.byref(dm), None, flags, None):
            raise RuntimeError("Windows 未接受此分辨率")


class Lease:
    """Host-side binding. Only the session helper runs the driver heartbeat."""
    def __init__(self):
        self.cancelled = threading.Event()
        self.key = ""
        self._worker = None
        self._error = ""
        self._device_id = ""
        self._token = ""
        self._lost = False
        self._allocated_at = None
        self._bind_lock = threading.Lock()
        self._modes = {}
        self.current = {}

    def close(self):
        """Explicit user action only. False means this binding had no known holder."""
        self.cancelled.set()
        if self._token:
            display_keeper.close(self._token)
            return True
        return False

    def _stop_native(self):
        if self._device_id and not self._lost:
            # Avoid a stale remove if the driver was unplugged or reset.
            try:
                self._lost = not _matching(self._device_id)
            except OSError:
                self._lost = True
        self.cancelled.set()
        if self._worker and self._worker is not threading.current_thread():
            self._worker.join(timeout=1)

    def _maintain(self):
        handle = index = None
        try:
            handle = _handle()
            if self.cancelled.is_set():
                return
            index = _command(handle, 0x22e004)
            self._allocated_at = time.monotonic()
            while True:
                _command(handle, 0x22a00c)
                if self.cancelled.wait(.07):
                    break
        except (OSError,RuntimeError) as exc:
            self._error = str(exc)
            self._lost = True
        finally:
            if handle is not None:
                try:
                    if index is not None and not self._lost:
                        _command(handle, 0x22a008, index)
                        _command(handle, 0x22a00c)
                except OSError:
                    pass
                _k.CloseHandle(handle)

    def _target(self, key):
        if (not key or self.cancelled.is_set() or self._error or self.key != key or
                key not in {d.name for d in _adapters() if d.flags & 1}):
            raise RuntimeError("扩展屏已断开")
        if self._token:
            state = display_keeper.snapshot()
            if not state or state[:3] != (self._token, "ready", self._device_id):
                raise RuntimeError("扩展屏助手已更换")
        if self._device_id and not any(d.id == self._device_id for d in _devices(key)):
            raise RuntimeError("扩展屏已更换")
        active = _independent(screen_mirror.list_monitors(), {key})
        if not active:
            raise RuntimeError("扩展屏不可用")
        return active

    def settings(self):
        active = self._target(self.key)
        scales, scale = display_scale.options(self.key)
        size = f"{active.width}×{active.height}"
        sizes = list(self._modes)
        if size not in sizes:
            sizes.append(size)
        return dict(sizes=sizes, size=size, scales=[f"{x}%" for x in scales],
                    scale=f"{scale}%" if scale else "")

    def configure(self, size="", scale="", initial=False):
        """Change only the independent display and read back Windows' actual values."""
        screen_mirror._thread_dpi()
        key = self.key
        active = self._target(key)
        if initial:
            self._modes = _modes(key)
            if size not in self._modes:
                size, scale = _preferred(self._modes), ""
        if size and size != f"{active.width}×{active.height}":
            if size not in self._modes:
                raise RuntimeError("当前驱动不支持此分辨率")
            self._target(key)
            _switch(key, self._modes[size])
            for _ in range(16):
                if self.cancelled.wait(.10):
                    raise RuntimeError("已退出扩展桌面")
                active = self._target(key)
                if f"{active.width}×{active.height}" == size:
                    break
            else:
                raise RuntimeError("分辨率切换未生效")
        options, current = display_scale.options(key)
        if options and (size or scale):
            labels = [f"{x}%" for x in options]
            if scale and scale not in labels and not initial:
                raise RuntimeError("请先切换到支持此比例的分辨率")
            # Default to the largest Windows preset for readability on a 4-inch panel.
            requested = options[labels.index(scale)] if scale in labels else options[-1]
            if requested != current or size:
                display_scale.apply(key, requested, self._target)
                for _ in range(15):
                    if self.cancelled.wait(.10):
                        raise RuntimeError("已退出扩展桌面")
                    if display_scale.options(key)[1] == requested:
                        break
                else:
                    raise RuntimeError("缩放未生效，请检查 Windows 自定义缩放")
        return self.settings()

    def open(self, size="", scale=""):
        return self.recover(size, scale)

    def recover(self, size="", scale=""):
        """Rebind the owned device, or ask a new holder to replace a lost one."""
        screen_mirror._thread_dpi()
        with self._bind_lock:
            if self.cancelled.is_set():
                return ""

            def before_launch():
                if self._device_id and _matching(self._device_id):
                    raise RuntimeError("上次扩展屏仍在退出，稍后重试")

            result = display_keeper.acquire(self.cancelled, before_launch)
            if not result:
                return ""
            self._token, self._device_id, created = result
            if self.cancelled.is_set():
                self.close()
                return ""
            keys = _matching(self._device_id)
            if len(keys) != 1:
                raise RuntimeError("未能唯一识别 LX04 扩展屏")
            self.key = next(iter(keys))
            self._target(self.key)
            if created:
                try:
                    self.current = self.configure(size, scale, initial=True)
                except RuntimeError as exc:
                    self.current = self.settings()
                    self.current["note"] = str(exc)
            else:
                # Keep user changes made in Windows while the host wasn't running.
                self._modes = _modes(self.key)
                self.current = self.settings()
            return self.key

    def _open_native(self, stopped):
        """Called only while display_keeper owns the logon-session mutex."""
        screen_mirror._thread_dpi()
        old = screen_mirror.list_monitors()
        if not old:
            raise RuntimeError("未找到主显示器")
        previous = {child.id for adapter in _adapters() for child in _devices(adapter.name)}
        self._worker = threading.Thread(target=self._maintain, name="lx04-display", daemon=True)
        self._worker.start()
        started = time.monotonic()
        observed = None
        fitted = False
        while not self.cancelled.wait(.20) and time.monotonic() - started < 12:
            if stopped():
                return ""
            if self._error:
                raise RuntimeError(self._error)
            if self._allocated_at is None:
                continue
            monitors = screen_mirror.list_monitors()
            current = _adapters()
            children = {(d.name, child.id) for d in current for child in _devices(d.name)
                        if child.id and child.id not in previous}
            if len(children) > 1:
                raise RuntimeError("检测到多个新增虚拟屏，已取消")
            if children:
                candidate = next(iter(children))
                if observed is not None and observed[1] != candidate[1]:
                    raise RuntimeError("扩展屏设备已更换，已取消")
                observed = candidate
            keys = {name for name, _ in children} - {m.key for m in old}
            if any(m.primary and m.key in keys for m in monitors):
                raise RuntimeError("虚拟屏被设为主屏，已取消")
            active = _independent(monitors, keys)
            if active and time.monotonic() - self._allocated_at > .85:
                self.key = active.key
                self._device_id = next(iter(children))[1]
                return self.key
            if not fitted and not active and time.monotonic() - started > 2:
                target = next((d for d in current if d.name in keys and not d.flags & 1
                               and list(_devices(d.name))), None)
                if target and not self.cancelled.is_set():
                    modes = _modes(target.name)
                    if modes:
                        _switch(target.name, modes[_preferred(modes)],
                                (max(m.left + m.width for m in old), 0))
                    fitted = True
        if not self.cancelled.is_set():
            raise RuntimeError("未检测到独立的 Parsec 扩展屏，请检查 Windows 显示设置")
        return ""
