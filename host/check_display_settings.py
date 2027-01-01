"""Regression checks for the LX04 display controls, with all display I/O mocked."""
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, patch

import display_scale as dpi
import screen_mirror as mirror
import virtual_display as vdd


class DisplaySettingsTest(unittest.TestCase):
    def setUp(self):
        self.lease = vdd.Lease()
        self.lease.key = "speaker"
        self.main = mirror.Monitor("main", 1, 0, 0, 1920, 1080, True)
        self.screen = mirror.Monitor("speaker", 2, 634, 1080, 1280, 720, False)
        self.adapter = SimpleNamespace(name="speaker", flags=1, description="Parsec VDA")
        self.enterContext(patch.object(mirror, "_thread_dpi"))
        self.enterContext(patch.object(mirror, "list_monitors", lambda: [self.main, self.screen]))
        self.enterContext(patch.object(vdd, "_devices", lambda: [self.adapter]))
        self.enterContext(patch.object(self.lease.cancelled, "wait", return_value=False))
        self.win = self.enterContext(patch.object(vdd, "_user"))
        self.scale = self.enterContext(patch.object(dpi, "_user"))
        self.enterContext(patch.object(dpi, "_source", return_value=dpi._Source(id=7)))
        self.relative = (0, 0, 0)
        self.scale.DisplayConfigGetDeviceInfo.side_effect = self.read_scale
        self.scale.DisplayConfigSetDeviceInfo.side_effect = self.write_scale
        self.win.ChangeDisplaySettingsExW.side_effect = self.resize
        self.modes = {f"{w}×{h}": vdd._Mode(width=w, height=h, bits=32, hz=60)
                      for w, h in [(1440, 900), (1000, 600), (800, 480)]}
        self.enterContext(patch.object(vdd, "_modes", return_value=self.modes))
        self.lease._modes = self.modes

    def read_scale(self, pointer):
        data = pointer._obj
        self.assertEqual((data.header.type, data.header.source.id), (-3, 7))
        data.minimum, data.now, data.maximum = self.relative
        return 0

    def write_scale(self, pointer):
        data = pointer._obj
        self.assertEqual((data.header.type, data.header.source.id), (-4, 7))
        low, _, high = self.relative
        self.assertTrue(low <= data.value <= high)
        self.relative = (low, data.value, high)
        return 0

    def resize(self, key, pointer, window, flags, unused):
        self.assertEqual(key, "speaker")
        mode = pointer._obj
        self.assertFalse(mode.fields & 0x20, "Resizing must preserve the Windows layout")
        if flags == 0:
            self.screen = replace(self.screen, width=mode.width, height=mode.height)
            self.relative = (0, self.relative[1], 2 if mode.height == 900 else 0)
        return 0

    def test_relative_presets(self):
        self.relative = (-2, -1, 1)
        self.assertEqual(dpi.options("speaker"), ((100, 125, 150, 175), 125))
        validate = Mock()
        dpi.apply("speaker", 175, validate)
        validate.assert_called_once_with("speaker")
        self.assertEqual(self.relative, (-2, 1, 1))
        for value in (75, 113, 200):
            with self.assertRaises(RuntimeError):
                dpi.apply("speaker", value, validate)
        self.scale.DisplayConfigSetDeviceInfo.assert_called_once()

    def test_custom_or_out_of_range_values(self):
        for values in ((0, 123456, 2), (0, -1, 2), (1, 1, 2), (-1, 0, 11)):
            with self.subTest(values=values):
                self.relative = values
                self.assertEqual(dpi.options("speaker"), ((), 0))
                with self.assertRaises(RuntimeError):
                    dpi.apply("speaker", 100, self.lease._target)
        self.scale.DisplayConfigSetDeviceInfo.assert_not_called()

    def test_native_then_largest_scale_then_native(self):
        first = self.lease.configure(initial=True)
        self.assertEqual((first["size"], first["scales"]), ("800×480", ["100%"]))
        high = self.lease.configure(size="1440×900")
        self.assertEqual(high["scale"], "150%")
        self.assertEqual(self.lease.configure(scale="125%")["scale"], "125%")
        self.assertEqual(self.lease.configure(size="800×480")["scale"], "100%")
        with self.assertRaises(RuntimeError):
            self.lease.configure(scale="125%")
        self.assertEqual([call.args[3] for call in self.win.ChangeDisplaySettingsExW.call_args_list],
                         [2, 0, 2, 0, 2, 0])

    def test_restore_saved_scale_and_cap_stale_readings(self):
        self.relative = (0, 2, 0)
        self.assertEqual(dpi.options("speaker"), ((100,), 100))
        restored = self.lease.configure("1440×900", "125%", initial=True)
        self.assertEqual((restored["size"], restored["scale"]), ("1440×900", "125%"))

    def test_reject_unsafe_targets(self):
        for obj, name, value in [(self.screen, "primary", True),
                                 (self.adapter, "description", "Other adapter"),
                                 (self.adapter, "flags", 0),
                                 (self.lease, "key", "missing")]:
            with self.subTest(name=name), patch.object(obj, name, value):
                with self.assertRaises(RuntimeError):
                    self.lease.configure(size="800×480")
        self.lease.close()
        with self.assertRaises(RuntimeError):
            self.lease.configure(size="800×480")
        self.win.ChangeDisplaySettingsExW.assert_not_called()
        self.scale.DisplayConfigSetDeviceInfo.assert_not_called()

    def test_disconnect_before_dpi_write(self):
        self.relative = (0, 0, 2)
        self.lease.close()
        with self.assertRaises(RuntimeError):
            dpi.apply("speaker", 125, self.lease._target)
        self.scale.DisplayConfigSetDeviceInfo.assert_not_called()


if __name__ == "__main__":
    unittest.main()
