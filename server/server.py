#!/usr/bin/env python3
"""
PortShare server  -  accounts (email + password), plans, and a session relay.
Pure standard library. Run:  python server.py serve --port 9000
Admin:                       python server.py setplan user@mail.com pro --days 30
                             python server.py plans | users
Protocol: one JSON object per line. After a host/join pairing succeeds the
connection switches to raw bytes and the server just pipes both sides.
"""
import argparse, asyncio, hashlib, hmac, json, os, secrets, sqlite3, string, time

DB_PATH = os.environ.get("PORTSHARE_DB", "portshare.db")
TOKEN_TTL = 12 * 3600

# ---- PLANS (edit freely) ---------------------------------------------------
# max_ports: ports one account may share at the same time
# max_minutes: length of one session (0 = unlimited)
PLANS = {
    "free":  {"price": "0",     "max_ports": 1,  "max_minutes": 10, "can_join": True},
    "basic": {"price": "5/mo",  "max_ports": 2,  "max_minutes": 120, "can_join": True},
    "pro":   {"price": "15/mo", "max_ports": 8,  "max_minutes": 0,   "can_join": True},
}

# ---- DB ---------------------------------------------------------------------
def db():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, salt BLOB NOT NULL,
        pw BLOB NOT NULL, plan TEXT NOT NULL DEFAULT 'free',
        plan_expires REAL DEFAULT 0, created REAL)""")
    return c

def hash_pw(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)

def effective_plan(u):
    """Falls back to free when a paid plan has expired."""
    if u["plan"] != "free" and u["plan_expires"] and u["plan_expires"] < time.time():
        return "free"
    return u["plan"]

SECRET = os.environ.get("PORTSHARE_SECRET") or secrets.token_hex(32)

def make_token(uid):
    exp = int(time.time()) + TOKEN_TTL
    body = f"{uid}.{exp}"
    sig = hmac.new(SECRET.encode(), body.encode(), "sha256").hexdigest()
    return f"{body}.{sig}"

def check_token(tok):
    try:
        uid, exp, sig = tok.split(".")
        good = hmac.new(SECRET.encode(), f"{uid}.{exp}".encode(), "sha256").hexdigest()
        if hmac.compare_digest(sig, good) and int(exp) > time.time():
            return int(uid)
    except Exception:
        pass
    return None

def user_info(u):
    p = effective_plan(u)
    return {"email": u["email"], "plan": p, "limits": PLANS[p],
            "expires": u["plan_expires"] or None}

# ---- Relay state -----------------------------------------------------------
class Session:
    def __init__(self, uid, name, minutes):
        self.uid, self.name, self.minutes = uid, name, minutes
        self.paired = asyncio.Event()
        self.client = None            # (reader, writer) of the joiner
        self.done = asyncio.Event()

SESSIONS = {}                         # code -> Session
HOST_COUNT = {}                       # uid -> active hosted ports
ATTEMPTS = {}                         # ip -> [timestamps] (login throttle)

async def send(w, obj):
    w.write((json.dumps(obj) + "\n").encode()); await w.drain()

def throttled(ip):
    now = time.time()
    hits = [t for t in ATTEMPTS.get(ip, []) if now - t < 60]
    ATTEMPTS[ip] = hits
    return len(hits) >= 10

async def pipe(r, w):
    try:
        while data := await r.read(65536):
            w.write(data); await w.drain()
    except Exception:
        pass
    finally:
        try: w.close()
        except Exception: pass

async def handle(reader, writer):
    ip = (writer.get_extra_info("peername") or ("?",))[0]
    keep_open = False
    try:
        line = await asyncio.wait_for(reader.readline(), 30)
        req = json.loads(line)
        op = req.get("op")
        con = db()

        if op in ("register", "login"):
            if throttled(ip):
                return await send(writer, {"ok": False, "error": "Too many attempts, wait a minute"})
            ATTEMPTS.setdefault(ip, []).append(time.time())
            email = str(req.get("email", "")).strip().lower()
            pw = str(req.get("password", ""))
            if op == "register":
                if "@" not in email or "." not in email or len(email) > 120:
                    return await send(writer, {"ok": False, "error": "Invalid email"})
                if len(pw) < 8:
                    return await send(writer, {"ok": False, "error": "Password must be 8+ characters"})
                salt = os.urandom(16)
                try:
                    con.execute("INSERT INTO users(email,salt,pw,created) VALUES(?,?,?,?)",
                                (email, salt, hash_pw(pw, salt), time.time()))
                    con.commit()
                except sqlite3.IntegrityError:
                    return await send(writer, {"ok": False, "error": "Email already registered"})
            u = con.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if not u or not hmac.compare_digest(u["pw"], hash_pw(pw, u["salt"])):
                return await send(writer, {"ok": False, "error": "Wrong email or password"})
            return await send(writer, {"ok": True, "token": make_token(u["id"]),
                                       "user": user_info(u), "plans": PLANS})

        uid = check_token(req.get("token", ""))
        u = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone() if uid else None
        if not u:
            return await send(writer, {"ok": False, "error": "Session expired, log in again"})
        plan = PLANS[effective_plan(u)]

        if op == "me":
            return await send(writer, {"ok": True, "user": user_info(u), "plans": PLANS,
                                       "hosting": HOST_COUNT.get(uid, 0)})

        if op == "host":
            if HOST_COUNT.get(uid, 0) >= plan["max_ports"]:
                return await send(writer, {"ok": False,
                    "error": f"Your plan allows {plan['max_ports']} shared port(s) at once. Upgrade to share more."})
            code = "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(8))
            s = Session(uid, str(req.get("name", ""))[:40], plan["max_minutes"])
            SESSIONS[code] = s
            HOST_COUNT[uid] = HOST_COUNT.get(uid, 0) + 1
            try:
                await send(writer, {"ok": True, "code": code, "max_minutes": plan["max_minutes"]})
                await asyncio.wait_for(s.paired.wait(), 3600)          # wait for a joiner
                await send(writer, {"event": "paired"})
                cr, cw = s.client
                limit = plan["max_minutes"] * 60 or None
                t1 = asyncio.create_task(pipe(reader, cw))
                t2 = asyncio.create_task(pipe(cr, writer))
                await asyncio.wait({t1, t2}, timeout=limit, return_when=asyncio.FIRST_COMPLETED)
                for t in (t1, t2): t.cancel()
                cw.close()
            finally:
                SESSIONS.pop(code, None)
                HOST_COUNT[uid] = max(0, HOST_COUNT.get(uid, 1) - 1)
                s.done.set()
            return

        if op == "join":
            if not plan["can_join"]:
                return await send(writer, {"ok": False, "error": "Your plan cannot join sessions"})
            s = SESSIONS.get(str(req.get("code", "")).upper())
            if not s or s.paired.is_set():
                return await send(writer, {"ok": False, "error": "Invalid or already used code"})
            s.client = (reader, writer)
            await send(writer, {"ok": True, "name": s.name, "max_minutes": s.minutes})
            s.paired.set()
            keep_open = True
            await s.done.wait()           # host task owns the piping
            return

        await send(writer, {"ok": False, "error": "Unknown operation"})
    except Exception:
        pass
    finally:
        if not keep_open:
            try: writer.close()
            except Exception: pass

async def serve(host, port, certfile=None, keyfile=None):
    ssl_ctx = None
    if certfile:
        import ssl
        ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ssl_ctx.load_cert_chain(certfile, keyfile)
    srv = await asyncio.start_server(handle, host, port, ssl=ssl_ctx)
    print(f"PortShare server on {host}:{port} ({'TLS' if ssl_ctx else 'plain TCP - use TLS in production'})")
    async with srv:
        await srv.serve_forever()

# ---- CLI --------------------------------------------------------------------
if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve"); s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=9000)
    s.add_argument("--cert"); s.add_argument("--key")
    sp = sub.add_parser("setplan"); sp.add_argument("email"); sp.add_argument("plan", choices=PLANS)
    sp.add_argument("--days", type=int, default=30)
    sub.add_parser("plans"); sub.add_parser("users")
    a = ap.parse_args()
    if a.cmd == "serve":
        if "PORTSHARE_SECRET" not in os.environ:
            print("WARNING: set PORTSHARE_SECRET so logins survive restarts")
        asyncio.run(serve(a.host, a.port, a.cert, a.key))
    elif a.cmd == "setplan":
        c = db()
        exp = 0 if a.plan == "free" else time.time() + a.days * 86400
        n = c.execute("UPDATE users SET plan=?, plan_expires=? WHERE email=?",
                      (a.plan, exp, a.email.lower())).rowcount
        c.commit(); print("updated" if n else "no such user")
    elif a.cmd == "plans":
        for k, v in PLANS.items(): print(k, v)
    elif a.cmd == "users":
        for u in db().execute("SELECT * FROM users"):
            e = time.strftime("%Y-%m-%d", time.localtime(u["plan_expires"])) if u["plan_expires"] else "-"
            print(f'{u["email"]:35} {u["plan"]:6} expires {e}')
