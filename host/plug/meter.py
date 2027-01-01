"""Read-only Xiaomi plug 4 integration. All account state stays in this process."""
import ctypes as c
from ctypes import wintypes as w
from datetime import date, datetime
import json
import logging
import os
from pathlib import Path
import secrets
import sys
import time
from urllib.parse import urlsplit

# A frozen windowed process does not have a console. Do not log account responses.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")
logging.disable(logging.CRITICAL)
import requests
from mijiaAPI import mijiaAPI, LoginError, APIError

BASE = Path(os.environ["LOCALAPPDATA"]) / "LX04-Bridge" / "plug"
MODEL = "xiaomi.plug.04"
AUTH = BASE / "account.dpapi"
READING = BASE / "reading.json"
PHASE = BASE / "phase.txt"
ALLOWED = {"/v2/homeroom/gethome_merged", "/home/home_device_list",
           "/v2/home/device_list_page", "/miotspec/prop/get", "/v2/user/statistics"}


class Blob(c.Structure):
    _fields_ = [("size", w.DWORD), ("data", c.c_void_p)]


def protect(data, decrypt=False):
    """Windows DPAPI, current user only, no prompts."""
    buf = c.create_string_buffer(data)
    source, dest = Blob(len(data), c.addressof(buf)), Blob()
    api = c.WinDLL("crypt32", use_last_error=True)
    fn = api.CryptUnprotectData if decrypt else api.CryptProtectData
    fn.argtypes = (c.POINTER(Blob), c.c_void_p, c.c_void_p, c.c_void_p,
                   c.c_void_p, w.DWORD, c.POINTER(Blob))
    fn.restype = w.BOOL
    if not fn(c.byref(source), None, None, None, None, 1, c.byref(dest)):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(dest.data, dest.size)
    finally:
        c.memset(dest.data, 0, dest.size)
        c.windll.kernel32.LocalFree(c.c_void_p(dest.data))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    for attempt in range(6):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(.025)


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf8")


def trusted(url):
    p = urlsplit(url)
    name = p.hostname or ""
    return (p.scheme == "https" and p.port in (None, 443) and not p.username and
            any(name == suffix or name.endswith("." + suffix) for suffix in
                ("xiaomi.com", "mi.com", "mijia.tech", "xiaomi.net", "mi.cn")))


# Bound the library's HTTP calls and redirects inside this dedicated executable.
_original_send = requests.Session.send
def _send(self, request, **kwargs):
    if not trusted(request.url):
        raise ValueError("Unexpected destination")
    if kwargs.get("timeout") is None:
        kwargs["timeout"] = (6, 10)
    return _original_send(self, request, **kwargs)


class Client(mijiaAPI):
    def __init__(self, saved=None):
        super().__init__(str(BASE / ("unused-" + secrets.token_hex(16))))
        self.locale = "zh_CN"
        self.service_login_url = "https://account.xiaomi.com/pass/serviceLogin?_json=true&sid=mijia&_locale=zh_CN"
        self.saved = False
        if saved:
            self.auth_data = saved
            self._init_session()

    def _save_auth_data(self):
        # The SDK normally writes a plaintext file. Persist only via save_account().
        self.saved = True

    def _request(self, uri, data, refresh_token=True):
        if uri not in ALLOWED:
            raise ValueError("Unsupported operation")
        try:
            return super()._request(uri, data, refresh_token=False)
        except APIError as exc:
            if not str(exc).startswith(("code: -10030,", "code: -5003,", "code: 3,", "code: 401,")):
                raise
            result = self._get_location()
            if result.get("code") != 0:
                raise LoginError(-1, "Login expired") from None
            self._init_session()
            self.saved = True
            return super()._request(uri, data, refresh_token=False)

    def discover(self):
        choices = {}
        def add(devices):
            for item in devices:
                if item.get("model") != MODEL or not item.get("did"):
                    continue
                did = str(item["did"])
                name = str(item.get("name") or "小米智能插座 4")[:60]
                room = str(item.get("room_name") or item.get("roomName") or "")[:30]
                choices[did] = dict(did=did, model=MODEL, name=name, room=room)
        add(self.get_devices_list())
        if not choices:
            add(self.get_shared_devices_list())
        return list(choices.values())

    def read_watts(self, did):
        # Force a device read. The SDK default (1) can return an old cloud value.
        item = self._request("/miotspec/prop/get", {
            "params": [{"did": did, "siid": 11, "piid": 2}], "datasource": 2})
        if isinstance(item, list) and len(item) == 1:
            item = item[0]
        return watts(item, did, time.time())

    def daily(self, did):
        now = int(time.time())
        rows = self.get_statistics(dict(did=did, key="11.1", data_type="stat_day_v3",
                                         limit=3, time_start=now-172800, time_end=now))
        return today(rows, date.today())


def save_account(client, plug):
    write(AUTH, protect(encode(dict(auth=client.auth_data, plug=plug))))
    client.saved = False


def load_account():
    data = json.loads(protect(AUTH.read_bytes(), True))
    if data["plug"]["model"] != MODEL or not data["plug"]["did"]:
        raise ValueError("Model")
    return Client(data["auth"]), data["plug"]


def watts(item, did, now):
    if not isinstance(item, dict) or item.get("code") != 0:
        return None
    if (str(item.get("did")) != did or item.get("siid") != 11 or item.get("piid") != 2):
        return None
    value = item.get("value")
    if type(value) not in (float, int) or not 0 <= value <= 10000:
        return None
    ts = item.get("updateTime")
    if ts is not None:
        try:
            ts = float(ts)
            if ts > 1e11:
                ts /= 1000
            if not -60 <= now-ts < 30:
                return None
            now = min(ts, now)
        except (TypeError, ValueError, OverflowError):
            return None
    return value, now


def today(rows, day):
    values = set()
    if not isinstance(rows, list):
        return None
    for row in rows:
        try:
            ts = float(row["time"])
            if datetime.fromtimestamp(ts/1000 if ts > 1e11 else ts).date() != day:
                continue
            val = row["value"]
            if isinstance(val, str):
                val = json.loads(val)
            if isinstance(val, list):
                val = val[0]
            if type(val) in (int, float) and 0 <= val <= 240:
                values.add(round(val, 4))
        except (KeyError, IndexError, TypeError, ValueError, OverflowError, OSError):
            continue
    return next(iter(values)) if len(values) == 1 else None
