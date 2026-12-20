#!/usr/bin/env python3
"""
PortShare client - share a USB/COM port over the internet.
  pip install pyserial        (tkinter ships with Python on Windows)
  python app.py
Build an .exe:  pip install pyinstaller && pyinstaller --onefile --noconsole app.py
"""
import json, socket, ssl, threading, time, tkinter as tk
from tkinter import ttk, messagebox

try:
    import serial, serial.tools.list_ports
except ImportError:
    serial = None

DEFAULT_SERVER = "127.0.0.1:9000"

def connect(server, use_tls):
    host, _, port = server.rpartition(":")
    s = socket.create_connection((host, int(port)), timeout=15)
    if use_tls:
        s = ssl.create_default_context().wrap_socket(s, server_hostname=host)
    s.settimeout(None)
    return s

def send_json(s, obj):
    s.sendall((json.dumps(obj) + "\n").encode())

def read_line(s):
    """Read exactly one line without consuming bytes after it."""
    buf = b""
    while not buf.endswith(b"\n"):
        c = s.recv(1)
        if not c: raise ConnectionError("Server closed the connection")
        buf += c
    return json.loads(buf)

def rpc(server, tls, obj):
    s = connect(server, tls)
    try:
        send_json(s, obj); return read_line(s)
    finally:
        s.close()

