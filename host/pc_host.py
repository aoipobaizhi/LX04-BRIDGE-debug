#!/usr/bin/env python3
"""Windows host for LX04: USB ADB tunnel + virtual-mic playback + status."""
from __future__ import annotations

import array
import ctypes
import json
import math
import os
import socket
import subprocess
import sys
import threading
import time
import winreg
from ctypes import wintypes
from pathlib import Path

# A separate per-session owner keeps the display alive when the UI exits.
if __name__ == "__main__" and sys.argv[1:] == ["--display-keeper"]:
    import display_keeper
    raise SystemExit(display_keeper.main())

from qt_ui import HostBridge, QtLoop, Var, apply_fluent_style, assets_dir, bind_qml_assets, qml_dir, register_hud_types


def _host_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


HOST_DIR = _host_dir()
ROUTES_FILE = HOST_DIR / "audio_routes.json"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_NAME = "LX04 PC Bridge"
if not getattr(sys, "frozen", False) and str(HOST_DIR) not in sys.path:
    sys.path.insert(0, str(HOST_DIR))

import adb_usb
import afterburner
import hifi_cable
import hud_preview
import pc_stats
import protocol
import screen_mirror
import startup_task
import toast_mirror
from touch_route import TouchRoute
import vb_cable
import virtual_display
import win_endpoint
import win_mic
import win_volume
import wifi_pair
from audio_out import AudioSink, find_hidden_cable_ks_output
from hw_capture import HardwareMic
from speaker_loopback import SpeakerLoopback

BG = "#0B1220"
PANEL = "#141C2E"
TEXT = "#E8EEF8"
DIM = "#8FA0BE"
GREEN = "#3DDC97"
AMBER = "#FFB020"
RED = "#FF5C7A"
COMBO_FG = "#1A2333"
COMBO_BG = "#F3F6FB"


_user32 = ctypes.windll.user32
_shell32 = ctypes.windll.shell32
_kernel32 = ctypes.windll.kernel32
_LRESULT = ctypes.c_ssize_t
_WNDPROC = ctypes.WINFUNCTYPE(_LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_WM_NULL = 0x0000
_WM_TRAY = 0x8001
_WM_LBUTTONDOWN = 0x0201
_WM_LBUTTONUP = 0x0202
_WM_LBUTTONDBLCLK = 0x0203
_WM_RBUTTONDOWN = 0x0204
_WM_RBUTTONUP = 0x0205
_WM_CONTEXTMENU = 0x007B
_NIN_SELECT = 0x0400
_NIN_KEYSELECT = 0x0401
_NIM_ADD, _NIM_MODIFY, _NIM_DELETE = 0, 1, 2
_NIF_MESSAGE, _NIF_ICON, _NIF_TIP = 1, 2, 4
_IDI_APPLICATION = 32512
_TPM_RIGHTBUTTON = 0x0002
_TPM_BOTTOMALIGN = 0x0020
_TPM_RETURNCMD = 0x0100
_MF_STRING = 0x0000
_WS_POPUP = 0x80000000
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_TOPMOST = 0x00000008
_SW_SHOW = 5
_SW_RESTORE = 9
_GA_ROOT = 2
_ERROR_CLASS_ALREADY_EXISTS = 1410
_TRAY_OPEN, _TRAY_QUIT = 1, 2
_TRAY_CLASS = "LX04BridgeTray"
_HOST_TITLE = "LX04 上位机"
_MUTEX_NAME = "Local\\LX04PCBridgeHost"
_EVENT_NAME = "Local\\LX04PCBridgeActivate"
_ERROR_ALREADY_EXISTS = 183
_WAIT_OBJECT_0 = 0


class _POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class _WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", _WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class _NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]


_kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
_kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_user32.DefWindowProcW.restype = _LRESULT
_user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.RegisterClassW.restype = wintypes.ATOM
_user32.RegisterClassW.argtypes = [ctypes.POINTER(_WNDCLASSW)]
_user32.CreateWindowExW.restype = wintypes.HWND
_user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p,
]
_user32.DestroyWindow.restype = wintypes.BOOL
_user32.DestroyWindow.argtypes = [wintypes.HWND]
_user32.CreatePopupMenu.restype = wintypes.HMENU
_user32.CreatePopupMenu.argtypes = []
_user32.AppendMenuW.restype = wintypes.BOOL
_user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
_user32.TrackPopupMenu.restype = wintypes.UINT
_user32.TrackPopupMenu.argtypes = [
    wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, ctypes.c_void_p,
]
_user32.DestroyMenu.restype = wintypes.BOOL
_user32.DestroyMenu.argtypes = [wintypes.HMENU]
_user32.GetCursorPos.restype = wintypes.BOOL
_user32.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
_user32.SetForegroundWindow.restype = wintypes.BOOL
_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.ShowWindow.restype = wintypes.BOOL
_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetAncestor.restype = wintypes.HWND
_user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
_user32.PostMessageW.restype = wintypes.BOOL
_user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_shell32.ExtractIconExW.restype = wintypes.UINT
_shell32.ExtractIconExW.argtypes = [
    wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.HICON),
    ctypes.POINTER(wintypes.HICON), wintypes.UINT,
]
_shell32.Shell_NotifyIconW.restype = wintypes.BOOL
_shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_NOTIFYICONDATAW)]
_IMAGE_ICON = 1
_LR_LOADFROMFILE = 0x0010
_user32.LoadImageW.restype = wintypes.HANDLE
_user32.LoadImageW.argtypes = [
    wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT
]
_user32.DestroyIcon.restype = wintypes.BOOL
_user32.DestroyIcon.argtypes = [wintypes.HICON]
_user32.RegisterWindowMessageW.restype = wintypes.UINT
_user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
_user32.FindWindowW.restype = wintypes.HWND
_user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
_k32err = ctypes.WinDLL("kernel32", use_last_error=True)
_k32err.CreateMutexW.restype = wintypes.HANDLE
_k32err.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
_k32err.CreateEventW.restype = wintypes.HANDLE
_k32err.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
_k32err.SetEvent.restype = wintypes.BOOL
_k32err.SetEvent.argtypes = [wintypes.HANDLE]
_k32err.ResetEvent.restype = wintypes.BOOL
_k32err.ResetEvent.argtypes = [wintypes.HANDLE]
_k32err.WaitForSingleObject.restype = wintypes.DWORD
_k32err.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_k32err.CloseHandle.restype = wintypes.BOOL
_k32err.CloseHandle.argtypes = [wintypes.HANDLE]

_TRAY_APP = None
_TASKBAR_CREATED = _user32.RegisterWindowMessageW("TaskbarCreated")
_SINGLE_MUTEX = 0
_ACTIVATE_EVENT = 0


def _claim_single_instance(mutex_name: str = _MUTEX_NAME, event_name: str = _EVENT_NAME, *, activate: bool = True) -> bool:
    global _SINGLE_MUTEX, _ACTIVATE_EVENT
    mutex = _k32err.CreateMutexW(None, False, mutex_name)
    already = ctypes.get_last_error() == _ERROR_ALREADY_EXISTS
    event = _k32err.CreateEventW(None, True, False, event_name)
    if already:
        if event:
            if activate:
                _k32err.SetEvent(event)
            _k32err.CloseHandle(event)
        if mutex:
            _k32err.CloseHandle(mutex)
        return False
    _SINGLE_MUTEX = int(mutex or 0)
    _ACTIVATE_EVENT = int(event or 0)
    return True


def _release_single_instance() -> None:
    global _SINGLE_MUTEX, _ACTIVATE_EVENT
    for handle in (_SINGLE_MUTEX, _ACTIVATE_EVENT):
        if handle:
            _k32err.CloseHandle(handle)
    _SINGLE_MUTEX = 0
    _ACTIVATE_EVENT = 0


def _activate_running_host() -> None:
    hwnd = _user32.FindWindowW(None, _HOST_TITLE)
    if hwnd:
        _user32.ShowWindow(hwnd, _SW_RESTORE)
        _user32.SetForegroundWindow(hwnd)


def _poll_activate_event() -> bool:
    ev = _ACTIVATE_EVENT
    if ev and _k32err.WaitForSingleObject(ev, 0) == _WAIT_OBJECT_0:
        _k32err.ResetEvent(ev)
        return True
    return False


def _tray_kind(ev: int) -> str:
    if ev in (_WM_CONTEXTMENU, _WM_RBUTTONUP, _WM_RBUTTONDOWN):
        return "menu"
    if ev in (_NIN_SELECT, _NIN_KEYSELECT, _WM_LBUTTONDOWN, _WM_LBUTTONUP, _WM_LBUTTONDBLCLK):
        return "open"
    return ""


def _show_host_window(window) -> None:
    if window is None:
        return
    window.show()
    window.raise_()
    try:
        window.requestActivate()
    except Exception:
        pass
    try:
        hwnd = int(window.winId())
    except Exception:
        hwnd = 0
    if hwnd:
        _user32.ShowWindow(hwnd, _SW_RESTORE)
        _user32.SetForegroundWindow(hwnd)


def _tray_class_proc(hwnd, msg, wparam, lparam):
    app = _TRAY_APP
    if app is not None:
        handled = app._tray_on_msg(hwnd, msg, wparam, lparam)
        if handled is not None:
            return handled
    return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)


_TRAY_CLASS_PROC = _WNDPROC(_tray_class_proc)


def _enable_dpi() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            _user32.SetProcessDPIAware()
        except Exception:
            pass


def _ui_metrics(sw: int, sh: int, dpi: float) -> dict[str, float | int]:
    """Window and type scale from screen size + DPI. Design box is 920x640 at 96 DPI."""
    dpi_scale = max(0.85, min(2.0, float(dpi) / 96.0))
    size_scale = min(1.0, sw / 1280.0, sh / 800.0)
    scale = max(0.8, min(2.0, dpi_scale * max(0.85, size_scale)))
    font = max(9, min(16, round(10 * scale)))
    pad = max(8, min(28, round(16 * scale)))
    meter = max(14, min(32, round(22 * scale)))
    w = min(int(920 * scale), max(480, int(sw * 0.92)))
    h = min(int(640 * scale), max(360, int(sh * 0.88)))
    w = max(w, min(560, max(320, sw - 32)))
    h = max(h, min(420, max(280, sh - 64)))
    return {"scale": scale, "font": font, "pad": pad, "meter": meter, "w": w, "h": h}


class BridgeClient:
    VIDEO_TIMEOUT = 2.0

    def __init__(self, on_event) -> None:
        self.on_event = on_event
        self.sock: socket.socket | None = None
        self.video_sock: socket.socket | None = None
        self.toast_sock: socket.socket | None = None
        self.alive = False
        self.seq = 0
        self.hello: dict = {}
        self.status: dict = {}
        self.frames = 0
        self._thread: threading.Thread | None = None
        self._video_thread: threading.Thread | None = None
        self._toast_thread: threading.Thread | None = None
        self._send_lock = threading.Lock()
        self._video_lock = threading.Lock()
        self._video_state = threading.Lock()
        self._video_wait_since = None
        self._video_last_seq = None
        self._toast_lock = threading.Lock()
        self._seq_lock = threading.Lock()
        self.generation = 0

    def connect(self, host: str, port: int) -> None:
        self.generation += 1
        gen = self.generation
        self.close()
        sock = socket.create_connection((host, port), timeout=5)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 64 * 1024)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 64 * 1024)
        except OSError:
            pass
        sock.settimeout(8)
        self.sock = sock
        self.alive = True
        self.hello = {}
        self.status = {}
        self.seq = 0
        self._thread = threading.Thread(target=self._loop, args=(gen,), daemon=True)
        self._thread.start()

    def connect_video(self, host: str, port: int) -> None:
        self.close_video()
        self._attach_video(socket.create_connection((host, port), timeout=5))

    def _attach_video(self, sock: socket.socket) -> None:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 64 * 1024)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 * 1024)
        except OSError:
            pass
        # No traffic in status mode is normal. A blocked write or an active
        # stream without ACKs must not keep a broken video socket alive forever.
        sock.settimeout(self.VIDEO_TIMEOUT)
        with self._video_state:
            self._video_wait_since = self._video_last_seq = None
            self.video_sock = sock
        self._video_thread = threading.Thread(target=self._video_loop, args=(sock,), daemon=True, name="lx04-video-ack")
        self._video_thread.start()

    def connect_toast(self, host: str, port: int) -> bool:
        self.close_toast()
        try:
            sock = socket.create_connection((host, port), timeout=5)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 8 * 1024)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 * 1024)
            except OSError:
                pass
            sock.settimeout(None)
        except OSError:
            return False
        self.toast_sock = sock
        self._toast_thread = threading.Thread(target=self._toast_loop, args=(sock,), daemon=True, name="lx04-toast-ch")
        self._toast_thread.start()
        return True

    def close_toast(self) -> None:
        sock = self.toast_sock
        self.toast_sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def close_video(self, expected=None) -> None:
        with self._video_state:
            sock = self.video_sock
            if expected is not None and expected is not sock:
                return
            self.video_sock = None
            self._video_wait_since = self._video_last_seq = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    def close(self) -> None:
        self.alive = False
        self.close_video()
        self.close_toast()
        sock = self.sock
        self.sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def send_control(self, cmd: str, **fields) -> None:
        payload = {"cmd": cmd}
        payload.update(fields)
        data = protocol.encode_json(protocol.CONTROL, payload, seq=self._next_seq())
        # Tk thread must not wait on USB sendall (socket timeout is 8s).
        if threading.current_thread() is threading.main_thread():
            threading.Thread(target=self._send, args=(data,), daemon=True, name="lx04-ctrl").start()
            return
        self._send(data)

    def send_toast(self, cmd: str, **fields) -> None:
        payload = {"cmd": cmd}
        payload.update(fields)
        data = protocol.encode_json(protocol.CONTROL, payload, seq=self._next_seq())
        sock = self.toast_sock
        if sock is not None:
            try:
                with self._toast_lock:
                    if self.toast_sock is not sock:
                        raise OSError("toast socket replaced")
                    sock.sendall(data)
                return
            except OSError:
                self.close_toast()
        self._send(data)

    def toast_channel(self) -> str:
        return "17892" if self.toast_sock is not None else "17890"

    def send_file(self, jpeg: bytes, slot: int, *, generation: int) -> bool:
        if not jpeg or len(jpeg) > protocol.MAX_PAYLOAD or not 0 <= slot < 3:
            return False
        packet = protocol.encode(protocol.FILE, jpeg, flags=slot, seq=self._next_seq())
        return self._send(packet, generation=generation)

    def send_hud_bg(self, op: str, value: int, *, generation: int) -> bool:
        if op == "select" and -1 <= value < 3:
            command = {"cmd": "hud_bg", "op": "select", "slot": value}
        elif op == "alpha" and 20 <= value <= 100:
            command = {"cmd": "hud_opacity", "alpha": value}
        else:
            return False
        packet = protocol.encode_json(protocol.CONTROL, command, seq=self._next_seq())
        return self._send(packet, generation=generation)

    def send_play(self, pcm: bytes, muted: bool = False) -> None:
        flags = protocol.FLAG_MUTED if muted else 0
        self._send(protocol.encode(protocol.PLAY, pcm or b"", flags=flags, seq=self._next_seq()))

    def send_video(self, jpeg: bytes, seq: int, video_format=0) -> bool:
        if not jpeg or len(jpeg) > protocol.MAX_PAYLOAD:
            return False
        sock = self.video_sock
        if sock is None:
            return False
        try:
            with self._video_lock:
                with self._video_state:
                    if self.video_sock is not sock:
                        return False
                    now = time.monotonic()
                    if self._video_wait_since is None:
                        self._video_wait_since = now
                    elif now - self._video_wait_since >= self.VIDEO_TIMEOUT:
                        raise TimeoutError("视频回执超时")
                    self._video_last_seq = seq
                sock.sendall(protocol.encode(protocol.VIDEO, jpeg, flags=int(video_format), seq=seq))
                return True
        except OSError:
            self.close_video(sock)
            return False

    def _video_loop(self, sock: socket.socket) -> None:
        try:
            while self.alive and sock is self.video_sock:
                header = _read_exact_idle(sock, protocol.HEADER.size, max_idle=self.VIDEO_TIMEOUT)
                if header is None:
                    with self._video_state:
                        since = self._video_wait_since
                    if since is not None and time.monotonic() - since >= self.VIDEO_TIMEOUT:
                        break
                    continue
                decoded = protocol.try_decode_header(header)
                if decoded is None:
                    break
                msg_type, _flags, seq, _timestamp_ms, length = decoded
                if length:
                    _read_exact(sock, length)
                if msg_type == protocol.VIDEO_ACK and self.video_sock is sock:
                    with self._video_state:
                        if self.video_sock is not sock:
                            break
                        if seq == self._video_last_seq:
                            self._video_wait_since = None
                        elif self._video_wait_since is not None:
                            self._video_wait_since = time.monotonic()
                    self.on_event("video_ack", seq)
        except Exception:
            pass
        finally:
            self.close_video(sock)

    def _toast_loop(self, sock: socket.socket) -> None:
        try:
            while self.alive and sock is self.toast_sock:
                header = _read_exact(sock, protocol.HEADER.size)
                decoded = protocol.try_decode_header(header)
                if decoded is None:
                    break
                msg_type, _flags, _seq, _timestamp_ms, length = decoded
                payload = _read_exact(sock, length) if length else b""
                if msg_type == protocol.EVENT:
                    try:
                        self.on_event("event", json.loads(payload.decode("utf-8")) if payload else {})
                    except Exception:
                        pass
        except Exception:
            pass
        if sock is self.toast_sock:
            self.close_toast()

    def _next_seq(self) -> int:
        with self._seq_lock:
            self.seq = (self.seq + 1) & 0xFFFF
            return self.seq

    def _send(self, data: bytes, *, generation: int | None = None) -> bool:
        with self._send_lock:
            sock = self.sock
            if sock is None or (generation is not None and
                                (generation != self.generation or not self.alive)):
                return False
            try:
                sock.sendall(data)
                return sock is self.sock
            except OSError:
                # 这里不能把 alive 置 False：失败的可能已经是上一代的 socket，
                # 置 False 会顺手把刚建好的新连接一起判死（表现为"连上就断"）。
                # 真的断了，读循环会自己发现并走 disconnected 流程。
                return False

    # 读到超时不一定代表掉线：音箱空闲时本来就不发帧，而 PING 以前只在
    # "读到一帧之后"才发，所以空闲 8 秒必掉线。改成超时就发 PING（音箱会回 PONG），
    # 连续多次都没有任何回包才判定掉线。
    IDLE_READ_TIMEOUT = 2.0
    MAX_IDLE_TIMEOUTS = 15          # 2s × 15 = 30 秒毫无响应才判掉线

    def _loop(self, gen: int) -> None:
        sock = self.sock
        if sock is None:
            return
        last_ping = time.monotonic()
        idle = 0
        try:
            sock.settimeout(self.IDLE_READ_TIMEOUT)
        except OSError:
            pass
        try:
            while self.alive and sock is self.sock:
                header = _read_exact_idle(sock, protocol.HEADER.size)
                if header is None:
                    idle += 1
                    if idle > self.MAX_IDLE_TIMEOUTS:
                        raise ConnectionError("音箱超过 30 秒无响应")
                    now = time.monotonic()
                    if now - last_ping > 2:
                        last_ping = now
                        self._send(protocol.encode(protocol.PING, seq=self._next_seq()))
                    continue
                idle = 0
                decoded = protocol.try_decode_header(header)
                if decoded is None:
                    raise ConnectionError("bad frame")
                msg_type, flags, seq, timestamp_ms, length = decoded
                payload = b""
                if length:
                    buf = bytearray()
                    while len(buf) < length:
                        piece = _read_exact_idle(sock, length - len(buf))
                        if piece is None:
                            idle += 1
                            if idle > self.MAX_IDLE_TIMEOUTS:
                                raise ConnectionError("帧未收完且音箱无响应")
                            continue
                        buf.extend(piece)
                    payload = bytes(buf)
                frame = protocol.Frame(msg_type, flags, seq, timestamp_ms, payload)
                if gen != self.generation or sock is not self.sock:
                    break
                self._handle(frame, gen)
                now = time.monotonic()
                if now - last_ping > 2:
                    last_ping = now
                    self._send(protocol.encode(protocol.PING, seq=self._next_seq()))
        except Exception as exc:
            if self.alive and gen == self.generation:
                self.on_event("error", str(exc))
        finally:
            # 只有"当前这一代"才有资格宣告断开：旧连接线程的 finally 以前会把
            # 全局 alive 置 False，把刚建立的新连接一起打死（连上就断的元凶）。
            if gen == self.generation:
                self.alive = False
                self.on_event("disconnected", "")

    def _handle(self, frame: protocol.Frame, generation=None) -> None:
        if frame.type == protocol.HELLO:
            self.hello = frame.json()
            self._send(protocol.encode_json(
                protocol.HELLO_ACK,
                {"name": socket.gethostname(), "pc": socket.gethostname()},
                seq=self._next_seq(),
            ))
            self.on_event("hello", self.hello)
        elif frame.type == protocol.AUDIO:
            self.frames += 1
            self.on_event("audio", frame)
        elif frame.type == protocol.STATUS:
            self.status = frame.json()
            self.on_event("status", self.status)
        elif frame.type == protocol.EVENT:
            try:
                event = frame.json()
                if isinstance(event, dict) and event.get("cmd") == "desktop_touch":
                    if generation == self.generation:
                        self.on_event("desktop_touch", (generation, event))
                else:
                    self.on_event("event", event)
            except Exception:
                pass
        elif frame.type == protocol.PING:
            self._send(protocol.encode(protocol.PONG, seq=self._next_seq()))


