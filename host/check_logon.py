"""Offline tests. No task, registry value, or LX04 connection is changed."""
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest
import uuid

import pc_host as host
import startup_task as startup


class LogonTests(unittest.TestCase):
    def setUp(self):
        self.job = Mock()
        self.delay = 0
        self.task_on = False
        self.regular = False
        self.job.status.side_effect = lambda: (self.task_on, self.delay, False)
        self.job.enable.side_effect = self.enable
        self.job.disable.side_effect = lambda: setattr(self, "task_on", False)
        self.enterContext(patch.object(startup, "LogonTask", return_value=self.job))
        self.enterContext(patch.object(host, "_autostart_enabled", lambda: self.regular))
        self.enterContext(patch.object(host, "_set_autostart", lambda b: setattr(self, "regular", b)))

    def enable(self, seconds):
        self.task_on, self.delay = True, seconds

    def test_exclusive_settings(self):
        self.assertEqual(host._login_settings()["mode"], "off")
        host._login_settings("regular")
        self.assertTrue(self.regular)
        for delay in (0, 15, 30, 60, 123, 3600):
            state = host._login_settings("task", delay)
            self.assertEqual((state["mode"], state["delay"]), ("task", delay))
            self.assertFalse(self.regular)
        host._login_settings("regular")
        self.assertTrue(self.regular and not self.task_on)
        host._login_settings("off")
        self.assertFalse(self.regular or self.task_on)

    def test_switch_failure_keeps_previous_mode(self):
        self.regular = True
        self.job.enable.side_effect = RuntimeError("not allowed")
        with self.assertRaises(RuntimeError):
            host._login_settings("task", 15)
        self.assertTrue(self.regular)
        self.regular, self.task_on = False, True
        self.job.disable.side_effect = RuntimeError("not allowed")
        with self.assertRaises(RuntimeError):
            host._login_settings("regular")
        self.assertFalse(self.regular)
        self.assertTrue(self.task_on)

    def test_inconsistent_state(self):
        self.regular, self.task_on = True, True
        self.assertTrue(host._login_settings()["repair"])
        self.assertFalse(host._login_settings("task", 0)["repair"])


class WindowsTests(unittest.TestCase):
    def test_delay(self):
        for value, want in ((None, 0), ("PT0S", 0), ("PT15S", 15), ("PT2M3S", 123), ("PT1H", 3600)):
            self.assertEqual(startup.seconds(value), want)
        job = startup.LogonTask.__new__(startup.LogonTask)
        for bad in (-1, 3601, True, "0"):
            with self.assertRaises(ValueError):
                job.enable(bad)

    def test_foreign_task(self):
        job = startup.LogonTask.__new__(startup.LogonTask)
        job.username, job.user = "test", r"PC\test"
        job.target = (r"D:\LX04-PC-Bridge-Host.exe", "--scheduled", "D:")
        action = SimpleNamespace(Type=0, Path=job.target[0], Arguments="")
        trigger = SimpleNamespace(Type=9, UserId=job.user)
        principal = SimpleNamespace(UserId=job.username, LogonType=3, RunLevel=0)
        d = SimpleNamespace(Principal=principal,
                            Actions=SimpleNamespace(Count=1, Item=lambda n: action),
                            Triggers=SimpleNamespace(Count=1, Item=lambda n: trigger))
        job.validate(d)
        for obj, attr, value in ((principal, "RunLevel", 1), (trigger, "UserId", "other"),
                                 (action, "Path", "another.exe"), (d.Actions, "Count", 2),
                                 (trigger, "Type", 1), (action, "Arguments", "--other")):
            with patch.object(obj, attr, value), self.assertRaises(RuntimeError):
                job.validate(d)

    def test_quiet_single_instance(self):
        name = "Local\\LX04-test-" + str(uuid.uuid4())
        self.assertTrue(host._claim_single_instance(name, name + "-activate"))
        try:
            self.assertFalse(host._claim_single_instance(name, name + "-activate", activate=False))
            self.assertFalse(host._poll_activate_event())
            self.assertFalse(host._claim_single_instance(name, name + "-activate"))
            self.assertTrue(host._poll_activate_event())
        finally:
            host._release_single_instance()


if __name__ == "__main__":
    unittest.main()
