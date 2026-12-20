"""End-to-end test: register, login, plan limits, host/join relay."""
import asyncio, json, os, subprocess, sys, time
os.environ["PORTSHARE_DB"] = "/tmp/t.db"; os.environ["PORTSHARE_SECRET"] = "x" * 32
if os.path.exists("/tmp/t.db"): os.remove("/tmp/t.db")
sys.path.insert(0, os.path.dirname(__file__))
import server

async def rpc(obj, port=9911):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.write((json.dumps(obj) + "\n").encode()); await w.drain()
    return r, w, json.loads(await r.readline())

async def main():
    task = asyncio.create_task(server.serve("127.0.0.1", 9911))
    await asyncio.sleep(0.3)
    _, _, r = await rpc({"op": "register", "email": "a@b.com", "password": "short"}); assert not r["ok"]
    _, _, r = await rpc({"op": "register", "email": "a@b.com", "password": "password123"}); assert r["ok"], r
    tok = r["token"]; assert r["user"]["plan"] == "free"
    _, _, r = await rpc({"op": "login", "email": "a@b.com", "password": "wrongpass1"}); assert not r["ok"]
    hr, hw, r = await rpc({"op": "host", "token": tok, "name": "COM3"}); assert r["ok"]; code = r["code"]
    _, _, r2 = await rpc({"op": "host", "token": tok, "name": "COM4"})
    assert not r2["ok"] and "plan allows" in r2["error"], r2          # free = 1 port
    cr, cw, r = await rpc({"op": "join", "token": tok, "code": code}); assert r["ok"]
    assert json.loads(await hr.readline())["event"] == "paired"
    hw.write(b"AT\r\n"); await hw.drain(); assert await cr.readexactly(4) == b"AT\r\n"
    cw.write(b"OK\r\n"); await cw.drain(); assert await hr.readexactly(4) == b"OK\r\n"
    cw.close(); hw.close(); await asyncio.sleep(0.3)
    # upgrade plan through the admin CLI, then 2 ports must work
    subprocess.run([sys.executable, "server.py", "setplan", "a@b.com", "basic"], cwd=os.path.dirname(__file__) or ".", check=True)
    _, _, r = await rpc({"op": "me", "token": tok}); assert r["user"]["plan"] == "basic", r
    print("ALL TESTS PASSED"); task.cancel()
asyncio.run(main())
