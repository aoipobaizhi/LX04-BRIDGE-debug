"""Current-user Windows logon trigger for the installed LX04 host."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys

NAME = "自启-LX04 PC Bridge"
ARG = "--scheduled"
MAX_SECONDS = 3600
TASK_TRIGGER_LOGON = 9
TASK_LOGON_INTERACTIVE_TOKEN = 3
TASK_RUNLEVEL_LUA = 0
TASK_INSTANCES_IGNORE_NEW = 2
TASK_CREATE, TASK_UPDATE = 2, 4
TASK_ACTION_EXEC = 0


def command():
    exe = Path(sys.executable).resolve()
    if getattr(sys, "frozen", False):
        return str(exe), ARG, str(exe.parent)
    script = Path(__file__).resolve().with_name("pc_host.py")
    pythonw = exe.with_name("pythonw.exe")
    return (str(pythonw if pythonw.is_file() else exe),
            subprocess.list2cmdline([str(script), ARG]), str(script.parent))


def seconds(duration):
    if not duration:
        return 0
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration)
    if not match:
        raise ValueError("计划任务使用了无法识别的延迟")
    h, m, s = (int(v or 0) for v in match.groups())
    return 3600 * h + 60 * m + s


def _path(value):
    return os.path.normcase(os.path.normpath(str(value or "").strip('"')))


class LogonTask:
    def __init__(self, target=None):
        from comtypes.client import CreateObject
        self.target = target or command()
        self.svc = CreateObject("Schedule.Service", dynamic=True)
        self.svc.Connect()
        self.folder = self.svc.GetFolder("\\")
        self.username = self.svc.ConnectedUser
        self.user = self.svc.ConnectedDomain + "\\" + self.username

    def find(self):
        # IDispatch maps a missing name and other failures to the same COMError.
        # Enumerate on a miss. Never adopt a task with another owner or purpose.
        from comtypes import COMError
        try:
            task = self.folder.GetTask(NAME)
        except (OSError, COMError):
            tasks = self.folder.GetTasks(1)
            for i in range(1, tasks.Count + 1):
                if tasks.Item(i).Name.casefold() == NAME.casefold():
                    task = tasks.Item(i)
                    break
            else:
                return None
        self.validate(task.Definition)
        return task

    def validate(self, definition):
        conflict = RuntimeError("同名任务不属于当前用户的 LX04 登录启动，未修改")
        if definition.Actions.Count != 1 or definition.Triggers.Count != 1:
            raise conflict
        p = definition.Principal
        accounts = {self.username.casefold(), self.user.casefold()}
        a = definition.Actions.Item(1)
        t = definition.Triggers.Item(1)
        if (t.Type != TASK_TRIGGER_LOGON or a.Type != TASK_ACTION_EXEC or
                (p.UserId or "").casefold() not in accounts or
                (t.UserId or "").casefold() not in accounts or
                p.LogonType != TASK_LOGON_INTERACTIVE_TOKEN or p.RunLevel != TASK_RUNLEVEL_LUA):
            raise conflict
        exe, args, _ = self.target
        legacy = (Path(a.Path.strip('"')).name.casefold() == "lx04-pc-bridge-host.exe"
                  and (a.Arguments or "") in ("", ARG))
        if not legacy and (_path(a.Path) != _path(exe) or a.Arguments != args):
            raise conflict

    def status(self):
        task = self.find()
        if task is None:
            return False, 0, False
        d = task.Definition
        a, t = d.Actions.Item(1), d.Triggers.Item(1)
        exe, args, cwd = self.target
        outdated = (_path(a.Path) != _path(exe) or a.Arguments != args
                    or _path(a.WorkingDirectory) != _path(cwd) or not t.Enabled)
        return bool(task.Enabled), seconds(t.Delay), outdated

    def enable(self, delay):
        if type(delay) is not int or not 0 <= delay <= MAX_SECONDS:
            raise ValueError("启动延迟应为 0 到 3600 秒")
        exe, args, cwd = self.target
        if not Path(exe).is_file() or not Path(cwd).is_dir():
            raise FileNotFoundError("找不到 LX04 启动程序")
        task = self.find()
        d = task.Definition if task is not None else self.svc.NewTask(0)
        d.RegistrationInfo.Description = "LX04 PC Bridge · 当前用户登录 Windows 后启动到托盘并自动连接音箱。"
        d.Principal.UserId = self.user
        d.Principal.LogonType = TASK_LOGON_INTERACTIVE_TOKEN
        d.Principal.RunLevel = TASK_RUNLEVEL_LUA
        settings = d.Settings
        settings.Enabled = True
        settings.Hidden = False
        settings.DisallowStartIfOnBatteries = False
        settings.StopIfGoingOnBatteries = False
        settings.ExecutionTimeLimit = "PT0S"
        settings.StartWhenAvailable = True
        settings.MultipleInstances = TASK_INSTANCES_IGNORE_NEW
        trigger = d.Triggers.Item(1) if task is not None else d.Triggers.Create(TASK_TRIGGER_LOGON)
        trigger.UserId = self.user
        trigger.Enabled = True
        trigger.Delay = f"PT{delay}S"
        action = d.Actions.Item(1) if task is not None else d.Actions.Create(TASK_ACTION_EXEC)
        action.Path, action.Arguments, action.WorkingDirectory = exe, args, cwd
        self.folder.RegisterTaskDefinition(NAME, d, TASK_UPDATE if task is not None else TASK_CREATE,
                                           self.user, None, TASK_LOGON_INTERACTIVE_TOKEN)
        if self.status() != (True, delay, False):
            raise RuntimeError("任务已写入，但 Windows 回读的设置不一致")

    def disable(self):
        task = self.find()
        if task is not None and task.Enabled:
            task.Enabled = False
            if self.status()[0]:
                raise RuntimeError("未能停用 LX04 计划任务")

