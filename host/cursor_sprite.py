"""Serialize only the currently shown Windows cursor, including ANI steps, for the paired LX04."""
from __future__ import annotations

import base64
import ctypes as c
from ctypes import wintypes as w
import os
import socket
from pathlib import Path
import struct
import time
import winreg
import zlib

import screen_mirror as screen

# Standard cursor handles are shared. The registry supplies timing, never pixels or paths on the wire.
ROLES = {32512:"Arrow", 32513:"IBeam", 32514:"Wait", 32515:"Crosshair", 32516:"UpArrow",
         32642:"SizeNWSE", 32643:"SizeNESW", 32644:"SizeWE", 32645:"SizeNS", 32646:"SizeAll",
         32648:"No", 32649:"Hand", 32650:"AppStarting", 32651:"Help"}
MAX_SIDE = 128
MAX_STEPS = 32
MAX_BYTES = 64 * 1024


class Bitmap(c.Structure):
    _fields_ = [("kind", w.LONG), ("width", w.LONG), ("height", w.LONG), ("stride", w.LONG),
                ("planes", w.WORD), ("bits", w.WORD), ("data", c.c_void_p)]


gdi = screen.gdi32
gdi.GetObjectW.argtypes = [w.HANDLE, c.c_int, c.c_void_p]
gdi.CreateDIBSection.argtypes = [w.HDC, c.c_void_p, w.UINT, c.POINTER(c.c_void_p), w.HANDLE, w.DWORD]
gdi.CreateDIBSection.restype = w.HBITMAP
screen.user32.LoadCursorW.argtypes = [w.HINSTANCE, c.c_void_p]
screen.user32.LoadCursorW.restype = w.HANDLE


