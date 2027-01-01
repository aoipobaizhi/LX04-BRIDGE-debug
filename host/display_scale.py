"""Per-display DPI presets for an active, independent Windows output only.

Windows has no public setter for its per-monitor DPI presets. The optional
source requests below use the layout described by lihas/windows-DPI-scaling-sample.
Reject unsupported responses, clones, and custom scale values.
"""
import ctypes as c
from ctypes import wintypes as w

_user = c.WinDLL("user32")
_PRESETS = (100, 125, 150, 175, 200, 225, 250, 300, 350, 400, 450, 500)


class _Source(c.Structure):
    _fields_ = [("adapter", w.DWORD * 2), ("id", w.DWORD)]


class _Path(c.Structure):
    # DISPLAYCONFIG_PATH_INFO. Only the source adapter and ID are needed.
    _fields_ = [("source", _Source), ("remaining", w.DWORD * 15)]


class _Header(c.Structure):
    _fields_ = [("type", w.LONG), ("size", w.DWORD), ("source", _Source)]


class _Name(c.Structure):
    _fields_ = [("header", _Header), ("name", w.WCHAR * 32)]


class _Read(c.Structure):
    _fields_ = [("header", _Header), ("minimum", w.LONG), ("now", w.LONG), ("maximum", w.LONG)]


class _Write(c.Structure):
    _fields_ = [("header", _Header), ("value", w.LONG)]


def _source(key):
    for _ in range(3):
        count, modes = w.DWORD(), w.DWORD()
        if _user.GetDisplayConfigBufferSizes(2, c.byref(count), c.byref(modes)):
            break
        paths = (_Path * count.value)()
        buffers = (c.c_uint64 * (8 * modes.value))()
        rc = _user.QueryDisplayConfig(2, c.byref(count), paths, c.byref(modes), buffers, None)
        if rc == 122:
            continue
        if rc:
            break
        matches = []
        for path in paths[:count.value]:
            packet = _Name(_Header(1, c.sizeof(_Name), path.source))
            if not _user.DisplayConfigGetDeviceInfo(c.byref(packet)) and packet.name == key:
                matches.append(path.source)
        if len(matches) == 1:
            return matches[0]
        break
    return None


def _read(key):
    source = _source(key)
    if source is None:
        return None
    packet = _Read(_Header(-3, c.sizeof(_Read), source))
    if _user.DisplayConfigGetDeviceInfo(c.byref(packet)):
        return None
    # Windows can remember 150% after a smaller resolution caps effective DPI
    # at 100%. Accept a previous valid preset, never an arbitrary custom value.
    if not packet.minimum <= 0 <= packet.maximum or not 0 <= packet.now - packet.minimum < len(_PRESETS):
        return None
    if packet.maximum - packet.minimum >= len(_PRESETS):
        return None
    return packet


def options(key):
    packet = _read(key)
    if packet is None:
        return (), 0
    return (_PRESETS[:1 + packet.maximum - packet.minimum],
            _PRESETS[min(packet.maximum, packet.now) - packet.minimum])



def apply(key, percent, validate_target):
    # Only the caller's live Parsec lease can authorize this exact source.
    packet = _read(key)
    if not packet or percent not in _PRESETS:
        raise RuntimeError("无法使用此缩放比例")
    value = _PRESETS.index(percent) + packet.minimum
    if value > packet.maximum:
        raise RuntimeError("当前分辨率不支持此缩放比例")
    if value == packet.now:
        return
    write = _Write(_Header(-4, c.sizeof(_Write), packet.header.source), value)
    validate_target(key)
    if _user.DisplayConfigSetDeviceInfo(c.byref(write)):
        raise RuntimeError("Windows 未接受此缩放比例")