def _read_exact(sock: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        piece = sock.recv(size - len(chunks))
        if not piece:
            raise ConnectionError("USB 连接已断开")
        chunks.extend(piece)
    return bytes(chunks)


def _read_exact_idle(sock: socket.socket, size: int, max_idle: float = 30.0) -> bytes | None:
    """像 _read_exact，但读超时不丢已经读到的字节。

    一个字节都没读到就返回 None（调用方决定发心跳还是判掉线）；
    半包保留进度，但连续 max_idle 秒没有新字节就断开，避免无限等待。
    """
    chunks = bytearray()
    last_received = time.monotonic()
    while len(chunks) < size:
        try:
            piece = sock.recv(size - len(chunks))
        except socket.timeout:
            if not chunks:
                return None
            if time.monotonic() - last_received >= max_idle:
                raise ConnectionError("帧未收完且音箱超过 30 秒无响应")
            continue
        if not piece:
            raise ConnectionError("USB 连接已断开")
        chunks.extend(piece)
        last_received = time.monotonic()
    return bytes(chunks)


class ChoiceDrop:
    """Label list pushed to the QML ComboBox."""

    def __init__(self, kind: str, bridge: HostBridge) -> None:
        self.kind = kind
        self.bridge = bridge
        self.labels: list[str] = []

    def set_labels(self, labels: list[str]) -> None:
        self.labels = list(labels)
        self.bridge.set_labels(self.kind, self.labels)


def _read_plug() -> dict:
    """Read only the public meter snapshot. Account data stays in the helper."""
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return {}
    try:
        with (Path(base) / "LX04-Bridge" / "plug" / "reading.json").open("rb") as f:
            data = f.read(8193)
        value = json.loads(data.decode("utf-8-sig")) if len(data) <= 8192 else None
    except (OSError, ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) and value.get("enabled") is True else {}


def _plug_fields(reading: dict) -> dict:
    if not reading:
        return {}
    fields = {"plugEnabled": True}
    now = time.time()
    sampled = reading.get("sampled")
    if type(sampled) not in (int, float) or not 0 < sampled <= now:
        return fields
    watts = reading.get("watts")
    age = now - sampled
    if age < 30 and type(watts) in (int, float) and 0 <= watts <= 10000:
        fields.update(plugW=watts, plugAge=int(age))
    today = reading.get("today")
    if (reading.get("today_date") == time.strftime("%Y-%m-%d", time.localtime(now))
            and type(today) in (int, float) and 0 <= today <= 240):
        fields["plugToday"] = today
    return fields


class HostApp:
    def __init__(self, root: QtLoop, bridge: HostBridge) -> None:
        self.root = root
        self.bridge = bridge
        self.client = BridgeClient(self._on_bridge_event)
        self.sink = AudioSink()
        self.hw = HardwareMic()
        self.loopback = SpeakerLoopback()
        self.adb = adb_usb.find_adb()
        self.devices: list[str] = []
        self.connected = False
        self._session = False
        self._reviving = False
        self._serial = ""
        self._gain_sent_at = 0.0
        self._prev_render: tuple[str, str] | None = None
        self.play_peak = 0.0
        self.mic_enabled = Var(True)
        self.spk_enabled = Var(False)
        self._audio_controls_rev = 0
        self.set_default_spk = Var(True)
        self.volume_sync = Var(False)
        self.pc_stats_enabled = Var(True)
        self._plug = {}
        self.upside_down = Var(False)
        self.sys_rotation = Var(0)
        self.ui_hidden = Var(False)
        self.light_theme = Var(False)
        self.toast_mirror = Var(False)
        self.xiaoai_yield = Var(False)
        self._xiaoai_held = False
        self._xiaoai_idle = False
        self._apk_mic = False
        self._yield_gate = win_endpoint.CaptureYield(idle_needed=3)
        self._xiaoai_watch_stop = threading.Event()
        self._xiaoai_watch_thread = None
        self._login_busy = False
        self.minimize_to_tray = Var(False)
        self.disk_var = Var("")
        # 监视页磁盘卡片可同时显示最多 4 个盘的占用率；多盘时只出数字、不出折线。
        self.disk_multi = Var(False)
        self.extra_disks = Var([])
        self._disk_letters: list[str] = []
        self.monitor_var = Var("")
        self.quality_var = Var(screen_mirror.DEFAULT_QUALITY)
        self.video_mode = "auto"
        self._saved_disk = ""
        self._saved_monitor = ""
        self._monitors: list[screen_mirror.Monitor] = []
        self.mirror = screen_mirror.ScreenSender(self._send_mirror_frame)
        self._touch = TouchRoute(self)
        self._mirror_wanted = False
        self._viewing_desktop = False
        self._desktop = None
        self.desktop_options = {}
        self._desktop_saved = ("", "")
        self._desktop_change = 0
        self._desktop_restoring = False
        self._desktop_retry_at = 0.0
        self._desktop_attempt = 0
        self._desktop_close_id = self._desktop_retry_id = 0
        self._desktop_peer = None
        self._desktop_sync_at = 0.0
        self._desktop_poll = 0.0
        self._desktop_reading = False
        self.desktop_error = ""
        self._video_retry_at = 0.0
        self._video_opening = False
        self._mirror_logged = False
        self.toast = toast_mirror.ToastSender(self._on_toast_change, self._on_toast_log)
        self._toast_logged = False
        self._toast_sync_after = None
        self.inject_var = Var("")
        self.spk_dev_var = Var("")
        self.device_var = Var("正在扫描…")
        self.transport = Var("usb")
        self.wifi_ip = Var("")
        self.wifi_code = Var("")
        self.wifi_token = Var("")
        self._wifi_devices: list[wifi_pair.Device] = []
        self._wifi_pairing_seen = False
        self._wifi_auth_wait: threading.Event | None = None
        self._wifi_auth_result: dict = {}
        self.mic_var = Var("尚未识别")
        self.gain_var = Var(100)
        self.gain_label_var = Var("100%  ·  0.0 dB")
        self.device_drop = ChoiceDrop("device", bridge)
        self.inject_drop = ChoiceDrop("inject", bridge)
        self.spk_drop = ChoiceDrop("spk", bridge)
        self.disk_drop = ChoiceDrop("disk", bridge)
        self.monitor_drop = ChoiceDrop("monitor", bridge)
        self.quality_drop = ChoiceDrop("quality", bridge)
        self.quality_drop.set_labels(list(screen_mirror.QUALITY_KEYS))
        self._inject_devices: list[tuple[str, str | int, str]] = []
        self._spk_devices: list[tuple[str, str]] = []
        self._routes_ready = False
        self._spk_volume = None
        self._pc_volume = None
        self._pc_muted = False
        self._vol_ignore_pc_until = 0.0
        self._vol_ignore_spk_until = 0.0
        self._stats_ticks = 0
        self._vol_ticks = 0
        self._stats_logged = False
        self._stats_busy = False
        self._stats_revision = 0
        self._refreshing = False
        self._connecting = False
        self._disconnecting = False
        self._connect_cancelled = False
        self._connect_abort = threading.Event()
        self._last_stats: dict = {}
        self._last_stats_at = 0.0
        self._last_stats_generation = -1
        self._hud_need_reconcile = False
        self._hud_from_apk = False
        self._hud_pending = None
        self._hud_latest = 0
        self._hud_wait_light = self._hud_wait_hidden = None
        self._hud_bg = {"sel": -1, "used": [False, False, False], "alpha": 100}
        self._hud_bg_generation = -1
        self._hud_bg_pending = None
        self._hud_bg_note = ""
        self._hud_tk = None
        self._route_lock = threading.Lock()
        self._route_gen = {"mic": 0, "speaker": 0}
        self._cable_key = None
        self._closing = False
        self._stop_lock = threading.Lock()
        self._tray_hwnd = 0
        self._tray_icon = 0
        self._tray_icon_owned = False
        self._tray_shown = False
        self._tray_restore_after = None
        self._tray_menu_open = False
        self._tray_ignore_open_until = 0.0
        self._tray_last_kind = ""
        self._tray_last_at = 0.0
        self._tray_ping_at = 0.0
        self._host_hwnd = 0
        self._usb_link = None
        threading.Thread(target=pc_stats.snapshot, daemon=True).start()
        self._load_route_vars()

    def _boot_ui(self) -> None:
        self._log("adb: " + (self.adb or "未找到内置 adb"))
        if not self.sink.available():
            self._log("音频库未安装：在 host 目录执行  pip install -r requirements.txt")
        # 列表由后台线程填充（见 refresh_devices），先把界面交还给用户。
        self._routes_ready = True
        try:
            if virtual_display.retained():
                self._open_desktop()
        except (OSError, RuntimeError, ValueError) as exc:
            self._log(f"检查保留的扩展屏失败: {exc}")
        self._boot()
        self._poll_plug()
        if self._plug:
            self._launch_plug(setup=False)

    def _launch_plug(self, setup: bool) -> None:
        if getattr(sys, "frozen", False):
            program = HOST_DIR / "LX04-Plug" / "LX04-Plug.exe"
            command = [str(program)]
        else:
            program = HOST_DIR / "plug" / "plug_main.py"
            command = [sys.executable, str(program)]
        command += ["--setup" if setup else "--background", "--parent", str(os.getpid())]
        try:
            if not program.is_file():
                raise FileNotFoundError
            subprocess.Popen(command, cwd=str(program.parent), creationflags=subprocess.CREATE_NO_WINDOW,
                             env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"),
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            message = "无法启动米家插座助手，请检查 LX04-Plug 文件夹是否完整。"
            self._log(message)
            if setup:
                self.bridge.showerror(message)

    def _poll_plug(self) -> None:
        if self._closing:
            return
        self._plug = _read_plug()
        status = self._plug.get("status")
        self.bridge.set_plug(_plug_fields(self._plug), status[:48] if isinstance(status, str) else "")
        self.root.after(1000, self._poll_plug)

    def _ui(self, fn) -> None:
        try:
            if threading.current_thread() is threading.main_thread():
                fn()
                return
            self.root.after(0, fn)
        except Exception:
            pass

    def _after_paint(self, fn) -> None:
        self.root.after_idle(fn)

    def _spawn_route(self, fn, *, route="mic") -> None:
        # A subsequent speaker change must not discard a queued mic stop.
        gen = self._route_gen[route] = self._route_gen[route] + 1
        generation = self.client.generation

        def work() -> None:
            import comtypes

            comtypes.CoInitialize()
            try:
                with self._route_lock:
                    if (gen != self._route_gen[route] or self._closing or not self.connected
                            or self.client.generation != generation):
                        return
                    try:
                        fn()
                    except Exception as exc:
                        self._log("切换通路失败: " + str(exc))
            finally:
                try:
                    comtypes.CoUninitialize()
                except Exception:
                    pass

        threading.Thread(target=work, daemon=True, name="lx04-route").start()

    def _selected_inject(self) -> tuple[str, str | int, str] | None:
        label = self.inject_var.get()
        for item in self._inject_devices:
            if item[2] == label:
                return item
        if self._inject_devices:
            return self._inject_devices[0]
        return None

    def _selected_speaker(self) -> tuple[str, str] | None:
        label = self.spk_dev_var.get()
        for device_id, name in self._spk_devices:
            if name == label:
                return device_id, name
        if self._spk_devices:
            return self._spk_devices[0]
        return None

    def _load_route_vars(self) -> None:
        try:
            data = json.loads(ROUTES_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        self.mic_enabled.set(bool(data.get("mic_enabled", True)))
        self.spk_enabled.set(bool(data.get("spk_enabled", False)))
        self.set_default_spk.set(bool(data.get("set_default_spk", True)))
        self.volume_sync.set(bool(data.get("volume_sync", False)))
        extra = data.get("extra_disks")
        if isinstance(extra, list):
            self.extra_disks.set([str(x) for x in extra[:3]])
        self.pc_stats_enabled.set(bool(data.get("pc_stats", True)))
        self.upside_down.set(bool(data.get("upside_down", False)))
        self.sys_rotation.set(adb_usb.clamp_rotation(data.get("sys_rotation", 0)))
        self.ui_hidden.set(bool(data.get("ui_hidden", False)))
        self.light_theme.set(bool(data.get("light_theme", False)))
        # Card metrics are authoritative. Older routes saved a separate flag.
        state = hud_preview.live_state(bool(self.light_theme.get()))
        self._disk_card_available, multi = hud_preview.disk_card_flags(state)
        self._disk_rows_needed = any("disks" in hud_preview.display_sub_metrics(c) for c in state["cards"])
        self.disk_multi.set(multi)
        self.toast_mirror.set(bool(data.get("toast_mirror", False)))
        self.xiaoai_yield.set(bool(data.get("xiaoai_yield", False)))
        self.minimize_to_tray.set(bool(data.get("minimize_to_tray", False)))
        self.transport.set(str(data.get("transport") or "usb")
                           if str(data.get("transport") or "usb") in ("usb", "wifiadb", "wifi")
                           else "usb")
        self.wifi_ip.set(str(data.get("wifi_ip") or ""))
        self.wifi_token.set(str(data.get("wifi_token") or ""))
        self._saved_inject = str(data.get("inject") or "")
        self._saved_spk = str(data.get("speaker") or "")
        self._saved_disk = str(data.get("pc_disk") or "")
        self._saved_monitor = str(data.get("pc_monitor") or "")
        self._desktop_saved = (str(data.get("desktop_size") or ""), str(data.get("desktop_scale") or ""))
        self.quality_var.set(screen_mirror.pick_quality(str(data.get("mirror_quality") or "")).key)
        mode = data.get("video_mode")
        self.video_mode = mode if mode in screen_mirror.VIDEO_MODES else (
            "auto" if data.get("prefer_avc", True) else "jpeg")
        self.mirror.set_quality(self.quality_var.get())

    def _boot(self) -> None:
        self._startup_pending = True
        self._hide_to_tray()
        # 启动扫描（隐藏端点 + adb 设备 + 音频端点 + 磁盘 + 显示器）统一走
        # refresh_devices 的后台线程；以前这里在 GUI 线程上重扫一遍，冷启动会
        # 白卡 1.7 秒，而 _boot_scan 又把同样的事做第二次。
        self.refresh_devices()

    def _save_routes(self) -> None:
        payload = {
            "mic_enabled": bool(self.mic_enabled.get()),
            "spk_enabled": bool(self.spk_enabled.get()),
            "set_default_spk": bool(self.set_default_spk.get()),
            "volume_sync": bool(self.volume_sync.get()),
            "disk_multi": bool(self.disk_multi.get()),
            "extra_disks": [str(x) for x in (self.extra_disks.get() or [])],
            "pc_stats": bool(self.pc_stats_enabled.get()),
            "upside_down": bool(self.upside_down.get()),
            "sys_rotation": adb_usb.clamp_rotation(self.sys_rotation.get()),
            "ui_hidden": bool(self.ui_hidden.get()),
            "light_theme": bool(self.light_theme.get()),
            "toast_mirror": bool(self.toast_mirror.get()),
            "xiaoai_yield": bool(self.xiaoai_yield.get()),
            "minimize_to_tray": bool(self.minimize_to_tray.get()),
            "transport": self.transport.get(),
            "wifi_ip": str(self.wifi_ip.get() or ""),
            "wifi_token": str(self.wifi_token.get() or ""),
            "pc_disk": self._selected_disk(),
            "pc_monitor": self._selected_monitor_key(),
            "mirror_quality": self.quality_var.get(),
            "prefer_avc": self.video_mode != "jpeg",
            "video_mode": self.video_mode,
            "desktop_size": self._desktop_saved[0],
            "desktop_scale": self._desktop_saved[1],
            "inject": self.inject_var.get(),
            "speaker": self.spk_dev_var.get(),
        }
        try:
            ROUTES_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def refresh_audio_devices(self, log: bool = True, tidy: bool = True) -> None:
        """刷新音频设备列表。

        枚举端点要过 COM + PortAudio，本机实测约 4.9 秒；放在 GUI 线程里就是
        "点一下按钮，窗口卡住四五秒"。统一改成后台线程收集、回主线程填界面。
        """
        self._run_in_worker(
            "lx04-audio-scan",
            lambda: self._gather_audio_devices(tidy),
            lambda data: self._apply_audio_devices(data, log),
        )

    def _run_in_worker(self, name: str, work, done) -> None:
        """在后台线程执行 work()，再回到 GUI 线程执行 done(result)。"""
        def runner() -> None:
            import comtypes

            comtypes.CoInitialize()
            try:
                result = work()
            except Exception as exc:
                self._ui(lambda e=exc, n=name: self._log(f"{n} 失败: {e}"))
                return
            finally:
                try:
                    comtypes.CoUninitialize()
                except Exception:
                    pass
            self._ui(lambda: done(result))

        threading.Thread(target=runner, daemon=True, name=name).start()

    def _gather_audio_devices(self, tidy: bool) -> dict:
        """只做枚举，不碰任何界面对象（可在任意线程调用）。"""
        data: dict = {"hidden": [], "inject": [], "spk": [], "vb": False, "hifi": False}
        if tidy:
            try:
                data["hidden"] = win_endpoint.tidy_cable_endpoints()
            except Exception:
                pass
        ks = None
        cable = None
        try:
            ks = find_hidden_cable_ks_output()
            cable = win_endpoint.find_cable_render()
        except Exception:
            pass
        inject_items: list[tuple[str, str | int, str]] = []
        other_sd: list[tuple[str, str | int, str]] = []
        try:
            for index, name in self.sink.list_playback_devices():
                item = ("sd", index, name)
                if win_endpoint.is_cable_render(name):
                    inject_items.append(item)
                else:
                    other_sd.append(item)
        except Exception:
            pass
        if ks is not None:
            label = (cable.FriendlyName if cable is not None else "CABLE Input") + "  [隐藏]"
            inject_items.append(("hidden", ks[0], label))
        inject_items.extend(other_sd)
        data["inject"] = inject_items
        try:
            data["spk"] = win_endpoint.list_render_endpoints()
        except Exception:
            data["spk"] = []
        try:
            data["vb"] = bool(vb_cable.present())
            data["hifi"] = bool(hifi_cable.present())
        except Exception:
            pass
        return data

    def _apply_audio_devices(self, data: dict, log: bool) -> None:
        """把枚举结果填进界面（必须在 GUI 线程调用）。"""
        hidden = data.get("hidden") or []
        if log and hidden:
            self._log("已从系统播放列表隐藏：" + "、".join(hidden))
        inject_items = data.get("inject") or []
        self._inject_devices = list(inject_items)
        inject_labels = [label for _kind, _handle, label in inject_items]
        self.inject_drop.set_labels(inject_labels)
        previous_inject = self.inject_var.get() or getattr(self, "_saved_inject", "")
        chosen = _pick_label(inject_labels, previous_inject,
                             inject_labels[0] if inject_labels else None)
        if chosen:
            self.inject_var.set(chosen)
        self._spk_devices = list(data.get("spk") or [])
        spk_labels = [name for _device_id, name in self._spk_devices]
        self.spk_drop.set_labels(spk_labels)
        hifi = next((name for _device_id, name in self._spk_devices
                     if hifi_cable.is_hifi_render(name)), None)
        previous_spk = self.spk_dev_var.get() or getattr(self, "_saved_spk", "")
        chosen_spk = _pick_label(spk_labels, previous_spk, hifi)
        if chosen_spk:
            self.spk_dev_var.set(chosen_spk)
        if log:
            if data.get("vb"):
                self._log("麦克风建议：隐藏的 CABLE Input，微信选 CABLE Output。")
            if data.get("hifi"):
                self._log("扬声器建议：Hi-Fi Cable Input。")

    def _on_xiaoai_yield_change(self) -> None:
        if not self._routes_ready:
            return
        self._after_paint(self._xiaoai_yield_job)

    def _xiaoai_yield_job(self) -> None:
        self._save_routes()
        if not self.connected or not self.mic_enabled.get():
            return
        self._spawn_route(lambda: self._apply_mic_route())

    def _on_mic_route_change(self) -> None:
        if not self._routes_ready:
            return
        self._after_paint(self._mic_route_job)

    def _push_audio_controls(self) -> None:
        """Publish the selected controls without changing capture, playback or mute."""
        if not self.connected:
            return
        mask = (1 if self.mic_enabled.get() else 0) | (2 if self.spk_enabled.get() else 0)
        # GUI sends are asynchronous. A late earlier click must not replace the latest one.
        self._audio_controls_rev += 1
        self.client.send_control("audio_controls", mask=mask, rev=self._audio_controls_rev)

    def _mic_route_job(self) -> None:
        self._save_routes()
        if not self.connected:
            return
        self._push_audio_controls()
        on = bool(self.mic_enabled.get())
        inject = self._selected_inject()
        self._spawn_route(lambda: self._apply_mic_route(on=on, inject=inject))

    def _on_spk_route_change(self) -> None:
        if not self._routes_ready:
            return
        self._after_paint(self._spk_route_job)

    def _spk_route_job(self) -> None:
        self._save_routes()
        if not self.connected:
            return
        self._push_audio_controls()
        on = bool(self.spk_enabled.get())
        set_default = bool(self.set_default_spk.get())
        mic_on = bool(self.mic_enabled.get())
        speaker = self._selected_speaker()
        inject = self._selected_inject()
        self._spawn_route(
            lambda: self._apply_speaker_route(
                on=on,
                speaker=speaker,
                set_default=set_default,
                inject=inject,
                mic_on=mic_on,
            ),
            route="speaker",
        )

    def _on_upside_down_change(self) -> None:
        if not self._routes_ready:
            return
        self._after_paint(self._upside_down_job)

    def _upside_down_job(self) -> None:
        self._save_routes()
        self._push_upside_down()
        if self.connected:
            self._log("音箱屏幕: " + ("吊装倒转" if self.upside_down.get() else "正向"))

    def _push_upside_down(self) -> None:
        if not self.connected:
            return
        self.client.send_control("upside_down", on=bool(self.upside_down.get()))

    def _on_sys_rotation_change(self) -> None:
        if not self._routes_ready:
            return
        self._after_paint(self._sys_rotation_job)

    def _sys_rotation_job(self) -> None:
        self._save_routes()
        rot = adb_usb.clamp_rotation(self.sys_rotation.get())
        self._push_sys_rotation()
        if self.connected:
            self._log("系统旋转: " + adb_usb.rotation_label(rot))

    def _push_sys_rotation(self) -> None:
        rot = adb_usb.clamp_rotation(self.sys_rotation.get())
        target = self._adb_target()
        if target:
            # adb 调用最坏会卡到超时（8 秒），不能放在 GUI 线程上。
            def write_rotation() -> None:
                try:
                    adb_usb.set_user_rotation(target[0], rot, target[1])
                except Exception as exc:
                    self._ui(lambda e=exc: self._log("系统旋转未写入: " + str(e)))

            threading.Thread(target=write_rotation, daemon=True, name="lx04-rotate").start()
        if not self.connected:
            return
        self.client.send_control("sys_rotation", rot=rot)

    def _on_ui_hidden_change(self) -> None:
        if not self._routes_ready:
            return
        self._after_paint(self._ui_hidden_job)

    def _ui_hidden_job(self) -> None:
        self._save_routes()
        self._push_ui_hidden()
        if self.connected:
            self._log("桥接画面: " + ("后台（原界面）" if self.ui_hidden.get() else "显示"))

    def _push_ui_hidden(self) -> None:
        hidden = bool(self.ui_hidden.get())
        if self.connected:
            self._hud_wait_hidden = (hidden, time.monotonic() + 2)
            self.client.send_control("hide_ui", on=hidden)
        target = self._adb_target()
        if not target:
            return

        def switch_ui() -> None:
            try:
                if hidden:
                    adb_usb.hide_bridge_ui(target[0], target[1])
                else:
                    adb_usb.start_bridge_ui(target[0], target[1])
            except Exception as exc:
                self._ui(lambda e=exc: self._log("桥接画面切换失败: " + str(e)))

        # 同上：adb 调用挪出 GUI 线程。
        threading.Thread(target=switch_ui, daemon=True, name="lx04-ui-switch").start()

    def _on_light_theme_change(self) -> None:
        if not self._routes_ready:
            return
        self._after_paint(self._light_theme_job)

    def _light_theme_job(self) -> None:
        self._save_routes()
        if self._hud_from_apk:
            return
        self._push_light_theme()
        if self.connected:
            self._log("音箱屏幕: " + ("浅色" if self.light_theme.get() else "深色"))

    def _push_light_theme(self) -> None:
        if not self.connected:
            return
        light = bool(self.light_theme.get())
        self._hud_wait_light = (light, time.monotonic() + 2)
        self.client.send_control("light_theme", on=light)

    def _on_disk_change(self) -> None:
        if not self._routes_ready:
            return
        self._after_paint(self._disk_job)

    def _disk_job(self) -> None:
        self._save_routes()
        self._refresh_disk_data()

    def _refresh_disk_data(self) -> None:
        self._stats_revision += 1
        revision = self._stats_revision

        def refresh():
            if (self._closing or revision != self._stats_revision
                    or not self.connected or not self.pc_stats_enabled.get()):
                return
            if self._stats_busy:
                self.root.after(100, refresh)
            else:
                self._spawn_stats(force=True)

        refresh()

    def set_disk_multi(self, on: bool) -> None:
        state = hud_preview.live_state(bool(self.light_theme.get()))
        if not hud_preview.toggle_disk_card(state, bool(on)):
            self._sync_disk_card(state)
            return
        hud_preview.replace_state(state)
        self._push_hud_style()
        self._sync_disk_card(state)
        self._save_routes()

    def _sync_disk_card(self, state: dict) -> None:
        available, multi = hud_preview.disk_card_flags(state)
        rows = any("disks" in hud_preview.display_sub_metrics(c) for c in state["cards"])
        changed = multi != self.disk_multi.get() or rows != getattr(self, "_disk_rows_needed", False)
        if not changed and available == self._disk_card_available:
            return
        self._disk_card_available = available
        self._disk_rows_needed = rows
        self.disk_multi.set(multi)
        self.bridge.diskMultiChanged.emit()
        if changed:
            self._refresh_disk_data()

    def _disk_slots(self, primary: str) -> list[str]:
        # Empty means automatic (including old profiles), "-" disables one slot.
        names = [str(name).strip()[:2].upper() for name in (self.extra_disks.get() or [])[:3]]
        drives = getattr(self, "_disk_letters", [])
        auto = iter(d for d in drives if d != primary and d not in names)
        slots = [primary]
        for name in (names + [""] * 3)[:3]:
            if not name or name in slots:
                name = next(auto, "")
            if name and name != "-" and name not in slots and (not drives or name in drives):
                slots.append(name)
        return slots

    def _selected_disk(self) -> str:
        label = (self.disk_var.get() or "").strip()
        if label:
            token = label.split()[0].upper()
            if token[:1].isalpha():
                return token[:1] + ":"
        saved = str(getattr(self, "_saved_disk", "") or "").strip()
        if saved:
            return saved[:1].upper() + ":" if saved[:1].isalpha() else saved
        return pc_stats.default_disk()

    def _gather_disks(self) -> dict:
        previous = self._selected_disk()
        try:
            items = pc_stats.list_disks()
        except Exception:
            items = []
        labels = [pc_stats.disk_choice_label(item) for item in items]
        chosen = ""
        want = (previous or getattr(self, "_saved_disk", "") or "").upper()[:2]
        for item, label in zip(items, labels):
            if str(item.get("letter") or "").upper()[:2] == want:
                chosen = label
                break
        if not chosen:
            system = next((label for item, label in zip(items, labels) if item.get("system")), "")
            chosen = system or (labels[0] if labels else "")
        letters = [str(item.get("letter") or "").upper()[:2] for item in items]
        return {"labels": labels, "chosen": chosen, "letters": letters}

    def _apply_disks(self, data: dict) -> None:
        data = data or {}
        labels = list(data.get("labels") or [])
        self._disk_letters = [str(x) for x in (data.get("letters") or []) if x]
        self.disk_drop.set_labels(labels)
        if data.get("chosen"):
            self.disk_var.set(str(data["chosen"]))

    def _gather_monitors(self) -> dict:
        previous = self._selected_monitor_key() or getattr(self, "_saved_monitor", "")
        try:
            monitors = screen_mirror.list_monitors()
            lease = getattr(self, "_desktop", None)
            if lease and lease.key:
                monitors = [monitor for monitor in monitors if monitor.key != lease.key]
        except Exception:
            monitors = []
        labels = [item.label() for item in monitors]
        chosen = screen_mirror.pick_monitor(monitors, previous)
        return {"monitors": monitors, "labels": labels,
                "chosen": chosen.label() if chosen else (labels[0] if labels else ""),
                "key": chosen.key if chosen else ""}

    def _apply_monitors(self, data: dict) -> None:
        data = data or {}
        self._monitors = list(data.get("monitors") or [])
        labels = list(data.get("labels") or [])
        if hasattr(self, "monitor_drop"):
            self.monitor_drop.set_labels(labels or ["没有显示器"])
        if data.get("chosen"):
            self.monitor_var.set(str(data["chosen"]))
        if data.get("key"):
            self._saved_monitor = str(data["key"])

    def refresh_screen_sources(self) -> None:
        chosen = self._selected_disk(), self._selected_monitor_key()
        def finish(result):
            if self._closing:
                return
            disks, monitors = result
            if chosen[0] == self._selected_disk():
                self._apply_disks(disks)
                self._on_disk_change()
            if chosen[1] == self._selected_monitor_key():
                self._apply_monitors(monitors)
                if chosen[1] != self._selected_monitor_key():
                    self._on_monitor_change()
        self._run_in_worker("lx04-screen-sources", lambda: (self._gather_disks(), self._gather_monitors()), finish)

    def _refresh_disks(self) -> None:
        self._apply_disks(self._gather_disks())

    def _refresh_monitors(self) -> None:
        self._apply_monitors(self._gather_monitors())

    def _selected_monitor_key(self) -> str:
        label = (self.monitor_var.get() or "").strip()
        for item in self._monitors:
            if item.label() == label:
                return item.key
        return str(getattr(self, "_saved_monitor", "") or "")

    def _on_monitor_change(self) -> None:
        if not self._routes_ready:
            return
        self._after_paint(self._monitor_job)

    def _monitor_job(self) -> None:
        self._save_routes()
        if self.mirror.running() and not self._viewing_desktop:
            self._start_mirror(restart=True)

    def _on_quality_change(self) -> None:
        if not self._routes_ready:
            return
        self._after_paint(self._quality_job)

    def _quality_job(self) -> None:
        preset = self.mirror.set_quality(self.quality_var.get())
        self.quality_var.set(preset.key)
        self._save_routes()
        self._log("镜像码率: " + preset.key)

    def _send_mirror_frame(self, jpeg: bytes, seq: int, video_format=0) -> bool:
        if not self.connected or not self.mirror.running() or self.toast.showing():
            return False
        return self.client.send_video(jpeg, seq, video_format)

    def _send_cursor(self, x, y, shape, extended, **art):
        if self.connected and self.mirror.running() and self._viewing_desktop == extended:
            self.client.send_control("cursor", x=x, y=y, shape=shape, extended=extended, **art)

    def _on_toast_log(self, line: str) -> None:
        try:
            self.root.after(0, lambda l=line: self._log(l))
        except Exception:
            pass

    def _on_toast_change(self, showing: bool, content) -> None:
        if self.connected:
            try:
                if showing:
                    payload = content.as_control() if content is not None else {"title": "系统弹窗"}
                    self.client.send_toast("toast_overlay", on=True, **payload)
                else:
                    self.client.send_toast("toast_overlay", on=False)
            except Exception:
                pass
        try:
            self.root.after(0, lambda s=showing, c=content: self._apply_toast_ui(s, c))
        except Exception:
            pass

    def _apply_toast_ui(self, showing: bool, content) -> None:
        if showing:
            self.mirror.pause()
            title = ""
            buttons = ""
            if content is not None:
                title = content.title or content.app
                if content.buttons:
                    buttons = "  按钮[" + "][".join(b.label for b in content.buttons) + "]"
            fp = (title, buttons)
            if fp != getattr(self, "_toast_ui_fp", None):
                self._toast_ui_fp = fp
                via = self.client.toast_channel()
                self._log("系统弹窗已同步到音箱（" + via + "）" + ((": " + title) if title else "") + buttons)
            return
        self._toast_ui_fp = None
        self._toast_logged = False
        self.mirror.resume()

    def login_startup(self, mode=None, delay=0):
        """Read or modify only this user's startup settings, outside the UI thread."""
        if self._login_busy or self._closing:
            return
        self._login_busy = True
        self.bridge.set_login_state(dict(self.bridge.loginState, busy=True, error=""))

        def work():
            try:
                return _login_settings(mode, delay)
            except Exception as exc:
                error = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else "无法访问 Windows 任务计划，请检查权限或服务状态"
                try:
                    actual = _login_settings()
                except Exception:
                    actual = {"mode": "unknown", "delay": 0}
                return dict(actual, error=error)

        def finish(state):
            self._login_busy = False
            if self._closing:
                return
            self.bridge.set_login_state(state)
            if state.get("error"):
                self._log("登录启动设置失败: " + state["error"])
            elif mode is not None:
                self._log("登录启动设置已更新 · " + state["message"])

        self._run_in_worker("lx04-login", work, finish)

    def _on_tray_pref_change(self) -> None:
        if not self._routes_ready:
            return
        self._save_routes()
        on = bool(self.minimize_to_tray.get())
        self._log("关闭后最小化到托盘: " + ("已开启" if on else "已关闭"))
        if not on and self._tray_shown:
            self._restore_from_tray()
            self._tray_remove()

    def _on_toast_mirror_change(self) -> None:
        if not self._routes_ready:
            return
        self._after_paint(self._toast_mirror_job)

    def _toast_mirror_job(self) -> None:
        self._save_routes()
        if self._toast_sync_after is not None:
            try:
                self.root.after_cancel(self._toast_sync_after)
            except Exception:
                pass
        self._toast_sync_after = self.root.after(250, self._apply_toast_mirror_toggle)

    def _apply_toast_mirror_toggle(self) -> None:
        self._toast_sync_after = None
        on = bool(self.toast_mirror.get())
        connected = self.connected

        def work() -> None:
            self._sync_toast_mirror(on=on)
            err = self.toast.error
            self.toast.error = ""
            if err:
                self._log("系统弹窗: " + err)
            if on:
                via = self.client.toast_channel() if connected else "17892"
                self._log(
                    "已开启系统弹窗同步（独立通道 "
                    + via
                    + "）：系统通知的标题、正文、按钮会显示在音箱上，点按即点电脑通知。"
                )
            else:
                self._log("已关闭系统弹窗同步")

        threading.Thread(target=work, daemon=True, name="lx04-toast-tog").start()

    def _sync_toast_mirror(self, on: bool | None = None) -> None:
        try:
            if on is None:
                on = bool(self.toast_mirror.get())
            if self.connected and on:
                self.toast.start()
                return
            was_showing = self.toast.showing()
            self.toast.stop()
            self._toast_logged = False
            if was_showing and self.connected:
                try:
                    self.client.send_toast("toast_overlay", on=False)
                except Exception:
                    pass
            self.mirror.resume()
        except Exception as exc:
            self._log("系统弹窗同步失败: " + str(exc))

    def _recover_video(self) -> None:
        # Always reconnect to the active peer (LAN or local ADB tunnel).
        main = self.client.sock
        if main is None or self._video_opening or time.monotonic() < self._video_retry_at:
            return
        self._video_opening = True

        def finish(sock, error):
            self._video_opening = False
            if (main is not self.client.sock or self._closing or not self.connected
                    or not self._mirror_wanted or self.client.video_sock is not None):
                if sock is not None:
                    sock.close()
                return
            if sock is None:
                self._video_retry_at = time.monotonic() + 2
                self._log("屏幕通道未打开: " + error)
                return
            self.client._attach_video(sock)
            # A new H.264 transport needs an IDR even on a stationary desktop.
            # Recreate only the sender, leaving the monitor and audio intact.
            self._start_mirror(restart=True)

        def open_socket():
            try:
                sock = socket.create_connection((main.getpeername()[0], protocol.VIDEO_PORT), timeout=4)
            except OSError as exc:
                self._ui(lambda reason=str(exc): finish(None, reason))
                return
            self._ui(lambda: finish(sock, ""))

        threading.Thread(target=open_socket, daemon=True, name="lx04-video-reconnect").start()

    def request_display(self, mode: str) -> None:
        if mode == "close_extended" and not self.connected:
            self._release_desktop()
            return
        if not self.connected or mode not in ("status", "mirror", "extended", "close_extended"):
            return
        if mode != "close_extended" and hasattr(self, "ui_hidden") and self.ui_hidden.get():
            self.ui_hidden.set(False)
            self._save_routes()
            self._push_ui_hidden()
        if mode == "extended" and self._viewing_desktop and self.desktop_error:
            self._desktop_attempt = 0
            self._recover_desktop()
        self.client.send_control("screen_mode", mode=mode, reveal=mode != "close_extended")

    def _pause_desktop(self):
        self._touch.reset()
        # Disconnecting the peer is not consent to remove a Windows display.
        self._mirror_wanted = self._viewing_desktop = False
        self._desktop_retry_at = 0.0
        self._desktop_attempt = 0
        self._desktop_reading = False
        self._desktop_peer = None

    def _release_desktop(self):
        self._touch.reset()
        # Only explicit close actions may retire the per-session keeper.
        lease, self._desktop = self._desktop, None
        if self._viewing_desktop:
            self.mirror.stop()
            self._mirror_wanted = False
        self._viewing_desktop = False
        self.desktop_options = {}
        self._desktop_change = 0
        self._desktop_restoring = self._desktop_reading = False
        self._desktop_attempt = 0
        self._desktop_retry_at = 0.0
        self.desktop_error = ""
        if lease is None or not lease.close():
            # Explicit close can arrive while binding to an existing holder.
            virtual_display.close_retained()
        if self.connected:
            self.client.send_control("desktop_state", active=False)
        self._log("已关闭扩展屏")

    def _desktop_problem(self, reason):
        self._touch.reset()
        if not self._desktop or self._closing:
            return
        if self._viewing_desktop and self.mirror.running():
            self.mirror.stop()
        self.desktop_error = str(reason) or "暂时找不到扩展屏"
        self._desktop_retry_at = 0.0
        self._log("扩展屏连接失败: " + self.desktop_error)
        if self.connected and self._viewing_desktop and self._mirror_wanted:
            delay = (1, 3, 8, 15, 30)[min(self._desktop_attempt, 4)]
            self._desktop_attempt += 1
            self._desktop_retry_at = time.monotonic() + delay
            self.client.send_control("mirror_info", title=f"扩展屏暂不可用，{delay} 秒后重试",
                                     extended=True, desktopError=True)

    def _open_desktop(self):
        if self._desktop is not None:
            return
        self._desktop = virtual_display.Lease()
        self._desktop_attempt = 0
        self._recover_desktop(initial=True)

    def _recover_desktop(self, initial=False):
        lease = self._desktop
        if not lease or self._closing or self._desktop_restoring:
            return
        self._desktop_restoring = True
        self._desktop_retry_at = 0.0
        self._desktop_reading = False
        self.desktop_error = ""
        saved = self._desktop_saved
        if self.connected and self._viewing_desktop:
            self.client.send_control("mirror_info", extended=True,
                                     title="正在准备扩展桌面…" if initial else "正在重新连接扩展屏…")

        def finish(error):
            if lease is not self._desktop or self._closing:
                return  # a superseded attempt cannot change or close the new display
            self._desktop_restoring = False
            if error or not lease.key or not lease.current:
                self._desktop_problem(error or "未找到独立扩展屏")
                return
            self._publish_desktop(lease.current)
            if self.connected and self._viewing_desktop and self._mirror_wanted:
                self._start_mirror()

        def worker():
            try:
                (lease.open if initial else lease.recover)(*saved)
            except Exception as exc:
                self._ui(lambda msg=str(exc): finish(msg))
            else:
                self._ui(lambda: finish(""))

        threading.Thread(target=worker, daemon=True, name="lx04-desktop").start()

    def _poll_desktop(self):
        if not self._desktop or not self.connected or self._closing or self._desktop_restoring:
            return
        now = time.monotonic()
        if self._desktop_retry_at and self._viewing_desktop and now >= self._desktop_retry_at:
            self._recover_desktop()
        elif self.desktop_options and not self.desktop_error and now >= self._desktop_poll:
            self.change_desktop()

    def _desktop_status(self, data):
        # A status snapshot may come from a freshly launched phone process.
        # Only a fresh explicit command is allowed to remove the retained display.
        if not self.connected or self._closing:
            return
        generation = self.client.generation
        if generation != self._desktop_peer:
            self._desktop_peer = generation
            self._desktop_change = 0
            self._desktop_retry_id = self._desktop_close_id = 0
            self._desktop_sync_at = 0.0
        on = bool(data.get("screenMirror"))
        extended = on and bool(data.get("virtualDesktop"))
        active = bool(data.get("desktopActive"))
        close = data.get("desktopClose")
        if type(close) is int and close > self._desktop_close_id and not active and not extended:
            self._desktop_close_id = close
            self._release_desktop()
        self._apply_mirror_request(on, extended, active)
        self._touch.sync()
        if self._desktop and not active and time.monotonic() >= self._desktop_sync_at:
            self.client.send_control("desktop_state", active=True)
            self._desktop_sync_at = time.monotonic() + 2
        retry = data.get("desktopRetry")
        if extended and type(retry) is int and retry > self._desktop_retry_id:
            self._desktop_retry_id = retry
            if self.desktop_error:
                self._desktop_attempt = 0
                self._recover_desktop()
        request = data.get("desktopRequest")
        if (self._desktop and self.desktop_options and not self.desktop_options.get("busy")
                and isinstance(request, dict)):
            seq = request.get("id")
            if isinstance(seq, int) and seq > self._desktop_change:
                self._desktop_change = seq
                self.change_desktop(str(request.get("field", "")), str(request.get("value", "")))

    def _publish_desktop(self, options):
        self.desktop_options = options
        self._desktop_poll = time.monotonic() + 3
        if self.connected:
            self.client.send_control("desktop_options", **options)
        if options.get("busy"):
            return
        saved = (options.get("size", ""), options.get("scale", ""))
        if not saved[1] and saved[0] == self._desktop_saved[0]:
            saved = self._desktop_saved
        if saved[0] and not options.get("note") and saved != self._desktop_saved:
            self._desktop_saved = saved
            self._save_routes()
        if options.get("note"):
            self._log("扩展桌面: " + options["note"])

    def change_desktop(self, field="", value=""):
        lease = self._desktop
        current = self.desktop_options
        if (not lease or self._desktop_restoring or not current or current.get("busy") or self.desktop_error
                or not self.connected or self._closing):
            return
        if field:
            if field not in ("size", "scale") or value not in current.get(field + "s", []):
                self._publish_desktop(dict(current, note="该档位不可用，请重新选择"))
                return
            self._touch.reset()
            self._publish_desktop(dict(current, busy=True, note="正在应用…"))
        else:
            if self._desktop_reading:
                return
            self._desktop_reading = True
            self._desktop_poll = time.monotonic() + 3

        def work():
            try:
                return lease.configure(**{field: value}) if field else lease.settings()
            except Exception as exc:
                try:
                    actual = lease.settings()
                except Exception:
                    return {"lost": str(exc)}
                return dict(actual, note=str(exc))

        def finish(options):
            if lease is not self._desktop or self._closing or self._desktop_restoring:
                return
            if not field:
                self._desktop_reading = False
                if current is not self.desktop_options or current == options:
                    return
            if "lost" in options:
                self._desktop_problem(options["lost"])
                return
            self._publish_desktop(options)
            if self.connected and self._viewing_desktop and (field or current.get("size") != options.get("size")):
                self.client.send_control("mirror_info", extended=True, title="扩展桌面  " + options.get("size", ""))

        self._run_in_worker("lx04-desktop-settings", work, finish)

    def _apply_mirror_request(self, on: bool, extended: bool = False,
                              desktop_active: bool = False) -> None:
        # The selected video source and the lifetime of the monitor are independent.
        # desktopActive is advisory. An app restart can reset it while Windows is still using the display.
        if not self.connected or self._closing:
            return
        previous = self._viewing_desktop
        was_active = self._mirror_wanted or self.mirror.running()
        self._mirror_wanted = on
        self._viewing_desktop = on and extended
        if previous and not self._viewing_desktop:
            self._touch.reset()
        if self.mirror.running() and (not on or previous != self._viewing_desktop):
            self.mirror.stop()
        if self._viewing_desktop:
            if self._desktop is None:
                self._open_desktop()
                return
            if self._desktop_restoring:
                return
            if self.desktop_error:
                if not previous:
                    self._desktop_attempt = 0
                    self._recover_desktop()
                return
            if not previous and self.desktop_options:
                self.client.send_control("desktop_options", **self.desktop_options)
        else:
            self._desktop_retry_at = 0.0
            self._desktop_attempt = 0
        if on:
            if not self.mirror.running() or self.client.video_sock is None:
                self._start_mirror()
        elif was_active:
            self._mirror_logged = False
            self._log("已切回状态监视，扩展屏保留" if self._desktop else "已停止桌面传输")
            if self.pc_stats_enabled.get():
                self._spawn_stats(force=True)

    def _start_mirror(self, restart: bool = False) -> None:
        if not self.connected or not self._mirror_wanted:
            return
        lease = self._desktop if self._viewing_desktop else None
        if self._viewing_desktop and (self._desktop_restoring or not lease or not self.desktop_options or not lease.key or self.desktop_error):
            return
        self._touch.reset()
        if self.client.video_sock is None:
            self._recover_video()
            return
        if not lease:
            self._refresh_monitors()
        key = lease.key if lease else self._selected_monitor_key()
        self.mirror.send_cursor = self._send_cursor if self.client.hello.get("cursorOverlay") is True else None
        self.mirror.cursor_art = self.client.hello.get("cursorSprite") is True
        self.mirror.tag_source = self.client.hello.get("videoSource") is True
        self.mirror.video_format = lambda: screen_mirror.choose_codec(
            self.video_mode, self.client.hello, self.client.status, self.mirror.blocked_codecs)
        self.mirror.motion_link = None
        if self.client.hello.get("cursorMotion") is True:
            peer = None
            if self.transport.get() == "wifi" and self.client.sock:
                try:
                    peer = self.client.sock.getpeername()[0]
                except OSError:
                    pass
            self.mirror.motion_link = (peer, lambda: self.client.status.get("cursorUdp") is True)
        try:
            chosen = self.mirror.start(key, extended=bool(lease))
        except Exception as exc:
            if lease:
                self._desktop_problem(str(exc))
                return
            raise
        self._mirror_logged = False
        if chosen is None:
            self._log("屏幕传输失败: " + (self.mirror.error or "没有可用的显示器"))
            if lease:
                self._desktop_problem(self.mirror.error or "未找到扩展屏")
            return
        if lease:
            self._desktop_retry_at = 0.0
            self.client.send_control("mirror_info", title=f"扩展桌面  {chosen.width}×{chosen.height}", extended=True)
            self._log("扩展桌面已开启: " + chosen.label())
        else:
            self.monitor_var.set(chosen.label())
            self._saved_monitor = chosen.key
            self.client.send_control("mirror_info", title=chosen.label(), extended=False)
            self._save_routes()
            self._log(("屏幕镜像已切换到: " if restart else "屏幕镜像: ") + chosen.label())

    def _on_pc_stats_change(self) -> None:
        if not self._routes_ready:
            return
        self._after_paint(self._pc_stats_job)

    def _pc_stats_job(self) -> None:
        self._stats_revision += 1
        self._save_routes()
        if self._last_stats:
            self._last_stats = {}
            self.bridge.set_stats({})
            self.pc_line.configure(text="")
        if not self.pc_stats_enabled.get():
            self.pc_line.configure(text="电脑状态：已关闭，音箱屏幕只显示桥接信息。")
            if self.connected:
                self._send_stats_keepalive()
            return
        if self.connected:
            self._spawn_stats(force=True)

    def _expire_stats(self) -> None:
        if not self._last_stats:
            return
        if (self.connected and self._last_stats_generation == self.client.generation
                and time.monotonic() - self._last_stats_at < 12):
            return
        self._last_stats = {}
        self.bridge.set_stats({})
        self.pc_line.configure(text="等待读取电脑状态…" if self.connected else "")

    def _spawn_stats(self, force: bool = False) -> None:
        if not self.connected:
            return
        want_full = bool(self.pc_stats_enabled.get()) and (force or not self.mirror.running())
        if not want_full:
            self._send_stats_keepalive()
            return
        if self._stats_busy:
            self._send_stats_keepalive()
            return
        self._stats_busy = True
        disk = self._selected_disk()
        threading.Thread(
            target=self._push_pc_stats,
            kwargs={"force": force, "disk": disk, "generation": self.client.generation,
                    "revision": self._stats_revision},
            daemon=True,
            name="lx04-stats",
        ).start()

    def _push_pc_stats(self, *, force: bool, disk: str, generation: int, revision: int) -> None:
        def current():
            return (self.connected and not self._closing and self.pc_stats_enabled.get()
                    and self.client.generation == generation and self._stats_revision == revision)

        try:
            if not current():
                return
            if self.mirror.running() and not force:
                return
            sampled = time.monotonic()
            volumes = {}
            snap = pc_stats.snapshot(disk or "C:", volumes=volumes)
            busy = pc_stats.apply_argus(snap, volumes=volumes)
            if not current():
                return
            payload = {key: value for key, value in snap.items() if value is not None and value != ""}
            primary = snap.get("diskN") or disk or "C:"
            multiple = self.disk_multi.get() or getattr(self, "_disk_rows_needed", False)
            slots = self._disk_slots(primary) if multiple else [primary]
            rows = pc_stats.drive_rows(slots, snap)
            for row in rows:
                if row[0] in busy:
                    row[1] = busy[row[0]]
                if row[0] == primary and row[1] >= 0:
                    snap["diskIo"] = payload["diskIo"] = row[1]
            # Single-card mode has one row. Never let a hidden volume win.
            visible = {name: {**volumes.get(name, {}), "diskIo": io}
                       for name, io, _ in rows}
            previous = getattr(self, "_footer_disk", "")
            payload.update(pc_stats.footer_rates(visible, previous, primary))
            if multiple:
                payload["disks"] = rows
            if not current() or time.monotonic() - sampled >= 12:
                return
            payload.update(pc_stats.clock_fields())
            payload.update(_plug_fields(getattr(self, "_plug", {})))
            self.client.send_control("pc_stats", **payload)
            self._footer_disk = payload["ioDisk"]
            source = snap.get("source", "Windows")
            line = source + " · " + pc_stats.format_line(snap)
            def publish():
                if current() and time.monotonic() - sampled < 12:
                    self._last_stats = payload
                    self._last_stats_at = sampled
                    self._last_stats_generation = generation
                    self.pc_line.configure(text=line)
                    self.bridge.set_stats(payload)
            self._ui(publish)
            if not self._stats_logged:
                self._stats_logged = True
                extra = ""
                if "cpuT" not in payload:
                    extra = "（CPU 温度未读到；可点「CPU 温度 / Afterburner」打开官网，占用仍会显示）"
                self._log("已向音箱发送电脑状态" + extra)
        except Exception as exc:
            err = str(exc)
            self._ui(lambda t=err: current() and self.pc_line.configure(text="电脑状态读取失败: " + t))
            if force:
                self._log("电脑状态: " + err)
        finally:
            self._stats_busy = False

    def _send_stats_keepalive(self) -> None:
        # A clock tick is not a fresh hardware sample. Replaying cached
        # measurements would indefinitely extend the speaker's 12 s timeout.
        payload = pc_stats.clock_fields()
        if not self.pc_stats_enabled.get():
            payload["enabled"] = False
        try:
            self.client.send_control("pc_stats", **payload)
        except Exception:
            pass

    def _on_volume_sync_change(self) -> None:
        if not self._routes_ready:
            return
        self._after_paint(self._volume_sync_job)

    def _volume_sync_job(self) -> None:
        self._save_routes()
        if not self.volume_sync.get():
            self._pc_muted = False
            self._log("音量同步已关闭，电脑和音箱可各自调节。")
            return
        if not self.connected:
            self._log("音量同步已打开，连接音箱后会跟着电脑系统音量走。")
            return
        self._push_pc_volume(force=True)
        self._log("音量同步已打开：调节电脑或音箱音量会一起变。")

    def _push_pc_volume(self, force: bool = False) -> None:
        if not self.connected or not self.volume_sync.get():
            return
        now = time.monotonic()
        if not force and now < self._vol_ignore_pc_until:
            return
        pc, muted = win_volume.get_state()
        if pc is None:
            return
        self._pc_muted = muted
        if (
            not force
            and self._pc_volume is not None
            and abs(pc - self._pc_volume) < 0.03
        ):
            return
        self._pc_volume = pc
        self._spk_volume = pc
        self._vol_ignore_spk_until = now + 0.45
        self.client.send_control("volume", level=round(pc, 3))

    def _apply_speaker_volume(self, level: float) -> None:
        if not self.connected or not self.volume_sync.get():
            self._spk_volume = level
            return
        now = time.monotonic()
        if now < self._vol_ignore_spk_until:
            self._spk_volume = level
            return
        if self._spk_volume is not None and abs(level - self._spk_volume) < 0.03:
            return
        self._spk_volume = level
        self._pc_volume = level
        self._vol_ignore_pc_until = now + 0.45
        win_volume.set_scalar(level)

    def _hw_stop_args(self) -> tuple:
        """hw.stop() 的参数：局域网模式不带 adb，避免去杀别的设备的 tinycap。"""
        target = self._adb_target()
        return target if target else ()

    def _link_label(self) -> str:
        mode = self.transport.get()
        if mode == "wifiadb":
            return "WiFi 已连接"
        if mode == "wifi":
            return "WiFi 直连"
        return "USB 已连接"

    def _apply_mic_route(self, on: bool | None = None, inject=None, grab: bool | None = None) -> None:
        if on is None:
            on = bool(self.mic_enabled.get())
        if not on:
            self._stop_xiaoai_watch()
            # Stopping the Windows sink alone leaves AudioRecord running on
            # Wi-Fi and on the USB fallback path. Stop the sender first.
            self._apk_mic = False
            if self.connected:
                self.client.send_control("stop_mic")
            self.hw.stop(*self._hw_stop_args())
            self.sink.stop()
            self._release_xiaoai_mic(log=True)
            self._set_xiaoai_idle(False)
            self._log("已关闭麦克风通路")
            return
        need_inject = (
            grab is None
            or not self.sink.running()
            or self.sink.out_rate != 48000
            or self.sink.sample_rate != 48000
        )
        self.sink.configure(48000, 1)
        if need_inject:
            self._start_inject(inject)
        if grab is None:
            grab = (not bool(self.xiaoai_yield.get())) or win_endpoint.cable_capture_active()
        if grab:
            self._grab_xiaoai_mic()
        else:
            self._yield_xiaoai_mic()
        if self.xiaoai_yield.get():
            self._start_xiaoai_watch()
        else:
            self._stop_xiaoai_watch()

    def _set_xiaoai_idle(self, idle: bool) -> None:
        idle = bool(idle)
        if self._xiaoai_idle == idle:
            return
        self._xiaoai_idle = idle

        def notify() -> None:
            if getattr(self, "bridge", None) is not None:
                self.bridge.xiaoaiIdleChanged.emit()
            if self.connected and idle:
                self.headline.configure(text="空闲中，可呼出小爱")
            elif self.connected and self.hw.running():
                self.headline.configure(text="正在把 LX04 硬件麦送给语音软件")

        self._ui(notify)

    def _grab_xiaoai_mic(self) -> None:
        self._apk_mic = False
        self.sink.configure(48000, 1)
        target = self._adb_target()
        if target and not self._xiaoai_held:
            self._log(adb_usb.take_speaker_mic(target[0], target[1]))
            self._xiaoai_held = True
            time.sleep(0.2)
        self._yield_gate.reset(True)
        if target and not self.hw.running():
            try:
                self.hw.start(target[0], target[1], self.sink)
                self.sink.configure(48000, 1)
                self._log("已从音箱数字麦直采：48kHz 单声道（tinycap pcmC0D1c）")
                self.client.send_control("stop_mic")
            except Exception as exc:
                self._apk_mic = True
                self._log("硬件直采失败，回退 APK 麦克风: " + str(exc))
                self.client.send_control("start_mic")
        if not target:
            # 局域网（WiFi）模式没有 adb：硬件 tinycap 与小爱让位都不可用，
            # 直接走 APK 采集，否则"麦克风 → 电脑"会整条静默失效。
            self._apk_mic = True
            self.client.send_control("start_mic")
            self._log("局域网模式：麦克风走 APK 采集（直采硬件麦需要数据线）")
        self._set_xiaoai_idle(False)

    def _yield_xiaoai_mic(self) -> None:
        self._apk_mic = False
        self.sink.configure(48000, 1)
        was_held = self._xiaoai_held or self.hw.running()
        was_idle = self._xiaoai_idle
        if self.hw.running():
            self.hw.stop(*self._hw_stop_args())
        try:
            self.client.send_control("stop_mic")
        except Exception:
            pass
        self._release_xiaoai_mic(log=was_held)
        self._yield_gate.reset(False)
        self._set_xiaoai_idle(True)
        if was_held:
            self._log("已交还小爱麦，可喊「小爱同学」")
        elif not was_idle:
            self._log("空闲中，小爱麦仍可用。电脑占用麦克风时会自动接管。")

    def _release_xiaoai_mic(self, log: bool = False) -> None:
        if not self._xiaoai_held:
            return
        target = self._adb_target()
        if target:
            try:
                msg = adb_usb.release_speaker_mic(target[0], target[1])
                if log:
                    self._log(msg)
            except Exception as exc:
                if log:
                    self._log("恢复小爱麦失败: " + str(exc))
        self._xiaoai_held = False

    def _start_xiaoai_watch(self) -> None:
        t = self._xiaoai_watch_thread
        if t is not None and t.is_alive():
            self._xiaoai_watch_stop.clear()
            return
        self._xiaoai_watch_stop.clear()
        t = threading.Thread(target=self._xiaoai_watch_loop, daemon=True, name="lx04-xiaoai")
        self._xiaoai_watch_thread = t
        t.start()

    def _stop_xiaoai_watch(self) -> None:
        self._xiaoai_watch_stop.set()

    def _xiaoai_watch_loop(self) -> None:
        import comtypes

        comtypes.CoInitialize()
        try:
            while not self._xiaoai_watch_stop.wait(0.4) and not self._closing:
                if not (self.connected and self.xiaoai_yield.get() and self.mic_enabled.get()):
                    continue
                busy = win_endpoint.cable_capture_active()
                action = self._yield_gate.on_busy(busy)
                if action == "grab":
                    self._spawn_route(lambda: self._apply_mic_route(grab=True))
                elif action == "yield":
                    self._spawn_route(lambda: self._apply_mic_route(grab=False))
        finally:
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass

    def _apply_speaker_route(
        self,
        on: bool | None = None,
        speaker=None,
        set_default: bool | None = None,
        inject=None,
        mic_on: bool | None = None,
    ) -> None:
        if on is None:
            on = bool(self.spk_enabled.get())
        if not on:
            self._restore_render()
            self._log("已关闭扬声器通路")
            return
        self._start_speaker(speaker=speaker, set_default=set_default, inject=inject, mic_on=mic_on)

    def _install_vb(self) -> None:
        if not self.bridge.askokcancel(vb_cable.DONATE_TEXT):
            return
        self._log(vb_cable.open_download())
        self.refresh_audio_devices()

    def _install_hifi(self) -> None:
        if not self.bridge.askokcancel(hifi_cable.DONATE_TEXT):
            return
        self._log(hifi_cable.open_download())
        self.refresh_audio_devices()

    def _on_afterburner(self) -> None:
        if afterburner.sensors_live():
            self.bridge.showinfo(afterburner.RUNNING_TEXT)
            return
        exe = afterburner.find_exe()
        if exe is not None:
            if not self.bridge.askokcancel(afterburner.LAUNCH_TEXT):
                return
            self._log(afterburner.launch(exe))
            self.root.after(2000, lambda: self._spawn_stats(force=True))
            return
        if not self.bridge.askokcancel(afterburner.DOWNLOAD_TEXT):
            return
        self._log(afterburner.open_download())

    def _open_hud_preview(self) -> None:
        self.bridge.show_hud_window(self._on_hud_style_change)

    def _on_hud_bg_status(self, data: dict) -> None:
        payload = data.get("hudBg")
        if not isinstance(payload, dict) or not self.connected:
            return
        used, sel, alpha = payload.get("used"), payload.get("sel"), payload.get("alpha", 100)
        # Never treat an incomplete or malformed directory as three empty slots.
        if (not isinstance(used, list) or len(used) != 3 or not all(type(x) is bool for x in used)
                or type(sel) is not int or not -1 <= sel < 3 or (sel >= 0 and not used[sel])
                or type(alpha) is not int or not 20 <= alpha <= 100):
            return
        version = payload.get("version")
        if type(version) is not int or version < 0:
            version = None
        state = dict(sel=sel, used=list(used), alpha=alpha, version=version)
        if self.client.generation != self._hud_bg_generation:
            self._hud_bg_generation = self.client.generation
            self._hud_bg_pending = None
        elif state == self._hud_bg:
            return
        self._hud_bg = state
        if not self._hud_bg_pending:
            self._hud_bg_note = ""
        elif self._confirm_hud_bg():
            return
        self.bridge.hudBackgroundChanged.emit()

    def _finish_hud_bg(self, request, message: str) -> None:
        if request is not self._hud_bg_pending:
            return
        self._hud_bg_pending = None
        self._hud_bg_note = message
        self.bridge.hudBackgroundChanged.emit()
        self._log(message)

    def _confirm_hud_bg(self) -> bool:
        request = self._hud_bg_pending
        if not request or not request["sent"]:
            return False
        target, op = request["value"], request["op"]
        state = self._hud_bg
        if op == "alpha":
            if state["alpha"] != target:
                return False
            message = f"信息层不透明度已调至 {target}%"
        elif state["sel"] != target:
            return False
        elif op == "upload":
            previous = request["before"]["version"]
            if previous is not None:
                if state["version"] is None or state["version"] <= previous:
                    return False
                message = f"音箱已保存并启用背景 {target + 1}"
            elif request["before"]["sel"] == target:
                # Older APKs cannot acknowledge replacing the selected image.
                message = "图片已发送，当前音箱版本无法确认替换，请在音箱上核对。"
            else:
                message = f"音箱已选用背景 {target + 1}"
        else:
            message = "音箱已恢复默认背景" if target == -1 else f"音箱已选用背景 {target + 1}"
        self._finish_hud_bg(request, message)
        return True

    def _change_hud_bg(self, op: str, value: int, path: str = "") -> None:
        generation = self.client.generation
        if (not self.connected or self._closing or self._hud_bg_pending
                or generation != self._hud_bg_generation or type(value) is not int):
            return
        state = self._hud_bg
        if op == "select":
            if (not -1 <= value < 3 or value == state["sel"]
                    or (value >= 0 and not state["used"][value])):
                return
        elif op == "alpha":
            if not 20 <= value <= 100 or value == state["alpha"]:
                return
        elif op != "upload" or not path or not 0 <= value < 3:
            return
        request = dict(before=state, op=op, value=value, sent=False)
        self._hud_bg_pending = request
        self._hud_bg_note = "正在处理图片…" if path else "正在应用…"
        self.bridge.hudBackgroundChanged.emit()

        def work():
            if path:
                try:
                    jpeg = screen_mirror.encode_still(path)
                except Exception:
                    return "无法读取这张图片，请使用 JPG 或 PNG 图片重试。"
                if not jpeg or len(jpeg) > protocol.MAX_PAYLOAD:
                    return "无法生成合适大小的背景图，请换一张图片。"
            if self._closing or not self.connected or generation != self.client.generation:
                return "连接已改变，请重新操作。"
            try:
                if path:
                    if self._hud_bg != state:
                        return "音箱背景已变化，请重新选择图片。"
                    sent = self.client.send_file(jpeg, value, generation=generation)
                else:
                    sent = self.client.send_hud_bg(op, value, generation=generation)
            except Exception:
                sent = False
            return "" if sent else "发送失败，请检查音箱连接后重试。"

        def done(error):
            if self._hud_bg_pending is not request or self._closing:
                return
            if not self.connected or generation != self.client.generation:
                error = "连接已改变，请重新操作。"
            if error:
                self._finish_hud_bg(request, error)
                return
            request["sent"] = True
            if not self._confirm_hud_bg():
                self._hud_bg_note = "正在等待音箱确认…"
                self.bridge.hudBackgroundChanged.emit()
                self.root.after(6000, lambda: self._finish_hud_bg(
                    request, "尚未收到音箱确认，请在音箱上核对。"))

        self._run_in_worker("lx04-hud-bg", work, done)

    def _upload_hud_bg(self) -> None:
        if (not self.connected or self._hud_bg_pending
                or self.client.generation != self._hud_bg_generation):
            return
        generation = self.client.generation
        path = self.bridge.pick_image()
        if not path or not self.connected or self.client.generation != generation:
            return
        state = self._hud_bg
        slot = self._pick_hud_bg_slot()
        if slot is not None and self.client.generation == generation and state == self._hud_bg:
            self._change_hud_bg("upload", slot, path)

    def _pick_hud_bg_slot(self) -> int | None:
        used = list(self._hud_bg.get("used") or [False, False, False])
        while len(used) < 3:
            used.append(False)
        for i, taken in enumerate(used):
            if not taken:
                return i
        return self.bridge.pick_bg_slot()

    def _on_hud_style_change(self, state: dict, reset: bool = False) -> None:
        if self._hud_from_apk:
            return
        self._sync_disk_card(state)
        self.light_theme.set(bool(state.get("light")))
        if self._routes_ready:
            self._save_routes()
        self._push_light_theme()
        self._push_hud_style(reset=reset)

    def apply_hud(self) -> None:
        state = hud_preview.live_state(bool(self.light_theme.get()))
        state["rev"] = max(state.get("rev", 0), self._hud_latest)
        hud_preview.bump_rev(state)
        hud_preview.save_state(state)
        self._on_hud_style_change(state)

    def _push_hud_style(self, reset: bool = False) -> None:
        if not self.connected:
            return
        state = hud_preview.live_state(bool(self.light_theme.get()))
        payload = dict(reset=True, rev=int(state.get("rev") or 0)) if reset else hud_preview.control_payload(state)
        self._hud_pending = ticket = (payload["rev"], self.client.generation)
        self.bridge.hud_note("正在同步卡片…")
        self.client.send_control("hud_style", **payload)

        def timeout():
            if self._closing or self._hud_pending is not ticket:
                return
            self._hud_pending = None
            if self.connected and self.client.generation == ticket[1]:
                self.bridge.hud_note("音箱未确认，点击「应用到音箱」重试。")
        self.root.after(3500, timeout)

    def _begin_hud_reconcile(self) -> None:
        self._hud_pending = None
        self._hud_latest = 0
        self.bridge.hud_note("正在读取音箱布局…")
        self._hud_need_reconcile = True
        self.root.after(900, self._hud_reconcile_timeout)

    def _hud_reconcile_timeout(self) -> None:
        if not self.connected or not self._hud_need_reconcile:
            return
        self._hud_need_reconcile = False
        self._push_light_theme()
        self._push_hud_style()

    def _on_hud_status(self, data: dict) -> None:
        payload = data.get("hudStyle")
        if isinstance(payload, dict):
            self._hud_latest = int(payload.get("rev") or 0)
            if self._hud_pending and self._hud_pending == (self._hud_latest, self.client.generation):
                self._hud_pending = None
                self.bridge.hud_note("音箱已确认卡片布局")
        if self._hud_need_reconcile:
            if "hudStyle" in data or "lightTheme" in data:
                self._reconcile_hud(data)
            return
        if "lightTheme" in data and self._hud_toggle_ack("light", data["lightTheme"]):
            self._sync_light_theme_from_apk(bool(data["lightTheme"]))
        if "uiHidden" in data and self._hud_toggle_ack("hidden", data["uiHidden"]):
            self._sync_ui_hidden_from_apk(bool(data["uiHidden"]))
        payload = data.get("hudStyle")
        if not isinstance(payload, dict):
            return
        apk_rev = int(payload.get("rev") or 0)
        host_rev = int(hud_preview.live_state(bool(self.light_theme.get())).get("rev") or 0)
        if apk_rev > host_rev:
            self._apply_hud_from_apk(data)

    def _hud_toggle_ack(self, field, value):
        attr = "_hud_wait_" + field
        pending = getattr(self, attr, None)
        if pending and bool(value) != pending[0] and time.monotonic() < pending[1]:
            return False
        setattr(self, attr, None)
        return True

    def _sync_light_theme_from_apk(self, light: bool) -> None:
        if bool(self.light_theme.get()) == bool(light):
            return
        self._hud_from_apk = True
        try:
            self.light_theme.set(light)
            if self._routes_ready:
                self._save_routes()
            hud_preview.set_light(light)
        finally:
            self._hud_from_apk = False

    def _sync_ui_hidden_from_apk(self, hidden: bool) -> None:
        if bool(self.ui_hidden.get()) == bool(hidden):
            return
        self.ui_hidden.set(hidden)
        if self._routes_ready:
            self._save_routes()

    def _reconcile_hud(self, data: dict) -> None:
        self._hud_need_reconcile = False
        payload = data.get("hudStyle")
        apk_rev = int(payload.get("rev") or 0) if isinstance(payload, dict) else 0
        host_state = hud_preview.live_state(bool(self.light_theme.get()))
        host_rev = int(host_state.get("rev") or 0)
        if apk_rev > host_rev and isinstance(payload, dict):
            self._apply_hud_from_apk(data)
            return
        self._push_light_theme()
        self._push_hud_style()

    def _apply_hud_from_apk(self, data: dict) -> None:
        self._hud_pending = None
        self.bridge.hud_note("已同步音箱上的卡片布局")
        payload = data.get("hudStyle") or {}
        light = bool(data["lightTheme"]) if "lightTheme" in data else bool(self.light_theme.get())
        state = hud_preview.state_from_payload(payload, light)
        current = hud_preview.live_state(light)
        for new, old in zip(state["cards"], current["cards"]):
            if (new["metric"] == old["metric"] == "disks"
                    and "single_disk_metric" in old):
                new["single_disk_metric"] = old["single_disk_metric"]
        state["light"] = light
        self._hud_from_apk = True
        try:
            hud_preview.replace_state(state)
            self._sync_disk_card(state)
            self.light_theme.set(light)
            if self._routes_ready:
                self._save_routes()
        finally:
            self._hud_from_apk = False

    def _start_inject(self, selected=None) -> None:
        if selected is None:
            selected = self._selected_inject()
        if selected is None:
            raise RuntimeError("没有可用的播放设备。请先点刷新，或安装 VB-CABLE。")
        kind, handle, label = selected
        if win_endpoint.is_cable_render(label) or kind == "hidden":
            key = (kind, handle)
            if self._cable_key != key:
                prepared = win_endpoint.prepare_vb_cable()
                self._cable_key = key
                for line in prepared.get("logs") or []:
                    self._log(line)
        if kind == "hidden":
            self.sink.start_hidden_cable(label.replace("  [隐藏]", "").strip())
        else:
            self.sink.start(int(handle))
        rec = win_mic.matching_recording_device(self.sink.device_name)
        rec_name = rec[1] if rec else "CABLE Output"
        self._ui(lambda n=rec_name: self.mic_var.set("请选择： " + n))
        self._log("麦克风已送入: " + self.sink.device_name + "  /  " + label)
        self._log(
            f"注入格式: {self.sink.out_rate}Hz / {self.sink._dtype} / {self.sink.out_channels}ch"
            + (("  " + self.sink.hostapi) if self.sink.hostapi else "")
        )
        self._log("语音软件请选择: " + rec_name)

    def _start_speaker(self, speaker=None, set_default: bool | None = None, inject=None, mic_on: bool | None = None) -> None:
        selected = speaker if speaker is not None else self._selected_speaker()
        if selected is None:
            self._log("没有可环回的播放设备，扬声器通路未打开。可用「音箱试音」检查喇叭。")
            return
        device_id, name = selected
        if inject is None:
            inject = self._selected_inject()
        if set_default is None:
            set_default = bool(self.set_default_spk.get())
        if mic_on is None:
            mic_on = bool(self.mic_enabled.get())
        if mic_on and inject is not None and win_endpoint.is_cable_render(name) and win_endpoint.is_cable_render(inject[2]):
            self._log("警告：扬声器和麦克风都选了 VB-CABLE，微信里会串进系统声音。")
        self.loopback.stop()
        self.play_peak = 0.0
        prepared = win_endpoint.prepare_render_device(device_id)
        for line in prepared.get("logs") or []:
            self._log(line)
        device_id = prepared.get("device_id") or device_id
        if set_default:
            current = win_endpoint.get_default_render()
            if current and current[0] != device_id and self._prev_render is None:
                self._prev_render = current
            if win_endpoint.set_default_render(device_id):
                win_volume.invalidate()
                self._log("已把系统播放切到: " + name)
            else:
                self._log("未能把系统播放切到选中的设备。")
        self.loopback.start(device_id, name, self._on_loopback_pcm)
        self._log("扬声器环回: " + name)

    def _on_loopback_pcm(self, pcm: bytes, muted: bool) -> None:
        silent = muted or (self.volume_sync.get() and self._pc_muted)
        if silent:
            pcm = b"\x00" * len(pcm)
            self.play_peak = 0.0
        else:
            self.play_peak = self.loopback.peak
        self.client.send_play(pcm, muted=silent)

    def _restore_render(self, log: bool = True) -> None:
        self.loopback.stop()
        prev = self._prev_render
        self._prev_render = None
        self.play_peak = 0.0
        if prev:
            if win_endpoint.set_default_render(prev[0]):
                win_volume.invalidate()
                if log:
                    self._log("已恢复系统播放设备: " + prev[1])

    def _pcm_peak(self, pcm: bytes) -> float:
        peak = 0
        for i in range(0, len(pcm) - 1, 2):
            sample = pcm[i] | (pcm[i + 1] << 8)
            if sample >= 32768:
                sample -= 65536
            value = -sample if sample < 0 else sample
            if value > peak:
                peak = value
        return peak / 32768.0

    def _on_speaker_test_tone(self) -> None:
        if not self.connected:
            self.bridge.showerror("请先连接音箱。")
            return
        rate = 48000
        frames = int(rate * 0.7)
        samples = array.array("h")
        for index in range(frames):
            value = int(9000 * math.sin(2.0 * math.pi * 440.0 * index / rate))
            samples.append(value)
            samples.append(value)
        pcm = samples.tobytes()
        step = (rate // 100) * 4

        def _send() -> None:
            for offset in range(0, len(pcm), step):
                if not self.connected:
                    break
                chunk = pcm[offset : offset + step]
                self.play_peak = max(self.play_peak, self._pcm_peak(chunk))
                self.client.send_play(chunk)
                time.sleep(0.01)

        threading.Thread(target=_send, daemon=True).start()
        self._log("已向音箱送出试音。应能从音箱喇叭听到「嘀」。")

    def _on_test_tone(self) -> None:
        if not self.mic_enabled.get():
            self.bridge.showerror("请先勾选「麦克风 → 电脑」，并选好 CABLE Input。")
            return
        try:
            if not self.sink.running():
                self.sink.configure(48000, 1)
                self._start_inject()
            self.sink.play_test_tone()
            self._log("已送出试音。请看语音软件里「CABLE Output」的音量条是否跳动。")
        except Exception as exc:
            self.bridge.showerror(str(exc))
            self._log("试音失败: " + str(exc))

    def _on_gain(self, _value=None) -> None:
        percent = float(self.gain_var.get())
        gain = percent / 100.0
        self.sink.gain = gain
        if gain <= 0:
            self.gain_label_var.set("0%  ·  静音")
        else:
            db = 20.0 * math.log10(gain)
            self.gain_label_var.set(f"{percent:.0f}%  ·  {db:+.1f} dB")
        now = time.monotonic()
        if self.connected and now - self._gain_sent_at > 0.15:
            self._gain_sent_at = now
            self.client.send_control("gain", gain=round(gain, 3))

    def refresh_devices(self) -> None:
        """刷新设备列表（adb / 音频端点 / 磁盘 / 显示器）。

        以前这一整串都在 GUI 线程里跑：`adb devices` 最坏 8 秒超时，端点枚举实测
        约 4.9 秒，合起来点一次按钮界面就定住四五秒（adb 异常时十几秒）。现在全部
        放到工作线程，界面只负责最后填列表。
        """
        if self._refreshing:
            return
        self._refreshing = True
        self._run_in_worker("lx04-refresh", self._gather_everything, self._apply_everything)

    def _gather_everything(self) -> dict:
        devices: list[str] = []
        err = ""
        if self.adb:
            try:
                devices = adb_usb.list_devices(self.adb)
            except Exception as exc:
                err = str(exc)
        data = self._gather_audio_devices(tidy=True)
        data["devices"] = devices
        data["startup_usb"] = ""
        if (self._startup_pending and self.transport.get() == "usb"
                and len(devices) == 1 and ":" not in devices[0]
                and not devices[0].startswith("emulator-")):
            try:
                check = adb_usb._run(self.adb, ["-s", devices[0], "shell", "pm", "path", adb_usb.PKG])
                if check.returncode == 0 and check.stdout.strip().startswith("package:"):
                    data["startup_usb"] = devices[0]
            except (OSError, subprocess.SubprocessError) as exc:
                self._log("未能确认音箱应用: " + str(exc))
        data["err"] = err
        data["disks"] = self._gather_disks()
        data["monitors"] = self._gather_monitors()
        return data

    def _apply_everything(self, data: dict) -> None:
        try:
            if self._closing:
                return
            self.devices = list(data.get("devices") or [])
            labels = (["未找到 adb"] if not self.adb
                      else (self.devices or ["没有 USB 设备（检查数据线 / USB 调试）"]))
            self.device_drop.set_labels(labels)
            selected = self.device_var.get()
            self.device_var.set(selected if selected in self.devices else labels[0])
            if self.adb:
                self._log("USB 设备: " + (", ".join(self.devices) if self.devices else "无"))
                if data.get("err"):
                    self._log("读取 adb 设备失败: " + str(data["err"]))
            # 没有 adb 时也要把音频端点/磁盘/显示器列表填好。
            self._apply_audio_devices(data, log=False)
            self._apply_disks(data.get("disks"))
            self._apply_monitors(data.get("monitors"))
        finally:
            self._refreshing = False
        if self._startup_pending:
            self._startup_pending = False
            self._startup_connect(data.get("startup_usb"))

    def _startup_connect(self, usb_serial):
        if self._closing or self._connecting or self.connected or self._connect_cancelled:
            return
        mode = self.transport.get()
        if mode == "usb":
            ready = usb_serial and self.devices == [usb_serial] and self.device_var.get() == usb_serial
        else:
            ready = bool(self.wifi_ip.get().strip()) and (
                (mode == "wifiadb" and self.adb) or (mode == "wifi" and self.wifi_token.get().strip()))
        if ready:
            self._log("启动后自动连接音箱")
            self.connect(startup=(mode == "wifi"))
        else:
            self._log("未找到唯一可用音箱或缺少连接配置，请从托盘打开窗口手动连接。")

    @property
    def wifi_adb(self) -> bool:
        """走无线 ADB（adb tcpip/connect）——WiFi 下功能与 USB 完全一致。"""
        return self.transport.get() == "wifiadb"

    def _adb_target(self) -> tuple[str, str] | None:
        """当前可用的 (adb, serial)；直连局域网模式返回 None。

        - USB：串口来自设备下拉框。
        - 无线 ADB：串口是 `IP:5555`，其余流程与 USB 完全一样。
        - 直连局域网：没有 adb，依赖数据线的功能全部跳过。
        """
        mode = self.transport.get()
        if mode not in ("usb", "wifiadb") or not self.adb:
            return None
        serial = self._serial or ""
        return (self.adb, serial) if serial else None

    def connect(self, *, startup=False) -> None:
        """连接音箱。

        adb 准备 + 三通道握手全部放到工作线程：本机实测这一步在
        `enable_usb_microphone` 7.9s + `ensure_bridge_running` 15.9s +
        `usb_forward` 8.1s + `_connect_tcp` 18.2s ≈ 50 秒，放在 GUI 线程上
        就是"点一下连接，窗口假死一分钟"。
        """
        if self._connecting or self._closing or self.connected or self._reviving or self._disconnecting:
            return
        self._startup_pending = False
        self._connecting = True
        self._connect_cancelled = False
        self._connect_abort.clear()
        self.headline.configure(text="正在连接…")
        self.detail.configure(text="正在连接音箱，界面可以继续操作")
        threading.Thread(target=self._connect_worker, args=(startup,), daemon=True, name="lx04-connect").start()

    def _connect_worker(self, startup=False) -> None:
        mode = self.transport.get()
        try:
            if mode == "wifiadb":
                serial, detail = self._open_wifi_adb()
            elif mode == "wifi":
                serial, detail = self._open_wifi_lan(startup)
            else:
                serial, detail = self._open_usb()
        except Exception as exc:
            self._ui(lambda e=exc: self._connect_failed(e))
            return
        generation = self.client.generation
        self._ui(lambda: self._connect_done(serial, detail)
                 if self.client.generation == generation else None)

    def _open_usb(self) -> tuple[str, str]:
        """USB：adb 准备 + 端口转发 + 三通道握手（工作线程内执行）。"""
        if not self.adb:
            raise RuntimeError("没有找到内置 adb。请重新打包上位机。")
        serial = self.device_var.get()
        if not self.devices or serial.startswith("没有") or serial.startswith("未找到"):
            raise RuntimeError("没有可用的 USB 设备。请拔掉数据线再插上，并打开 USB 调试。")
        gadget = adb_usb.enable_usb_microphone(self.adb, serial)
        if gadget:
            self._log("USB 功能: " + " ".join(gadget.split()))
        self._log(adb_usb.ensure_bridge_running(self.adb, serial))
        adb_usb.usb_forward(self.adb, serial)
        self._connect_tcp(serial)
        return serial, f"{serial} · USB 数据线"

    def _open_wifi_adb(self) -> tuple[str, str]:
        """无线 ADB：先 adb connect 音箱的 IP，再走与 USB 完全相同的流程。

        Android 8.1 没有无线调试配对，但 `adb tcpip 5555` 从很早就有：插一次线
        激活后 adbd 会一直监听 TCP，直到音箱重启。
        """
        if not self.adb:
            raise RuntimeError("没有找到内置 adb。请重新打包上位机。")
        ip = str(self.wifi_ip.get() or "").strip()
        if not ip:
            raise RuntimeError("请先填写音箱的局域网 IP（音箱「系统设置」里可以看到）。")
        serial = adb_usb.wifi_serial(ip)
        self._log(adb_usb.connect_wifi(self.adb, ip))
        if serial not in adb_usb.list_devices(self.adb):
            # 还没激活过 TCP 模式：如果此刻插着数据线就顺手激活一次。
            usb_devices = [d for d in adb_usb.list_devices(self.adb) if ":" not in d]
            if usb_devices:
                self._log(adb_usb.enable_tcpip(self.adb, usb_devices[0]))
                time.sleep(1.0)
                self._log(adb_usb.connect_wifi(self.adb, ip))
            if serial not in adb_usb.list_devices(self.adb):
                raise RuntimeError(
                    f"{ip} 上的 adb 没有监听 TCP：请先插一次数据线执行 adb tcpip 5555，"
                    "或改用「WiFi · 直连」模式。")
        self._log(f"无线 ADB 已连上 {serial}")
        self._log(adb_usb.ensure_bridge_running(self.adb, serial))
        adb_usb.usb_forward(self.adb, serial)
        self._connect_tcp(serial)
        return serial, f"{serial} · 无线 ADB（不占用数据线）"

    def _open_wifi_lan(self, startup=False) -> tuple[str, str]:
        """直连局域网：不走 adb，三通道直连 + 配对鉴权（工作线程内执行）。"""
        ip = str(self.wifi_ip.get() or "").strip()
        if not ip:
            raise RuntimeError("请先扫描，或填写音箱的局域网 IP。")
        # Network availability may lag behind Windows logon. Only an initial
        # connection error is retryable, never a rejected pairing attempt.
        saved = str(self.wifi_token.get() or "").strip() if startup else ""
        delays = (0, 3, 8, 15, 30) if saved else (0,)
        for i, delay in enumerate(delays):
            if delay:
                self._log(f"启动时尚未连上音箱，{delay} 秒后重试（{i}/{len(delays)-1}）")
                if self._connect_abort.wait(delay):
                    raise RuntimeError("连接已取消")
            if self._closing or self._connect_cancelled:
                raise RuntimeError("连接已取消")
            if saved and (self.transport.get() != "wifi" or self.wifi_ip.get().strip() != ip or
                          self.wifi_token.get().strip() != saved):
                raise RuntimeError("连接设置已更改，已停止启动重试")
            try:
                ok, detail = self._wifi_open(ip, startup_token=saved)
            except ConnectionError:
                if i + 1 == len(delays):
                    raise
                continue
            if not ok:
                raise RuntimeError(detail)
            return "", detail

    def _connect_done(self, serial: str, detail: str) -> None:
        """握手成功后在 GUI 线程收尾（音频通路初始化 + 界面文案）。"""
        if self._connect_cancelled or self._closing:
            self._cancel_connect()
            return
        self._connecting = False
        self._serial = serial
        self._session = True
        # The control socket may have died while the optional channels were
        # opening. Its disconnect event can precede this UI callback.
        if not self.client.alive or self.client.sock is None:
            self.headline.configure(text="连接中断，正在重连…")
            self._begin_revive()
            return
        self.connected = True
        try:
            self._start_session()
        except Exception as exc:
            self._log("音频通路初始化失败: " + str(exc))
        self.headline.configure(
            text="空闲中，可呼出小爱" if self._xiaoai_idle else self._link_label()
        )
        self.detail.configure(text=detail)

    def _start_session(self) -> None:
        """两条传输方式共用的连接后初始化。"""
        self._push_audio_controls()
        self._xiaoai_held = False
        self._yield_gate.reset(False)
        if self.mic_enabled.get():
            self._apply_mic_route()
        else:
            self._apk_mic = False
            self.client.send_control("stop_mic")
            self._log("麦克风通路已关闭。")
        self._on_gain()
        self.client.send_control("gain", gain=round(self.sink.gain, 3))
        self._spawn_stats(force=True)
        self._push_upside_down()
        self._push_sys_rotation()
        self._push_ui_hidden()
        self._begin_hud_reconcile()
        # 告诉音箱这次走的是什么链路：无线 ADB 时数据线是拔掉的，
        # 音箱只看 USB 就会显示"USB 未连接"。
        self.client.send_control("link", via=self.transport.get())
        if self.spk_enabled.get():
            self._apply_speaker_route()
        else:
            self._log("扬声器通路已关闭。可用「音箱试音」检查喇叭。")
        # 必须放在切换默认播放设备之后：win_volume 拿到的是"当前默认设备"的音量接口，
        # 先读会缓存到旧设备上（拖任务栏音量音箱没反应、拖到 0 也不静音）。
        if self.volume_sync.get():
            self._push_pc_volume(force=True)
        self._sync_toast_mirror()

    def _connect_failed(self, exc: Exception, serial: str = "") -> None:
        if self._connect_cancelled or self._closing:
            self._cancel_connect()
            return
        self._connecting = False
        self._session = False
        self.connected = False
        self._restore_render()
        try:
            self.client.close()
        except Exception:
            pass
        try:
            self.toast.stop()
        except Exception:
            pass
        try:
            self.hw.stop(self.adb, serial)
        except Exception:
            pass
        if self.transport.get() != "wifi" and self.adb:
            try:
                adb_usb.release_speaker_mic(self.adb, serial)
            except Exception:
                pass
        if self.root.window.isVisible():
            self.bridge.showerror(str(exc))
        self._log("连接失败: " + str(exc))
        self.headline.configure(text="连接失败")
        self.detail.configure(text="无法连接到 LX04。")

    def _cancel_connect(self) -> None:
        # 保持忙状态直到迟到的连接清理完，避免误关下一次连接。
        def finished() -> None:
            self._connecting = False
            if not self._closing:
                if not self._disconnecting:
                    self.headline.configure(text="已断开")
                    self.detail.configure(text="可以重新点连接。")
                self.bridge.connectedChanged.emit()

        def cleanup() -> None:
            try:
                self._shutdown_work()
            finally:
                self._ui(finished)

        threading.Thread(target=cleanup, daemon=True, name="lx04-cancel-connect").start()

    def _wifi_open(self, ip: str, *, startup_token="") -> tuple[bool, str]:
        """连上三条 TCP 通道并完成局域网鉴权，返回 (是否成功, 说明)。"""
        token = startup_token or str(self.wifi_token.get() or "").strip()
        code = "" if startup_token else str(self.wifi_code.get() or "").strip()
        if not token and not code:
            return False, "还没有配对：请在音箱上开启 WiFi 配对模式，再填 IP 与配对码。"
        attempts: list[tuple[str, str]] = []
        if token:
            attempts.append(("token", token))
        if code:
            attempts.append(("code", code))
        last = ""
        for kind, secret in attempts:
            try:
                self.client.connect(ip, protocol.PORT)
            except Exception as exc:
                if startup_token and isinstance(exc, OSError):
                    raise ConnectionError(f"连不上 {ip}:{protocol.PORT}（{exc}）") from exc
                return False, f"连不上 {ip}:{protocol.PORT}（{exc}）"
            try:
                self._wifi_auth(kind, secret)
            except Exception as exc:
                # 鉴权失败时音箱会立刻关闭连接，换下一种凭据重连再试。
                last = str(exc)
                continue
            try:
                self.client.connect_video(ip, protocol.VIDEO_PORT)
            except Exception:
                pass
            toast_ok = False
            for toast_try in range(4):
                if self.client.connect_toast(ip, protocol.TOAST_PORT):
                    toast_ok = True
                    break
                time.sleep(0.12 * (toast_try + 1))
            self._log("系统弹窗走独立通道 17892" if toast_ok
                      else "系统弹窗通道 17892 未接通，暂走 17890")
            return True, f"WiFi 已连接 {ip}" + ("（免配对码）" if kind == "token" else "（已配对）")
        return False, last or "WiFi 连接失败"

    def _wifi_auth(self, kind: str, secret: str) -> None:
        """在刚连上的 17890 通道上完成首帧鉴权；失败抛异常。"""
        wait = threading.Event()
        self._wifi_auth_result = {}
        self._wifi_auth_wait = wait
        try:
            fields = {"token" if kind == "token" else "code": secret,
                      "name": socket.gethostname()}
            self.client.send_control("wifi_auth", **fields)
            if not wait.wait(8.0):
                raise RuntimeError("音箱没有回应配对校验，请确认已开启 WiFi 配对模式")
            result = dict(self._wifi_auth_result)
        finally:
            self._wifi_auth_wait = None
        if not result.get("ok"):
            if kind == "token":
                raise RuntimeError("配对令牌已失效，需要用配对码重新配对")
            raise RuntimeError("配对码不正确，请照音箱屏幕上显示的重填")
        fresh = str(result.get("token") or "")
        if fresh:
            self.wifi_token.set(fresh)
            self._save_routes()

    def _connect_tcp(self, serial: str) -> None:
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                if attempt:
                    self._log(adb_usb.ensure_bridge_running(self.adb, serial))
                    adb_usb.usb_forward(self.adb, serial)
                    time.sleep(0.35 * attempt)
                self.client.connect("127.0.0.1", protocol.PORT)
                try:
                    self.client.connect_video("127.0.0.1", protocol.VIDEO_PORT)
                except Exception:
                    pass
                toast_ok = False
                for toast_try in range(4):
                    if self.client.connect_toast("127.0.0.1", protocol.TOAST_PORT):
                        toast_ok = True
                        break
                    time.sleep(0.12 * (toast_try + 1))
                if toast_ok:
                    self._log("系统弹窗走独立通道 17892")
                else:
                    self._log("系统弹窗通道 17892 未接通，暂走 17890")
                return
            except Exception as exc:
                last_err = exc
        raise last_err if last_err else RuntimeError("无法连上音箱后台服务")

    def disconnect(self) -> None:
        if self._disconnecting:
            return
        # _shutdown_work owns shared sockets and display resources. Do not
        # admit a new session until the worker has finished releasing them.
        self._disconnecting = True
        self._connect_cancelled = True
        self._connect_abort.set()
        self._stop_xiaoai_watch()
        self._session = False
        self.connected = False
        self._xiaoai_idle = False
        self._usb_link = None
        self._mirror_logged = False
        self._toast_logged = False
        self._stats_logged = False
        if not self._closing:
            self.headline.configure(text="正在断开…")
            self._draw_meter("mic", 0)
            self._draw_meter("spk", 0)

        def finished():
            self._disconnecting = False
            if not self._closing:
                if not self._connecting:
                    self.headline.configure(text="已断开")
                    self.detail.configure(text="可以重新点连接。")
                self.bridge.connectedChanged.emit()

        def cleanup():
            try:
                self._shutdown_work()
            finally:
                self._ui(finished)

        threading.Thread(target=cleanup, daemon=True, name="lx04-disc").start()

    def _shutdown_work(self) -> None:
        # 每一步各自兜底：以前用一个大 try 包住，hw.stop() 一抛异常就会跳过
        # sink/渲染恢复，把系统默认播放设备永久留在 CABLE 上（电脑没声音）。
        def step(fn, *args, **kwargs) -> None:
            try:
                fn(*args, **kwargs)
            except Exception as exc:
                if not self._closing:
                    self._log(f"清理步骤失败（{getattr(fn, '__name__', fn)}）: {exc}")

        with self._stop_lock:
            step(self.client.close)
            step(self.hw.stop, *self._hw_stop_args())
            step(self.sink.stop)
            step(self._restore_render, log=not self._closing)
            step(self.mirror.stop)
            step(self._pause_desktop)
            step(self.toast.stop)
            target = self._adb_target()
            if target:
                try:
                    msg = adb_usb.release_speaker_mic(target[0], target[1])
                    self._xiaoai_held = False
                    if not self._closing:
                        self._log(msg)
                except Exception as exc:
                    if not self._closing:
                        self._log("恢复小爱麦失败: " + str(exc))
            if self._closing and self._adb_target():
                step(adb_usb.kill_server, self.adb)

    def _on_close(self, force: bool = False) -> None:
        if _close_goes_to_tray(self._closing, force, bool(self.minimize_to_tray.get())):
            self._hide_to_tray()
            return
        self._closing = True
        self._touch.close()
        self._connect_abort.set()
        self._pause_desktop()
        self._connect_cancelled = True
        self._stop_xiaoai_watch()
        self._session = False
        self.connected = False
        # 立刻放掉单实例互斥体：否则"关掉后马上再打开"的新实例会静默退出。
        _release_single_instance()
        self._tray_remove()
        if getattr(self, "bridge", None) is not None and getattr(self.bridge, "_hud_win", None) is not None:
            try:
                self.bridge._hud_win.close()
            except Exception:
                pass
        hud_preview.close_session()
        hud_preview.shutdown_tk()
        self._hud_tk = None
        try:
            self.root.withdraw()
            self.root.update_idletasks()
        except Exception:
            pass
        threading.Thread(target=self._shutdown_work, daemon=False, name="lx04-quit").start()
        self.root.destroy()

    def _tray_load_icon(self) -> int:
        if self._tray_icon:
            return self._tray_icon
        ico = assets_dir() / "app-icon.ico"
        if ico.is_file():
            handle = _user32.LoadImageW(None, str(ico), _IMAGE_ICON, 16, 16, _LR_LOADFROMFILE)
            if handle:
                self._tray_icon = int(handle)
                self._tray_icon_owned = True
                return self._tray_icon
        small = (wintypes.HICON * 1)()
        n = _shell32.ExtractIconExW(str(Path(sys.executable).resolve()), 0, None, small, 1)
        if n:
            self._tray_icon = int(small[0] or 0)
            self._tray_icon_owned = bool(self._tray_icon)
        if not self._tray_icon:
            self._tray_icon = int(_user32.LoadIconW(None, _IDI_APPLICATION) or 0)
            self._tray_icon_owned = False
        return self._tray_icon

    def _tray_ensure_hwnd(self) -> bool:
        if self._tray_hwnd:
            return True
        hinst = _kernel32.GetModuleHandleW(None)
        wc = _WNDCLASSW()
        wc.lpfnWndProc = _TRAY_CLASS_PROC
        wc.hInstance = hinst
        wc.lpszClassName = _TRAY_CLASS
        if not _user32.RegisterClassW(ctypes.byref(wc)):
            if ctypes.GetLastError() != _ERROR_CLASS_ALREADY_EXISTS:
                return False
        global _TRAY_APP
        _TRAY_APP = self
        hwnd = _user32.CreateWindowExW(
            _WS_EX_TOOLWINDOW, _TRAY_CLASS, "LX04 Tray", _WS_POPUP,
            -32000, -32000, 1, 1, None, None, hinst, None,
        )
        if not hwnd:
            _TRAY_APP = None
            return False
        self._tray_hwnd = int(hwnd)
        return True

    def _tray_on_msg(self, hwnd, msg, wparam, lparam):
        if msg == _TASKBAR_CREATED:
            self._tray_shown = False
            self._tray_add()
            return 0
        if msg != _WM_TRAY or int(hwnd) != int(self._tray_hwnd):
            return None
        kind = _tray_kind(int(lparam) & 0xFFFF)
        if not kind:
            return 0
        now = time.monotonic()
        if kind == self._tray_last_kind and now - self._tray_last_at < 0.4:
            return 0
        self._tray_last_kind = kind
        self._tray_last_at = now
        if kind == "menu":
            self._show_tray_menu()
        elif kind == "open":
            if self._host_hwnd:
                _user32.ShowWindow(self._host_hwnd, _SW_RESTORE)
                _user32.SetForegroundWindow(self._host_hwnd)
            self.root.after(0, self._restore_from_tray)
        return 0

    def _cancel_tray_restore(self) -> None:
        after_id = self._tray_restore_after
        self._tray_restore_after = None
        if after_id is not None:
            try:
                self.root.after_cancel(after_id)
            except Exception:
                pass

    def _tray_ping(self) -> None:
        if self._closing or not self._tray_hwnd:
            return
        nid = self._tray_nid()
        if _shell32.Shell_NotifyIconW(_NIM_MODIFY, ctypes.byref(nid)):
            self._tray_shown = True
            return
        self._tray_shown = False
        self._tray_add()

    def _tray_nid(self) -> _NOTIFYICONDATAW:
        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = self._tray_hwnd
        nid.uID = 1
        nid.uFlags = _NIF_MESSAGE | _NIF_ICON | _NIF_TIP
        nid.uCallbackMessage = _WM_TRAY
        nid.hIcon = self._tray_load_icon()
        nid.szTip = _HOST_TITLE
        return nid

    def _tray_add(self) -> bool:
        if self._tray_shown:
            return True
        if not self._tray_ensure_hwnd():
            return False
        nid = self._tray_nid()
        ok = bool(_shell32.Shell_NotifyIconW(_NIM_ADD, ctypes.byref(nid)))
        if not ok:
            ok = bool(_shell32.Shell_NotifyIconW(_NIM_MODIFY, ctypes.byref(nid)))
        self._tray_shown = ok
        if not ok:
            self._tray_remove()
        return ok

    def _tray_remove(self) -> None:
        global _TRAY_APP
        self._cancel_tray_restore()
        if self._tray_shown and self._tray_hwnd:
            try:
                _shell32.Shell_NotifyIconW(_NIM_DELETE, ctypes.byref(self._tray_nid()))
            except Exception:
                pass
        self._tray_shown = False
        if self._tray_hwnd:
            try:
                _user32.DestroyWindow(self._tray_hwnd)
            except Exception:
                pass
            self._tray_hwnd = 0
        if _TRAY_APP is self:
            _TRAY_APP = None
        if self._tray_icon and self._tray_icon_owned:
            try:
                _user32.DestroyIcon(self._tray_icon)
            except Exception:
                pass
        self._tray_icon = 0
        self._tray_icon_owned = False

    def _hide_to_tray(self) -> None:
        try:
            self._host_hwnd = int(self.root.winfo_id())
        except Exception:
            self._host_hwnd = 0
        if not self._tray_add():
            self._log("无法创建托盘图标，保留主窗口")
            _show_host_window(self.root.window)
            return
        try:
            self.root.withdraw()
        except Exception:
            pass
        self._log("已最小化到托盘。右键选“打开”或左键可恢复窗口。")

    def _restore_from_tray(self) -> None:
        self._tray_restore_after = None
        if self._closing or self._tray_menu_open:
            return
        if time.monotonic() < self._tray_ignore_open_until:
            return
        try:
            if self._host_hwnd:
                _user32.ShowWindow(self._host_hwnd, _SW_RESTORE)
                _user32.SetForegroundWindow(self._host_hwnd)
            _show_host_window(self.root.window)
            self._log("已打开窗口")
        except Exception as exc:
            self._log("恢复窗口失败: " + str(exc))

    def _show_tray_menu(self) -> None:
        if self._closing or self._tray_menu_open:
            return
        self._cancel_tray_restore()
        menu = _user32.CreatePopupMenu()
        if not menu:
            return
        cmd = 0
        owner = 0
        self._tray_menu_open = True
        try:
            _user32.AppendMenuW(menu, _MF_STRING, _TRAY_OPEN, "打开")
            _user32.AppendMenuW(menu, _MF_STRING, _TRAY_QUIT, "退出")
            pt = _POINT()
            _user32.GetCursorPos(ctypes.byref(pt))
            owner = _user32.CreateWindowExW(
                _WS_EX_TOOLWINDOW | _WS_EX_TOPMOST, _TRAY_CLASS, "", _WS_POPUP,
                pt.x, pt.y, 1, 1, None, None, _kernel32.GetModuleHandleW(None), None,
            )
            if owner:
                _user32.ShowWindow(owner, _SW_SHOW)
                _user32.SetForegroundWindow(owner)
            owner_hwnd = owner or self._tray_hwnd
            cmd = int(_user32.TrackPopupMenu(
                menu,
                _TPM_RIGHTBUTTON | _TPM_BOTTOMALIGN | _TPM_RETURNCMD,
                pt.x, pt.y, 0, owner_hwnd, None,
            ) or 0)
            if owner:
                _user32.PostMessageW(owner, _WM_NULL, 0, 0)
        finally:
            if owner:
                try:
                    _user32.DestroyWindow(owner)
                except Exception:
                    pass
            _user32.DestroyMenu(menu)
            self._tray_menu_open = False
            self._cancel_tray_restore()
            self._tray_ignore_open_until = time.monotonic() + 0.3
        if cmd == _TRAY_OPEN:
            self._tray_ignore_open_until = 0.0
            self._restore_from_tray()
        elif cmd == _TRAY_QUIT:
            self._on_close(force=True)

    def _begin_revive(self) -> None:
        if (self._reviving or not self._session or self.connected or self._closing
                or self._connecting or self._connect_cancelled or self._disconnecting):
            return
        self._reviving = True
        self.bridge.connectedChanged.emit()
        threading.Thread(target=self._revive_worker, daemon=True).start()

    def _revive_cancelled(self):
        self._reviving = False
        if not self._closing:
            self.bridge.connectedChanged.emit()

    def _revive_worker(self) -> None:
        last_err = "unknown"
        try:
            for attempt in range(8):
                if not self._session:
                    self._ui(self._revive_cancelled)
                    return
                try:
                    if self.transport.get() == "wifi":
                        ok, detail = self._wifi_open(str(self.wifi_ip.get() or "").strip())
                        if not ok:
                            raise RuntimeError(detail)
                        self.root.after(0, lambda d=detail: self._log(d))
                    elif self.wifi_adb:
                        ip = str(self.wifi_ip.get() or "").strip()
                        adb_usb.connect_wifi(self.adb, ip)
                        serial = adb_usb.wifi_serial(ip)
                        if serial not in adb_usb.list_devices(self.adb):
                            raise RuntimeError(f"{ip} 上的 adb 不可达（音箱可能重启过，需要插一次线）")
                        self._serial = serial
                        adb_usb.ensure_bridge_running(self.adb, serial)
                        adb_usb.usb_forward(self.adb, serial)
                        self.client.connect("127.0.0.1", protocol.PORT)
                        try:
                            self.client.connect_video("127.0.0.1", protocol.VIDEO_PORT)
                        except Exception:
                            pass
                        for toast_try in range(4):
                            if self.client.connect_toast("127.0.0.1", protocol.TOAST_PORT):
                                break
                            time.sleep(0.12 * (toast_try + 1))
                        self.root.after(0, lambda s=serial: self._log("无线 ADB 重连成功 " + s))
                    else:
                        serial = self._serial
                        status = adb_usb.ensure_bridge_running(self.adb, serial)
                        self.root.after(0, lambda s=status: self._log(s))
                        try:
                            if self.mic_enabled.get() and self._xiaoai_held:
                                adb_usb.take_speaker_mic(self.adb, serial)
                        except Exception:
                            pass
                        adb_usb.usb_forward(self.adb, serial)
                        time.sleep(0.4)
                        if not self._session:
                            self._ui(self._revive_cancelled)
                            return
                        self.client.connect("127.0.0.1", protocol.PORT)
                        try:
                            self.client.connect_video("127.0.0.1", protocol.VIDEO_PORT)
                        except Exception:
                            pass
                        for toast_try in range(4):
                            if self.client.connect_toast("127.0.0.1", protocol.TOAST_PORT):
                                break
                            time.sleep(0.12 * (toast_try + 1))
                    if not self._session:
                        self.client.close()
                        self._ui(self._revive_cancelled)
                        return
                    if not self.client.alive or self.client.sock is None:
                        # Count an interrupted handshake against the existing
                        # retry budget, not as a successful new session.
                        raise ConnectionError("恢复连接时主通道已断开")
                    generation = self.client.generation
                    self.root.after(0, lambda: self._on_revived()
                                    if self.client.generation == generation else None)
                    return
                except Exception as exc:
                    last_err = str(exc)
                    n = attempt + 1
                    self.root.after(0, lambda e=last_err, n=n: self._log(f"拉起失败 ({n}/8): {e}"))
                    if self._connect_abort.wait(min(6.0, 0.45 * (2 ** attempt))):
                        self._ui(self._revive_cancelled)
                        return
            self.root.after(0, lambda: self._revive_gave_up(last_err))
        except Exception as exc:
            self.root.after(0, lambda e=str(exc): self._revive_gave_up(e))

    def _on_revived(self) -> None:
        if not self._session:
            self._revive_cancelled()
            return
        self._reviving = False
        if not self.client.alive or self.client.sock is None:
            self._begin_revive()
            return
        self.connected = True
        self.headline.configure(
            text="空闲中，可呼出小爱" if self._xiaoai_idle else self._link_label()
        )
        self.detail.configure(text="后台服务已恢复，音箱窗口无需打开。")
        self._log("已重新拉起音箱后台服务（未打开窗口）")
        try:
            self._push_audio_controls()
            if self.mic_enabled.get():
                self._apply_mic_route()
            else:
                self._apk_mic = False
                self.client.send_control("stop_mic")
            self._on_gain()
            self.client.send_control("gain", gain=round(self.sink.gain, 3))
            self.client.send_control("link", via=self.transport.get())
            if self.spk_enabled.get() and not self.loopback.running():
                self._apply_speaker_route()
            if self.volume_sync.get():
                self._push_pc_volume(force=True)
            self._spawn_stats(force=True)
            self._push_upside_down()
            self._push_sys_rotation()
            self._push_ui_hidden()
            self._begin_hud_reconcile()
        except Exception as exc:
            self._log("重连后恢复通路失败: " + str(exc))
        self._sync_toast_mirror()

    def _revive_gave_up(self, err: str) -> None:
        if self._closing or not self._session or self.connected:
            self._revive_cancelled()
            return
        self._reviving = False
        self._stop_xiaoai_watch()
        # 注意：不要清 _session。以前清掉之后永远不再自动重连，用户必须手动点连接；
        # 现在保持会话，30 秒后再来一轮（用户点「断开」才会真正结束）。
        self.connected = False
        self._xiaoai_idle = False
        self.hw.stop(self.adb, self._serial)
        self.sink.stop()
        self._restore_render()
        self.mirror.stop()
        self._pause_desktop()
        self._mirror_logged = False
        self.toast.stop()
        self._toast_logged = False
        if self.adb and self._serial:
            try:
                adb_usb.release_speaker_mic(self.adb, self._serial)
            except Exception:
                pass
            self._xiaoai_held = False
        self._log("无法拉起后台服务: " + err)
        if self._session and not self._closing:
            self.headline.configure(text="与音箱断开，等待恢复")
            self.detail.configure(text="30 秒后自动重试，也可立即重试或停止重连。")
            generation = self.client.generation
            self.root.after(30_000, lambda: self._begin_revive()
                            if self.client.generation == generation else None)
            self._log("30 秒后自动重试拉起")
        else:
            self.headline.configure(text="已断开")
            self.detail.configure(text="点「连接」重新连接。")
        self._draw_meter("mic", 0)
        self._draw_meter("spk", 0)

    def _apply_mute_headline(self, mic_muted: bool, spk_muted: bool, recording: bool) -> None:
        mic_muted = mic_muted and recording
        if mic_muted and spk_muted:
            self.headline.configure(text="音箱麦克风和扬声器已静音")
        elif mic_muted:
            self.headline.configure(text="音箱麦克风已静音")
        elif spk_muted:
            self.headline.configure(text="音箱扬声器已静音")
        elif self.connected:
            if self._xiaoai_idle:
                self.headline.configure(text="空闲中，可呼出小爱")
            elif self.hw.running():
                self.headline.configure(text="正在把 LX04 硬件麦送给语音软件")
            elif recording:
                self.headline.configure(text="正在把 LX04 麦克风送给语音软件")
            else:
                self.headline.configure(text=self._link_label())

    def _on_bridge_event(self, kind: str, data) -> None:
        if kind == "desktop_touch":
            self._touch.receive(*data)
            return
        if kind == "disconnected":
            self._touch.reset()
        if kind == "video_ack":
            self.mirror.note_ack(data)
            return
        if kind == "event":
            data = data if isinstance(data, dict) else {}
            cmd = str(data.get("cmd") or "")
            if cmd == "desktop_touch":
                return  # A toast channel cannot submit desktop input.
            if cmd == "wifi_auth":
                # 局域网鉴权结果：唤醒正在等待的 _wifi_auth()。
                self._wifi_auth_result = data
                wait = self._wifi_auth_wait
                if wait is not None:
                    wait.set()
                return
            if cmd == "toast_ack":
                title = str(data.get("title") or "")
                if data.get("on"):
                    self._on_toast_log("音箱已显示弹窗" + (("「" + title + "」") if title else ""))
                else:
                    self._on_toast_log("音箱已退出弹窗页")
                return
            if cmd == "toast_dismiss":
                self._toast_logged = False
                try:
                    self.client.send_toast("toast_overlay", on=False)
                except Exception:
                    pass
                self.mirror.resume()
            self.toast.handle_event(data)
            return
        generation = self.client.generation
        self.root.after(0, lambda: self._handle_event(kind, data)
                        if self.client.generation == generation and not self._closing else None)

    def _handle_event(self, kind: str, data) -> None:
        if kind == "hello":
            rate = int(data.get("sampleRate") or 48000)
            if (
                not self.hw.running()
                and self.mic_enabled.get()
                and self._apk_mic
            ):
                self.sink.configure(rate, 1)
                if not self.sink.running():
                    try:
                        self._start_inject()
                    except Exception as exc:
                        self._log("音频输出失败: " + str(exc))
            model = data.get("model") or "LX04"
            source = data.get("audioSource") or ""
            apk = str(data.get("apkVersion") or "").strip()
            apk_label = ("v" + apk.lstrip("vV")) if apk else ""
            title = f"已连接 {model}" + (f"  {apk_label}" if apk_label else "")
            if self._xiaoai_idle:
                title += "  ·  可呼出小爱"
            self.headline.configure(text=title)
            self.detail.configure(text=f"Android {data.get('android', '?')} · {self._link_label()}")
            self._log(f"HELLO {data}")
            if apk_label:
                self._log("音箱 APK: " + apk_label)
            if self.hw.running():
                self._log("音频来自音箱硬件麦 48 kHz，不走 APK AudioRecord")
            elif self._xiaoai_idle:
                self._log("空闲交还小爱麦，未占用音箱收音")
            elif self._apk_mic and self.mic_enabled.get():
                if source:
                    self._log("音箱采集源: " + str(source))
                self._log(f"按单声道 {rate} Hz 接收音箱 PCM")
        elif kind == "audio":
            if self._xiaoai_idle or self.hw.running() or not self._apk_mic:
                return
            if self.sink.running():
                self.sink.push(data.payload, muted=data.muted)
        elif kind == "status":
            self._on_hud_status(data)
            self._on_hud_bg_status(data)
            if "screenMirror" in data:
                self._desktop_status(data)
            if "volume" in data:
                try:
                    self._apply_speaker_volume(float(data.get("volume") or 0))
                except (TypeError, ValueError):
                    pass
            fallback = bool(data.get("muted"))
            mic_muted = bool(data["micMuted"]) if "micMuted" in data else fallback
            spk_muted = bool(data["spkMuted"]) if "spkMuted" in data else fallback
            if "usbConnected" in data:
                self._usb_link = bool(data.get("usbConnected"))
            self.loopback.muted = spk_muted
            if self.loopback.error:
                self._log("扬声器环回: " + self.loopback.error)
                self.loopback.error = ""
            hardware = self.hw.running()
            if hardware:
                self.hw.muted = mic_muted
            app_mic = (self._apk_mic and not hardware and self.mic_enabled.get()
                       and not self._xiaoai_idle and bool(data.get("recording", True)))
            rate = int(data.get("sampleRate") or 0)
            if (
                app_mic and rate
                and self.sink.running()
                and abs(rate - self.sink.sample_rate) >= 50
            ):
                self.sink.configure(rate, 1)
                try:
                    self._start_inject()
                    self._log(f"音箱采样率变为 {rate} Hz，已重开注入")
                except Exception as exc:
                    self._log("按新采样率打开注入失败: " + str(exc))
            if not hardware:
                self.sink.peak = min(1.0, float(data.get("level") or 0) * self.sink.gain) if app_mic else 0.
            details = [self._link_label()]
            if hardware or app_mic:
                details.append("硬件麦 48 kHz" if hardware else "音箱应用麦克风")
                details.append("麦静音" if mic_muted else f"拾音中 · 电平 {self.sink.peak:.2f}")
                if app_mic:
                    details.append(f"丢帧 {data.get('dropped', 0)}")
            elif not self.mic_enabled.get():
                details.append("麦克风传输已关闭")
            elif self._xiaoai_idle:
                details.append("麦克风已交还小爱")
            else:
                details.append("麦克风未开始采集")
            if spk_muted:
                details.append("扬声器静音")
            elif self.spk_enabled.get():
                details.append(f"扬声器电平 {float(data.get('playLevel', self.play_peak) or 0):.2f}")
            self.detail.configure(text=" · ".join(details))
            self._apply_mute_headline(mic_muted, spk_muted, hardware or app_mic)
            if self.sink.callback_error:
                self._log("音频回调: " + self.sink.callback_error)
                self.sink.callback_error = ""
        elif kind == "error":
            self._log("链路错误: " + str(data))
        elif kind == "disconnected":
            self.connected = False
            self.mirror.stop()
            self._pause_desktop()
            self._mirror_logged = False
            self.toast.stop()
            self._toast_logged = False
            self._draw_meter("mic", 0)
            self._draw_meter("spk", 0)
            if not self._session:
                return
            if self._reviving:
                return
            self.headline.configure(text="与音箱断开，正在重连…")
            self.detail.configure(text="正在自动恢复连接，请稍候。")
            self._log("与音箱 TCP 断开，正在重连")
            self._begin_revive()

    def _tick(self) -> None:
        # 整个函数体都要兜底：以前只有"重新挂定时器"那一句在 try 里，
        # 中途任何一次异常都会让 80ms 心跳永久停摆（电平条不动、音量同步失效、
        # 状态栏不再更新），而且没有任何日志。
        visible = True
        try:
            if self._closing:
                return
            if _poll_activate_event():
                try:
                    _show_host_window(self.root.window)
                    self._log("已切换到正在运行的上位机")
                except Exception:
                    pass
            # 托盘/最小化时这些 QML 更新看不见，跳过可以省掉大部分重绘开销。
            visible = True
            try:
                visible = bool(self.root.window.isVisible())
            except Exception:
                visible = True
            spk = self.loopback.peak if self.loopback.running() else self.play_peak
            if visible:
                self._draw_meter("mic", self.sink.peak if self.connected else 0)
                self._draw_meter("spk", spk if self.connected else 0)
            if not self.loopback.running():
                self.play_peak *= 0.82
            # win_volume 修好后单次读取只要 0.04ms（原 56.9ms），240ms 轮询的代价可以忽略。
            self._vol_ticks += 1
            if self._vol_ticks >= 3:
                self._vol_ticks = 0
                self._push_pc_volume()
            self._stats_ticks += 1
            self._expire_stats()
            if self._stats_ticks >= (12 if visible else 5):
                self._stats_ticks = 0
                self._spawn_stats()
            self._poll_desktop()
            if self.mirror.error:
                self._log("屏幕镜像: " + self.mirror.error)
                self.mirror.error = ""
            if self.mirror.running() and self.mirror.frames and not self._mirror_logged:
                self._mirror_logged = True
                if self._viewing_desktop:
                    self._desktop_attempt = 0
                self._log("屏幕镜像已出画面: " + (self.mirror.title or self.monitor_var.get()))
            if self.toast.error:
                self._log("系统弹窗: " + self.toast.error)
                self.toast.error = ""
            if self._tray_hwnd and time.monotonic() - self._tray_ping_at > 3:
                self._tray_ping_at = time.monotonic()
                self._tray_ping()
            if visible:
                self.bridge.sync_screen()
        except Exception as exc:
            try:
                self._log("心跳异常（已继续运行）: " + repr(exc))
            except Exception:
                pass
        finally:
            if not self._closing:
                try:
                    self.root.after(80 if visible else 200, self._tick)
                except Exception:
                    pass

    def _draw_meter(self, which: str, level: float) -> None:
        if which == "mic":
            self.bridge.set_levels(level, self.bridge._spk_level)
        else:
            self.bridge.set_levels(self.bridge._mic_level, level)

    def _log(self, line: str) -> None:
        if self._closing:
            return
        if threading.current_thread() is not threading.main_thread():
            self._ui(lambda l=line: self._log(l))
            return
        stamp = time.strftime("%H:%M:%S")
        self.log.insert("end", f"{stamp}  {_log_level(line)}  {line}\n")
        self.log.see("end")


def _log_level(line: str) -> str:
    low = line.lower()
    if any(key in line for key in ("失败", "错误", "无法")) or "error" in low:
        return "ERROR"
    if any(key in line for key in ("警告", "未接通", "未找到", "未安装", "未打开")) or "warn" in low:
        return "WARN"
    return "INFO"


def _autostart_command() -> str:
    exe = str(Path(sys.executable).resolve())
    if getattr(sys, "frozen", False):
        return f'"{exe}"'
    return f'"{exe}" "{Path(__file__).resolve()}"'


def _autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            value, _typ = winreg.QueryValueEx(key, _RUN_NAME)
        return bool(str(value or "").strip())
    except OSError:
        return False


def _set_autostart(on: bool) -> None:
    key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY)
    try:
        if on:
            winreg.SetValueEx(key, _RUN_NAME, 0, winreg.REG_SZ, _autostart_command())
        else:
            try:
                winreg.DeleteValue(key, _RUN_NAME)
            except FileNotFoundError:
                pass
    finally:
        key.Close()


def _login_settings(mode=None, delay=0):
    if mode not in (None, "off", "regular", "task"):
        raise ValueError("未知启动方式")
    task = startup_task.LogonTask()
    planned, seconds, outdated = task.status()
    regular = _autostart_enabled()
    if mode == "task":
        # Verify registration before removing the old Run value.
        task.enable(delay)
        if regular:
            _set_autostart(False)
    elif mode == "regular":
        _set_autostart(True)
        if planned:
            try:
                task.disable()
            except Exception:
                if not regular:
                    _set_autostart(False)
                raise
    elif mode == "off":
        if planned:
            task.disable()
        if regular:
            _set_autostart(False)
    if mode is not None:
        planned, seconds, outdated = task.status()
        regular = _autostart_enabled()
        if planned != (mode == "task") or regular != (mode == "regular"):
            raise RuntimeError("启动设置未生效，请刷新后重试")
    repair = planned and (outdated or regular)
    if repair:
        message = "启动路径已变更或有重复启动项，请应用设置修复。"
    elif planned:
        message = f"登录后延迟 {seconds} 秒启动" if seconds else "登录后立即启动"
    else:
        message = "通过 Windows 常规启动项启动" if regular else "已关闭自动启动"
    return dict(mode="task" if planned else "regular" if regular else "off",
                delay=min(seconds, startup_task.MAX_SECONDS), repair=repair, message=message)


def _close_goes_to_tray(closing: bool, force: bool, enabled: bool) -> bool:
    return (not force) and (not closing) and enabled


def _pick_label(labels: list[str], saved: str, fallback: str | None) -> str:
    if saved and saved in labels:
        return saved
    if saved:
        key = saved.split("  [")[0].strip().lower()
        for label in labels:
            if label.split("  [")[0].strip().lower() == key:
                return label
            if key and key in label.lower():
                return label
    if fallback and fallback in labels:
        return fallback
    return labels[0] if labels else ""


def main() -> None:
    if "--test-nvenc" in sys.argv[1:]:
        from avc_stream import Encoder, av
        codec = Encoder("高清")
        raw = av.VideoFrame(800,480,"bgra")
        raw.planes[0].update(bytes(800*480*4))
        packet = codec.encode(raw)
        raise SystemExit(0 if len(packet) > 20 else 2)
    scheduled = startup_task.ARG in sys.argv[1:]
    if not _claim_single_instance(activate=not scheduled):
        if not scheduled:
            _activate_running_host()
        return
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtWidgets import QApplication

    apply_fluent_style()
    qapp = QApplication(sys.argv)
    apply_fluent_style()
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setApplicationName("LX04 PC Bridge")
    loop = QtLoop()
    bridge = HostBridge()
    host = HostApp(loop, bridge)
    bridge.bind(host)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("host", bridge)
    bind_qml_assets(engine)
    bridge.engine = engine
    register_hud_types()
    qml = qml_dir() / "Main.qml"
    engine.load(str(qml))
    if not engine.rootObjects():
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.critical(None, "LX04", f"界面加载失败:\n{qml}")
        return
    window = engine.rootObjects()[0]
    from PySide6.QtGui import QIcon
    ico = assets_dir() / "app-icon.ico"
    if ico.is_file():
        icon = QIcon(str(ico))
        qapp.setWindowIcon(icon)
        window.setIcon(icon)
    loop.window = window
    # HostApp._on_close is wired from QML onClosing via HostBridge.onWindowClosing
    screen = qapp.primaryScreen()
    geo = screen.availableGeometry()
    m = _ui_metrics(geo.width(), geo.height(), screen.logicalDotsPerInch())
    window.setWidth(int(m["w"]))
    window.setHeight(int(m["h"]))
    host._boot_ui()
    loop.after(400, host._tick)
    raise SystemExit(qapp.exec())


if __name__ == "__main__":
    main()