def bridge(sock, port, stop):
    """Pipe bytes both ways between a serial port and the server socket."""
    def s2p():
        try:
            while not stop.is_set():
                d = sock.recv(4096)
                if not d: break
                port.write(d)
        except Exception: pass
        stop.set()
    def p2s():
        try:
            while not stop.is_set():
                d = port.read(max(1, port.in_waiting))
                if d: sock.sendall(d)
        except Exception: pass
        stop.set()
    threading.Thread(target=s2p, daemon=True).start()
    p2s()
    for c in (sock, port):
        try: c.close()
        except Exception: pass

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("PortShare"); self.geometry("520x470"); self.resizable(False, False)
        self.token = None; self.stop = threading.Event(); self.server = DEFAULT_SERVER
        self.tls = tk.BooleanVar(value=False)
        self.login_ui()

    # ---------------- login ----------------
    def clear(self):
        for w in self.winfo_children(): w.destroy()

    def login_ui(self):
        self.clear()
        f = ttk.Frame(self, padding=30); f.pack(expand=True)
        ttk.Label(f, text="PortShare", font=("Segoe UI", 22, "bold")).grid(columnspan=2, pady=(0, 15))
        self.v_server = tk.StringVar(value=self.server)
        self.v_email = tk.StringVar(); self.v_pw = tk.StringVar()
        for i, (lbl, var, show) in enumerate([("Server", self.v_server, ""), ("Email", self.v_email, ""),
                                              ("Password", self.v_pw, "•")], 1):
            ttk.Label(f, text=lbl).grid(row=i, column=0, sticky="w", pady=4)
            ttk.Entry(f, textvariable=var, show=show, width=30).grid(row=i, column=1, pady=4)
        ttk.Checkbutton(f, text="Use TLS (recommended for internet servers)", variable=self.tls).grid(columnspan=2, pady=4)
        ttk.Button(f, text="Log in", command=lambda: self.auth("login")).grid(columnspan=2, sticky="ew", pady=(10, 3))
        ttk.Button(f, text="Create account", command=lambda: self.auth("register")).grid(columnspan=2, sticky="ew")
        self.msg = ttk.Label(f, foreground="#b00020"); self.msg.grid(columnspan=2, pady=8)

    def auth(self, op):
        self.server = self.v_server.get().strip()
        def work():
            try:
                r = rpc(self.server, self.tls.get(), {"op": op, "email": self.v_email.get(), "password": self.v_pw.get()})
            except Exception as e:
                r = {"ok": False, "error": f"Cannot reach server: {e}"}
            self.after(0, lambda: self.after_auth(r))
        threading.Thread(target=work, daemon=True).start()

    def after_auth(self, r):
        if not r["ok"]: self.msg.config(text=r["error"]); return
        self.token = r["token"]; self.plans = r["plans"]; self.user = r["user"]; self.main_ui()

    # ---------------- main ----------------
    def main_ui(self):
        self.clear()
        top = ttk.Frame(self, padding=(12, 10)); top.pack(fill="x")
        self.plan_lbl = ttk.Label(top, font=("Segoe UI", 10, "bold")); self.plan_lbl.pack(side="left")
        ttk.Button(top, text="Log out", command=self.logout).pack(side="right")
        self.refresh_plan()

        nb = ttk.Notebook(self); nb.pack(fill="both", expand=True, padx=12)
        # share tab
        a = ttk.Frame(nb, padding=15); nb.add(a, text="Share my port")
        ttk.Label(a, text="USB / COM port").grid(row=0, column=0, sticky="w")
        self.cb_port = ttk.Combobox(a, width=38, state="readonly"); self.cb_port.grid(row=0, column=1, pady=5)
        ttk.Button(a, text="↻", width=3, command=self.scan).grid(row=0, column=2)
        ttk.Label(a, text="Baud rate").grid(row=1, column=0, sticky="w")
        self.baud_a = ttk.Combobox(a, values=[9600, 57600, 115200, 460800, 921600], width=10); self.baud_a.set(115200)
        self.baud_a.grid(row=1, column=1, sticky="w", pady=5)
        ttk.Button(a, text="Start sharing", command=self.start_share).grid(row=2, columnspan=3, sticky="ew", pady=8)
        self.code_var = tk.StringVar(); ttk.Entry(a, textvariable=self.code_var, state="readonly",
            font=("Consolas", 20), justify="center").grid(row=3, columnspan=3, sticky="ew")
        ttk.Label(a, text="Give this code to the person who should connect.", foreground="#666").grid(row=4, columnspan=3)
        # connect tab
        b = ttk.Frame(nb, padding=15); nb.add(b, text="Connect to a shared port")
        ttk.Label(b, text="Session code").grid(row=0, column=0, sticky="w")
        self.code_in = ttk.Entry(b, width=20, font=("Consolas", 14)); self.code_in.grid(row=0, column=1, pady=5, sticky="w")
        ttk.Label(b, text="Local virtual port").grid(row=1, column=0, sticky="w")
        self.cb_virtual = ttk.Combobox(b, width=20); self.cb_virtual.grid(row=1, column=1, pady=5, sticky="w")
        ttk.Label(b, text="Baud rate").grid(row=2, column=0, sticky="w")
        self.baud_b = ttk.Combobox(b, values=[9600, 57600, 115200, 460800, 921600], width=10); self.baud_b.set(115200)
        self.baud_b.grid(row=2, column=1, sticky="w", pady=5)
        ttk.Button(b, text="Connect", command=self.start_join).grid(row=3, columnspan=2, sticky="ew", pady=8)
        ttk.Label(b, wraplength=440, foreground="#666", text=
            "Install a virtual COM pair (e.g. com0com: COM10 <-> COM11). Pick one end here; "
            "point your GSM/flash software at the other end.").grid(row=4, columnspan=2)
        ttk.Button(self, text="Stop / disconnect", command=self.stop.set).pack(pady=4)
        self.log = tk.Text(self, height=6, state="disabled"); self.log.pack(fill="x", padx=12, pady=(0, 10))
        self.scan()
        if serial is None: self.say("pyserial missing: run  pip install pyserial")

    def scan(self):
        if serial is None: return
        ports = [f"{p.device} - {p.description}" for p in serial.tools.list_ports.comports()]
        self.cb_port["values"] = ports; self.cb_virtual["values"] = [p.split(" - ")[0] for p in ports]
        if ports and not self.cb_port.get(): self.cb_port.current(0)

    def say(self, t):
        def w():
            self.log.config(state="normal"); self.log.insert("end", time.strftime("%H:%M:%S ") + t + "\n")
            self.log.see("end"); self.log.config(state="disabled")
        self.after(0, w)

    def refresh_plan(self):
        def work():
            try: r = rpc(self.server, self.tls.get(), {"op": "me", "token": self.token})
            except Exception: return
            if r["ok"]:
                u = r["user"]; lim = u["limits"]
                exp = time.strftime("%Y-%m-%d", time.localtime(u["expires"])) if u["expires"] else "no expiry"
                mins = f'{lim["max_minutes"]} min/session' if lim["max_minutes"] else "unlimited time"
                txt = f'{u["email"]}  |  {u["plan"].upper()} plan ({lim["max_ports"]} port(s), {mins}, {exp})'
                self.after(0, lambda: self.plan_lbl.config(text=txt))
        threading.Thread(target=work, daemon=True).start()

    def logout(self):
        self.stop.set(); self.token = None; self.login_ui()

    # ---------------- sessions ----------------
    def start_share(self):
        if serial is None or not self.cb_port.get(): return messagebox.showerror("PortShare", "Select a port (pyserial required)")
        dev = self.cb_port.get().split(" - ")[0]; baud = int(self.baud_a.get()); self.stop = threading.Event()
        def work():
            try:
                port = serial.Serial(dev, baud, timeout=0.05)
                s = connect(self.server, self.tls.get()); send_json(s, {"op": "host", "token": self.token, "name": dev})
                r = read_line(s)
                if not r["ok"]: port.close(); return self.say("✖ " + r["error"])
                self.after(0, lambda: self.code_var.set(r["code"])); self.say(f"Sharing {dev}. Waiting for peer…")
                read_line(s); self.say("Peer connected - bridging.")
                bridge(s, port, self.stop); self.say("Session ended.")
            except Exception as e: self.say(f"✖ {e}")
            self.after(0, lambda: self.code_var.set("")); self.refresh_plan()
        threading.Thread(target=work, daemon=True).start()

    def start_join(self):
        code = self.code_in.get().strip().upper(); dev = self.cb_virtual.get().strip()
        if serial is None or not code or not dev: return messagebox.showerror("PortShare", "Enter the code and a local virtual port")
        baud = int(self.baud_b.get()); self.stop = threading.Event()
        def work():
            try:
                s = connect(self.server, self.tls.get()); send_json(s, {"op": "join", "token": self.token, "code": code})
                r = read_line(s)
                if not r["ok"]: return self.say("✖ " + r["error"])
                port = serial.Serial(dev, baud, timeout=0.05)
                self.say(f"Connected to '{r['name']}' via {dev}."); bridge(s, port, self.stop); self.say("Session ended.")
            except Exception as e: self.say(f"✖ {e}")
        threading.Thread(target=work, daemon=True).start()

if __name__ == "__main__":
    App().mainloop()