def _timing(data):
    if data[:4] != b"RIFF" or data[8:12] != b"ACON":
        return [100]
    at = 12
    steps, rate, rates = 1, 6, ()
    while at + 8 <= len(data):
        tag, size = struct.unpack_from("<4sI", data, at)
        at += 8
        if at + size > len(data):
            break
        if tag == b"anih" and size >= 36:
            fields = struct.unpack_from("<9I", data, at)
            steps = min(MAX_STEPS, fields[2] or fields[1] or 1)
            rate = fields[7] or 6
        elif tag == b"rate":
            rates = struct.unpack_from("<%dI" % min(size // 4, MAX_STEPS), data, at)
        at += size + (size & 1)
    return [min(3000, max(16, round((rates[i] if i < len(rates) else rate) * 1000 / 60)))
            for i in range(steps)]


def _animation(role):
    if role:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Cursors") as key:
                path = Path(os.path.expandvars(winreg.QueryValueEx(key,role)[0]))
            if (path.suffix.lower() == ".ani" and path.is_absolute() and not str(path).startswith("\\\\")
                    and path.stat().st_size <= 8 * 1024 * 1024):
                with path.open("rb") as f:
                    return _timing(f.read(65536))
        except (OSError, ValueError, TypeError):
            pass
    return [100]


def _geometry(handle):
    icon = screen.ICONINFO()
    if not screen.user32.GetIconInfo(handle, c.byref(icon)):
        raise OSError("cursor handle unavailable")
    try:
        bitmap = Bitmap()
        if not gdi.GetObjectW(icon.hbmColor or icon.hbmMask, c.sizeof(bitmap), c.byref(bitmap)):
            raise OSError("no cursor bitmap")
        width, height = bitmap.width, bitmap.height if icon.hbmColor else bitmap.height // 2
        scale = min(1., MAX_SIDE / max(width,height,1))
        if min(width,height) <= 0:
            raise ValueError("empty cursor")
        return (max(1,round(width*scale)), max(1,round(height*scale)),
                round(icon.xHotspot*scale), round(icon.yHotspot*scale))
    finally:
        for bmp in (icon.hbmMask,icon.hbmColor):
            if bmp:
                gdi.DeleteObject(bmp)


def _frames(handle, width, height, steps):
    # Render on two solid backgrounds to recover transparency and antialiasing
    # for both modern alpha cursors and old monochrome mask cursors.
    dc = gdi.CreateCompatibleDC(None)
    if not dc:
        raise OSError("cursor DC")
    bits = c.c_void_p()
    header = c.create_string_buffer(struct.pack("<IiiHHIIiiII",40,width,-height,1,32,0,0,0,0,0,0))
    dib = old = None
    frames = []
    try:
        dib = gdi.CreateDIBSection(dc, header, 0, c.byref(bits), None, 0)
        if not dib or not bits.value:
            raise OSError("cursor DIB")
        old = gdi.SelectObject(dc, dib)
        if not old:
            raise OSError("cursor select")
        size = width*height*4
        for step in range(steps):
            planes = []
            for bg in (0,255):
                c.memset(bits, bg, size)
                if not screen.user32.DrawIconEx(dc,0,0,handle,width,height,step,None,3):
                    break
                gdi.GdiFlush()
                planes.append(c.string_at(bits, size))
            if len(planes)!=2:
                break
            black, white = planes
            rgba = bytearray(size)
            for i in range(0,size,4):
                a = min(255, 255 - (white[i+1] - black[i+1]))
                if a:
                    rgba[i] = min(255,(black[i+2]*255+a//2)//a)
                    rgba[i+1] = min(255,(black[i+1]*255+a//2)//a)
                    rgba[i+2] = min(255,(black[i]*255+a//2)//a)
                    rgba[i+3] = a
            frames.append(bytes(rgba))
    finally:
        if old:
            gdi.SelectObject(dc, old)
        if dib:
            gdi.DeleteObject(dib)
        gdi.DeleteDC(dc)
    if not frames or not any(frames[0][3::4]):
        raise ValueError("no visible cursor")
    return frames


def _png(width, height, frames):
    def chunk(tag, payload):
        return struct.pack(">I",len(payload)) + tag + payload + struct.pack(">I",zlib.crc32(tag+payload))
    rows = b"".join(b"\0"+f[i:i+4*width] for f in frames for i in range(0,len(f),4*width))
    return (b"\x89PNG\r\n\x1a\n" +
            chunk(b"IHDR",struct.pack(">IIBBBBB",width,height*len(frames),8,6,0,0,0)) +
            chunk(b"IDAT",zlib.compress(rows,4)) + chunk(b"IEND",b""))


def capture(handle, role):
    width,height,hx,hy = _geometry(handle)
    times = _animation(role)
    steps = min(len(times), max(1, 65536 // (width*height)))
    frames = _frames(handle,width,height,steps)
    if len(set(frames)) == 1:
        frames = frames[:1]
    image = _png(width,height,frames)
    if len(image)>MAX_BYTES:
        frames=frames[:1]
        image=_png(width,height,frames)
    if len(image)>MAX_BYTES:
        raise ValueError("cursor too large")
    return {"x":hx, "y":hy, "ms":times[:len(frames)], "png":base64.b64encode(image).decode("ascii")}


class CursorCache:
    def __init__(self):
        self.roles = {screen.user32.LoadCursorW(None,id_):role for id_,role in ROLES.items()}
        self.entries = {}
        self.serial = 0

    def get(self, handle):
        now = time.monotonic()
        hit = self.entries.get(handle)
        if hit and now-hit[1]<10:
            return hit[0], None
        try:
            art = capture(handle, self.roles.get(handle))
        except (OSError,ValueError,OverflowError):
            return 0, None
        if hit and hit[2]==art:
            self.entries[handle]=(hit[0],now,art)
            return hit[0], None
        if len(self.entries)>=12:
            self.entries.clear()
        self.serial+=1
        self.entries[handle]=(self.serial,now,art)
        return self.serial, art


class MotionLink:
    """Shape and final positions are reliable. Intermediate positions can skip TCP queues."""
    def __init__(self, peer, active):
        self.sock = None
        self.active = active
        self.key = b""
        self.kind = None
        self.last_tcp = 0.
        if peer:
            try:
                self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self.sock.connect((peer, 17893))
                self.sock.setblocking(False)
            except OSError:
                self.close()

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None

    def update(self, send, current, extended, extra, still, *, sampled_at=None):
        # Date the sample before collecting any new cursor artwork. The
        # receiver rejects duplicate timestamps on the fast path, so the
        # Windows clock must resolve changes closer together than 15.6 ms.
        now = time.perf_counter()
        stamp = int((now if sampled_at is None else sampled_at) * 1000)
        x, y, shape = current
        kind = shape, extra.get("icon")
        changed = kind != self.kind or "art" in extra
        if changed:
            self.kind = kind
            self.key = os.urandom(16) if shape and self.sock else b""
        if self.key and not changed and self.sock is not None:
            try:
                self.sock.send(struct.pack("<4s16sQhh", b"LXC1", self.key, stamp, x, y))
                if not still and self.active() and now - self.last_tcp < 0.10:
                    return
            except OSError:
                self.close()
                self.key = b""
        self.last_tcp = now
        send(*current, extended, tick=stamp, still=still,
             motion=base64.b64encode(self.key).decode("ascii"), **extra)
