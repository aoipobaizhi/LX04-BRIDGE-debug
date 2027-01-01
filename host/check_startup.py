"""Check startup without contacting devices or changing audio routes."""
from types import SimpleNamespace
from unittest.mock import Mock
from pc_host import HostApp
from qt_ui import Var

def check(mode, expected, ip="192.168.1.2", token="saved", devices=("LX",), target="LX", **state):
    app = SimpleNamespace(transport=Var(mode), wifi_ip=Var(ip), wifi_token=Var(token),
                          devices=list(devices), device_var=Var("LX"), adb="adb",
                          _closing=False, _connecting=False, connected=False,
                          _connect_cancelled=False, _log=Mock(), connect=Mock())
    vars(app).update(state)
    HostApp._startup_connect(app, target)
    assert app.connect.call_count == expected, (mode, state)

check("wifi", 1)
check("wifi", 0, token="")
check("wifiadb", 1)
check("wifiadb", 0, ip="")
check("usb", 1)
check("usb", 0, devices=())
check("usb", 0, devices=("LX", "phone"))
check("usb", 0, target="")
for flag in ("_closing", "_connecting", "connected", "_connect_cancelled"):
    check("wifi", 0, **{flag: True})
print("Startup checks passed")
