"""Offline, no real user files or network. Run on Windows with the helper deps."""
import tempfile
from pathlib import Path
from datetime import datetime
from unittest.mock import Mock, patch
import time
import meter as m


def test():
    now = time.time()
    item = dict(siid=11, piid=2, did="sim", code=0, value=0)
    assert m.watts(item, "sim", now) == (0, now)
    assert m.watts(dict(item, updateTime=(now-4)*1000), "sim", now)[0] == 0
    for change in [dict(code=-1), dict(did="wrong"), dict(updateTime=now-31),
                   dict(siid=2), dict(piid=1), dict(value=True), dict(value=10001),
                   dict(value=float("nan")),dict(value=-1)]:
        assert m.watts(dict(item, **change), "sim", now) is None
    day = datetime.fromtimestamp(now).date()
    data = [dict(time=now-86400, value="[7]"), dict(time=now, value="[0.58]")]
    assert m.today(data, day) == .58
    assert m.today(data[:1], day) is None
    assert m.today(data + [dict(time=now, value=9)], day) is None
    for bad in ("[true]", "1/0", None, "[]", "NaN"):
        assert m.today([dict(time=now, value=bad)], day) is None
    assert m.today([dict(time=now,value="[0]")],day)==0
    assert m.trusted("https://account.xiaomi.com/")
    assert not m.trusted("https://mi.com.example.com/")
    assert not m.trusted("http://mi.com/")
    with tempfile.TemporaryDirectory() as tmp:
        with patch.object(m,"BASE",Path(tmp)),patch.object(m,"AUTH",Path(tmp)/"temp.dpapi"):
            api=m.Client()
            api.auth_data={"test":"dummy-test-payload"}
            api._save_auth_data()
            assert not list(Path(tmp).iterdir())
            for method in ("/miotspec/prop/set","/miotspec/action"):
                try:
                    api._request(method,{})
                except ValueError:
                    continue
                raise AssertionError("write permitted")
            with patch.object(api,"_request",return_value=[item]) as fetch:
                assert api.read_watts("sim")[0] == 0
                fetch.assert_called_once_with("/miotspec/prop/get",
                    {"params":[{"did":"sim","siid":11,"piid":2}],"datasource":2})
            api.get_devices_list=Mock(return_value=[dict(did="skip",model="other"),
                dict(did="sim",model=m.MODEL,name="test")])
            assert [i["did"] for i in api.discover()]==["sim"]
            m.save_account(api, api.discover()[0])
            assert b"dummy-test-payload" not in m.AUTH.read_bytes()
            assert m.json.loads(m.protect(m.AUTH.read_bytes(),True))["auth"]==api.auth_data
    # Closing during discovery must invalidate queued results. An expired
    # session stays on the sign-in page even if the user closes its window.
    from plug_main import App
    app = App.__new__(App)
    app.plug, app.parent, app.root, app.meter = {"did":"sim"}, 42, Mock(), Mock()
    app.running, app.generation, app.page, app.expired = True, 7, "find", False
    app.hide()
    assert app.generation == 8 and not app.running and not app.visible
    app.meter.assert_called_once()
    app.page, app.expired = "error", True
    app.hide()
    assert app.generation == 8 and app.page == "error"
    app.meter.assert_called_once()
    print("PASS: cancel discovery, expired login, DPAPI, no plaintext, model filter, fresh power, daily data, read-only guard")


if __name__ == "__main__":
    test()
