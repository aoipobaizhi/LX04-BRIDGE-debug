"""LX04 plug helper. Screen-only QR, DPAPI and a meter-only public snapshot."""
import argparse
import ctypes as c
from ctypes import wintypes as w
from datetime import date
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox
from qrcode import QRCode

import meter as m

K = c.WinDLL("kernel32", use_last_error=True)
K.CreateEventW.argtypes = [c.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR]
K.CreateEventW.restype = w.HANDLE
K.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
K.OpenProcess.restype = w.HANDLE
K.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
K.WaitForSingleObject.restype = w.DWORD
K.SetEvent.argtypes = K.CloseHandle.argtypes = [w.HANDLE]
BG, CARD, TEXT, MUTED, MINT = "#101927", "#1b293e", "#eef6ff", "#adbed4", "#65edc2"


class App:
    def __init__(self, parent, wake, show):
        self.parent, self.wake = parent, wake
        self.root = tk.Tk()
        r = self.root
        r.withdraw()
        r.title("LX04  ·  米家插座")
        r.resizable(False, False)
        r.configure(bg=BG)
        r.protocol("WM_DELETE_WINDOW", self.hide)
        self.content = tk.Frame(r, bg=BG, padx=26, pady=20)
        self.content.pack()
        self.queue = queue.SimpleQueue()
        self.generation = 0
        self.api = self.plug = self.current = self.day = self.daily = None
        self.running = self.expired = False
        self.due = self.daily_due = self.failures = 0
        self.status = "等待读数"
        self.page = ""
        self.visible = show
        if m.AUTH.is_file():
            try:
                self.api, self.plug = m.load_account()
            except Exception:
                self.expired = True
        if self.plug:
            self.meter()
        elif show and not self.expired:
            self.login()
        else:
            self.publish()
            self.error("授权已失效，请重新扫码。" if self.expired else "请先连接插座。")
        if show:
            self.show()
        self.tick()

    def phase(self, code):
        m.write(m.PHASE, code.encode("ascii"))

    def clear(self, title, key):
        self.page = key
        for child in self.content.winfo_children():
            child.destroy()
        self.label("LX04    /    米家插座 4", 10, MINT, True)
        self.label(title, 17, TEXT, True, 5)

    def label(self, msg, size=10, color=MUTED, bold=False, pad=2):
        a = tk.Label(self.content, text=msg, bg=BG, fg=color,
                     font=("Microsoft YaHei UI", size, "bold" if bold else "normal"),
                     wraplength=410, justify="center")
        a.pack(pady=pad)
        return a

    def button(self, title, command, primary=False):
        tk.Button(self.content, text=title, command=command, relief="flat", borderwidth=0,
                  bg=MINT if primary else CARD, fg=BG if primary else TEXT,
                  activebackground="#91efdb", activeforeground=BG, cursor="hand2",
                  padx=14, pady=6, font=("Microsoft YaHei UI", 10, "bold")).pack(fill="x", pady=4)

    def center(self):
        r = self.root
        r.update_idletasks()
        width, height = max(410, r.winfo_reqwidth()), r.winfo_reqheight()
        x = max(0, (r.winfo_screenwidth()-width)//2)
        y = max(0, (r.winfo_screenheight()-height)//2-16)
        r.geometry(f"{width}x{height}+{x}+{y}")

    def show(self):
        self.visible = True
        self.center()
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(1200, lambda: self.root.attributes("-topmost", False))

    def hide(self):
        self.visible = False
        self.root.withdraw()
        if self.plug is None or self.parent is None:
            self.phase("closed")
            self.root.destroy()
        elif self.page != "meter" and not self.expired:
            # A delayed discovery response must not change the selection after closing.
            self.generation += 1
            self.running = False
            self.meter()

    def task(self, action):
        generation = self.generation
        def send(kind, value=None):
            self.queue.put((generation, kind, value))
        def work():
            try:
                action(send)
            except m.LoginError:
                send("expired")
            except Exception as e:
                send("problem", type(e).__name__)
        threading.Thread(target=work, daemon=True, name="plug-read").start()

    def login(self):
        self.generation += 1
        self.running = False
        self.expired = False
        self.clear("正在请求小米登录码", "login")
        self.label("仅在本机显示，请勿转发二维码。")
        self.phase("requesting")
        self.center()
        def connect(send):
            api = m.Client()
            token = api._get_qr_login_data()
            if not all(m.trusted(token[k]) for k in ("loginUrl", "lp")):
                raise ValueError()
            send("qr", token["loginUrl"])
            api._complete_qr_login(token)
            send("authorized", api)
        self.task(connect)

    def qr(self, link):
        self.clear("请用米家 App 扫码", "scan")
        self.label("打开右上角「＋」→「扫一扫」，在手机上确认登录。")
        qr = QRCode(border=4)
        qr.add_data(link)
        matrix = qr.get_matrix()
        n = len(matrix)
        cell = max(3, min(6, 288//n))
        canvas = tk.Canvas(self.content, width=n*cell, height=n*cell, bg="white", highlightthickness=0)
        canvas.pack(pady=12)
        for j, row in enumerate(matrix):
            for i, dark in enumerate(row):
                if dark:
                    canvas.create_rectangle(i*cell, j*cell, (i+1)*cell, (j+1)*cell, width=0, fill="black")
        self.label("第三方客户端登录可能授予更广的设备权限。\nLX04 仅读取设备列表及所选插座的用电数据。", 9)
        self.button("刷新二维码", self.login)
        self.show()
        self.phase("scan")

    def error(self, msg):
        self.clear("需要重新连接" if self.expired else "暂未连接", "error")
        self.label(msg, pad=9)
        if self.api and not self.expired:
            self.button("重新查找插座", self.find, True)
        self.button("重新扫码", self.login if not self.plug else self.relogin, True)
        if self.plug or m.AUTH.exists():
            self.button("解除本机绑定", self.unlink)
        self.center()

    def find(self):
        self.clear("正在查找插座", "find")
        self.label("只显示米家智能插座 4。")
        self.phase("finding")
        self.center()
        api = self.api
        self.task(lambda send: send("choices", api.discover()))

    def choices(self, devices):
        if not devices:
            self.phase("no_match")
            self.error("未找到标准版插座 4，请确认扫码的账号和设备型号。")
        elif len(devices) == 1:
            self.bind(devices[0])
        else:
            self.clear("选择要显示的插座", "choose")
            self.label("只读取你选中的插座。", pad=8)
            labels = [p["name"] + ("  ·  " + p["room"] if p["room"] else "") for p in devices]
            choices = tk.Listbox(self.content, font=("Microsoft YaHei UI", 11), height=min(7,len(labels)),
                                 bg=CARD, fg=TEXT, selectbackground=MINT, selectforeground=BG,
                                 highlightthickness=0, relief="flat", exportselection=False)
            for i, s in enumerate(labels):
                choices.insert("end", s if labels.count(s)==1 else s + "  ·  " + devices[i]["did"][-4:])
            choices.pack(fill="x", pady=8)
            self.button("确认选择", lambda: self.bind(devices[choices.curselection()[0]])
                        if choices.curselection() else None, True)
            self.center()
            self.phase("choose")

    def bind(self, plug):
        m.save_account(self.api, plug)
        self.plug = plug
        self.expired = False
        self.current = self.daily = self.day = None
        self.due = self.daily_due = self.failures = 0
        self.status = "正在读取功率"
        self.publish()
        self.meter()

    def relogin(self):
        if self.unlink(False):
            self.login()

    def unlink(self, confirm=True):
        if confirm and not messagebox.askyesno("解除绑定", "删除本机保存的米家登录信息和插座读数？不会操作插座。", parent=self.root):
            return False
        self.generation += 1
        self.api = self.plug = self.current = self.daily = self.day = None
        self.running = self.expired = False
        m.AUTH.unlink(missing_ok=True)
        self.publish()
        self.phase("unlinked")
        if confirm:
            self.clear("已解除绑定", "unlinked")
            self.button("扫码连接", self.login, True)
            self.center()
        return True

    def meter(self):
        self.clear(self.plug["name"], "meter")
        self.watts_label = self.label("", 32, MINT, True, 12)
        self.today_label = self.label("", 13, TEXT, True)
        self.note = self.label("", 10, MUTED, False, 8)
        self.label("关闭窗口后，读数随 LX04 在后台更新。", 9)
        self.button("更换插座", self.change)
        self.button("解除本机绑定", self.unlink)
        self.update_meter()
        self.center()

    def change(self):
        self.generation += 1
        self.running = False
        self.find()

    def update_meter(self):
        if self.page != "meter":
            return
        fresh = self.current and 0 <= time.time()-self.current[1] < 30
        self.watts_label.configure(text=f"{self.current[0]:g} W" if fresh else "— W")
        day = self.daily if self.day == date.today().isoformat() else None
        self.today_label.configure(text=f"今日  {day:.2f} kWh" if day is not None else "今日用电暂未上报")
        self.note.configure(text=self.status)

    def publish(self):
        data = {"enabled": bool(self.plug)}
        if self.plug:
            data.update(status=self.status, watts=self.current[0] if self.current else None,
                        sampled=self.current[1] if self.current else time.time(),
                        today=self.daily, today_date=self.day)
        m.write(m.READING, m.encode(data))

    def sample(self):
        self.running = True
        api, did = self.api, self.plug["did"]
        daily = self.daily_due <= time.monotonic() or self.day != date.today().isoformat()
        def read(send):
            sample = api.read_watts(did)
            send("watts", sample)
            if daily:
                try:
                    day = date.today().isoformat()
                    send("day", (day, api.daily(did)))
                except Exception:
                    send("day", (day, None))
            send("done")
        self.task(read)

    def handle(self, kind, value):
        if kind == "qr":
            self.qr(value)
        elif kind == "authorized":
            self.api = value
            self.find()
        elif kind == "choices":
            self.choices(value)
        elif kind == "watts":
            self.current = value
            self.status = time.strftime("更新于 %H:%M:%S") if value else "等插座上报新功率"
            self.phase("power" if value else "waiting")
            self.publish()
        elif kind == "day":
            self.day, self.daily = value
            self.daily_due = time.monotonic() + (600 if self.daily is not None else 180)
            self.publish()
        elif kind == "done":
            self.running = False
            self.failures = 0
            self.due = time.monotonic()+6
            if self.api.saved:
                m.save_account(self.api, self.plug)
        elif kind in ("problem", "expired"):
            self.running = False
            self.expired = kind == "expired" and self.page not in ("scan","login")
            if self.plug and self.page == "meter" and not self.expired:
                self.failures += 1
                self.due = time.monotonic()+min(180, 6*2**min(5,self.failures))
                self.status = "读取失败，稍后重试"
                self.phase("retry")
                self.publish()
            else:
                self.status = "请重新扫码" if self.expired else "连接失败"
                self.phase("expired" if kind=="expired" else "network")
                self.error("二维码已过期，点击重新扫码。" if self.page=="scan" and kind=="expired"
                           else "请检查网络及米家授权后重试。")
                if self.plug:
                    self.current = None
                    self.publish()
        self.update_meter()

    def tick(self):
        if self.parent and K.WaitForSingleObject(self.parent, 0) != 258:
            self.phase("closed")
            self.root.destroy()
            return
        if K.WaitForSingleObject(self.wake, 0) == 0:
            self.show()
        try:
            while not self.queue.empty():
                generation, kind, value = self.queue.get_nowait()
                if generation == self.generation:
                    self.handle(kind, value)
            if self.plug and not self.expired and self.page == "meter" and not self.running and time.monotonic() >= self.due:
                self.sample()
            self.update_meter()
        except Exception:
            self.phase("local_error")
            self.error("无法保存本机配置，请重试。")
        self.root.after(250, self.tick)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--parent", type=int)
    parser.add_argument("--setup", action="store_true")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--check-reading", action="store_true")
    args = parser.parse_args()
    if args.check_reading:
        m.requests.Session.send = m._send
        try:
            api, device = m.load_account()
            power = api.read_watts(device["did"])
            api.daily(device["did"])
        except Exception:
            raise SystemExit(1) from None
        raise SystemExit(0 if power else 2)
    if not args.setup and not args.background:
        args.setup = True
    parent = K.OpenProcess(0x100000, False, args.parent) if args.parent else None
    if args.parent and not parent:
        return
    wake = K.CreateEventW(None, False, False, "Local\\LX04PlugShow_" + str(args.parent or 0))
    if not wake:
        return
    if c.get_last_error() == 183:
        if args.setup:
            K.SetEvent(wake)
        return
    m.requests.Session.send = m._send
    c.windll.user32.SetProcessDPIAware()
    App(parent, wake, args.setup).root.mainloop()


if __name__ == "__main__":
    main()
