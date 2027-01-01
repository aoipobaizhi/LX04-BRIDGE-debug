"""800x480 low-delay video. NVENC for AVC/HEVC, realtime libvpx for VP8."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from fractions import Fraction
import struct
import re
import time
import zlib
import av

from screen_mirror import gdi32 as gdi, user32, letterbox, SRCCOPY, COLORONCOLOR, TARGET_W as W, TARGET_H as H

gdi.CreateDIBSection.argtypes = [w.HDC, c.c_void_p, w.UINT, c.POINTER(c.c_void_p), w.HANDLE, w.DWORD]
gdi.CreateDIBSection.restype = w.HBITMAP
gdi.GdiFlush.argtypes = []
BITRATES = {"流畅":1_000_000, "清晰":1_900_000, "高清":3_000_000, "最高":4_500_000}
FPS = 57


class RawCapture:
    """GDI captures only the selected monitor; the pointer travels independently."""
    def __init__(self):
        self.src = self.dc = self.dib = self.old = None
        self.bits = c.c_void_p()
        self.last = None
        self.last_at = 0.
        self.active_until = 0.
        self.idle = False
        self.box = None
        try:
            self.src = user32.GetDC(None)
            if not self.src:
                raise OSError("GetDC")
            self.dc = gdi.CreateCompatibleDC(self.src)
            header = c.create_string_buffer(struct.pack("<IiiHHIIiiII",40,W,-H,1,32,0,0,0,0,0,0))
            self.dib = gdi.CreateDIBSection(self.src,header,0,c.byref(self.bits),None,0)
            if not self.dc or not self.dib or not self.bits.value:
                raise OSError("CreateDIBSection")
            self.old = gdi.SelectObject(self.dc,self.dib)
            if not self.old:
                raise OSError("SelectObject")
            gdi.SetStretchBltMode(self.dc,COLORONCOLOR)
            self.view = memoryview((c.c_ubyte*(W*H*4)).from_address(self.bits.value)).cast("B")
        except Exception:
            self.close()
            raise

    def grab(self, mon, preset):
        box = letterbox(mon.width,mon.height)
        if self.box != box:
            c.memset(self.bits,0,W*H*4)
            self.box = box
        if (mon.width,mon.height)==(W,H):
            ok = gdi.BitBlt(self.dc,0,0,W,H,self.src,mon.left,mon.top,SRCCOPY)
        else:
            ok = gdi.StretchBlt(self.dc,*box,self.src,mon.left,mon.top,mon.width,mon.height,SRCCOPY)
        if not ok:
            raise OSError("StretchBlt")
        gdi.GdiFlush()
        now = time.perf_counter()
        value = (zlib.crc32(self.view),preset.key)
        # The LX04 decoder retains several frames. Flush the final change at
        # stream rate before slowing down, even if the new desktop is static.
        if value != self.last:
            self.active_until = now + (0.46 if self.last is None else 0.20)
        self.idle = now >= self.active_until + 0.8
        if now >= self.active_until and now - self.last_at < 0.23:
            return None
        self.last, self.last_at = value, now
        frame = av.VideoFrame(W,H,"bgra")
        plane = frame.planes[0]
        if plane.line_size != W*4:
            raise ValueError("Unexpected BGRA stride")
        plane.update(self.view)
        return frame, preset.key

    def close(self):
        if self.dc and self.old:
            gdi.SelectObject(self.dc,self.old)
        if self.dib:
            gdi.DeleteObject(self.dib)
        if self.dc:
            gdi.DeleteDC(self.dc)
        if self.src:
            user32.ReleaseDC(None,self.src)
        self.dc = self.src = self.old = self.dib = None


def strip_avc_padding(data):
    """Strip only a complete terminal filler NAL. Never touch a slice or SEI."""
    start = data.rfind(b"\x00\x00\x01\x0c")
    if start > 0 and re.fullmatch(b"\xff*\x80", data[start+4:]):
        start -= int(data[start-1] == 0)
        if start:
            return data[:start]
    return data


class Encoder:
    def __init__(self, level, video_format=1):
        self.level = level
        self.video_format = video_format
        self.count = 0
        self.last_key = 0.
        names = {1:"h264_nvenc", 2:"hevc_nvenc", 3:"libvpx"}
        codec = av.CodecContext.create(names[video_format],"w")
        codec.width,codec.height = W,H
        codec.time_base = Fraction(1,FPS)
        codec.framerate = Fraction(FPS,1)
        codec.pix_fmt = "yuv420p" if video_format == 3 else "nv12"
        codec.bit_rate = BITRATES.get(level,1_900_000)
        codec.gop_size = FPS
        codec.max_b_frames = 0
        if video_format == 3:
            codec.thread_count = 3
            codec.options = {"deadline":"realtime", "cpu-used":"6", "lag-in-frames":"0",
                             "auto-alt-ref":"0"}
        else:
            opts = {"preset":"p2", "tune":"ull", "rc":"cbr", "zerolatency":"1",
                    "delay":"0", "rc-lookahead":"0", "forced-idr":"1", "refs":"1",
                    "bufsize":str(max(65000,codec.bit_rate*2//FPS)), "no-scenecut":"1"}
            if video_format == 1:
                opts.update(profile="baseline",level="3.1")
            codec.options = opts
        codec.open()
        self.codec = codec

    def encode(self, raw):
        frame = raw.reformat(format=self.codec.pix_fmt)
        frame.pts = self.count
        now = time.perf_counter()
        if now - self.last_key >= 1.2:
            frame.pict_type = av.video.frame.PictureType.I
        packets = self.codec.encode(frame)
        if len(packets) != 1:
            raise ValueError("Encoder buffered video")
        data = bytes(packets[0])
        if packets[0].is_keyframe:
            self.last_key = now
        if self.video_format == 1:
            data = strip_avc_padding(data)
        if self.video_format != 3 and not data.startswith((b"\x00\x00\x00\x01",b"\x00\x00\x01")):
            raise ValueError("Missing Annex B start code")
        if not 5 <= len(data) <= 256*1024:
            raise ValueError("Video frame size out of range")
        self.count += 1
        return data
