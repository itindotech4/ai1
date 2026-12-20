# PortShare

Share a USB/COM port (phone service cable, flasher box, serial adapter) with a remote PC.
Accounts use **email + password**; each account has a **plan** enforced by the **server**.

```
Host PC (device) --COM--> client app --TCP/TLS--> server (auth + plans + relay) <--TCP/TLS-- client app --> virtual COM --> your tool
```

## Server (any Linux/Windows box, Python 3.9+, no dependencies)
```bash
export PORTSHARE_SECRET="long-random-string"      # keeps logins valid across restarts
python server.py serve --port 9000                # add --cert fullchain.pem --key privkey.pem for TLS
python server.py setplan customer@mail.com pro --days 30   # activate / renew a plan
python server.py users | plans
python test_server.py                              # self-test
```
Edit the `PLANS` dict in `server.py` to change prices and limits
(`max_ports` = ports shared at once, `max_minutes` = session length, 0 = unlimited).
Expired paid plans automatically fall back to **free**. Passwords are PBKDF2-SHA256 hashed; login attempts are rate-limited.

## Client (Windows)
```bash
pip install pyserial
python client/app.py
pip install pyinstaller && pyinstaller --onefile --noconsole client/app.py   # -> dist/app.exe
```
1. Create an account / log in (server address `host:9000`, tick TLS if the server uses it).
2. **Sharer:** pick the COM port → *Start sharing* → send the 8-character code.
3. **Connector:** install a virtual COM pair (com0com), enter the code, choose one end of the pair, *Connect*; point your software at the other end.

## Notes
- This relays serial (COM) traffic. Full raw-USB sharing (any device class) needs a kernel driver such as usbip-win2; the same server can front it later.
- Use TLS on public servers; payments are manual via `setplan` (hook a payment webhook to it when ready).
- Share only devices you own or are authorised to service.

## Build the Windows .exe files
**Option A - on a Windows PC:** install Python 3.9+ (tick "Add to PATH"), then double-click `build_windows.bat`.
You get `release\PortShare.exe` (client) and `release\PortShareServer.exe` (server).

**Option B - free, no setup:** upload this folder to a GitHub repo, open *Actions -> Build Windows EXE -> Run workflow*,
then download the `PortShare-windows` artifact.

Note: unsigned PyInstaller .exe files can trigger Windows SmartScreen / antivirus warnings; code-signing removes them.
