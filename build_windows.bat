@echo off
REM ===== PortShare: build Windows .exe files (run on a Windows PC with Python 3.9+) =====
setlocal
cd /d "%~dp0"
echo [1/4] Installing build tools...
python -m pip install --upgrade pip pyserial pyinstaller || goto :fail
echo [2/4] Building client (PortShare.exe)...
python -m PyInstaller --noconfirm --onefile --noconsole --name PortShare client\app.py || goto :fail
echo [3/4] Building server (PortShareServer.exe)...
python -m PyInstaller --noconfirm --onefile --console --name PortShareServer server\server.py || goto :fail
echo [4/4] Collecting output...
if not exist release mkdir release
copy /y dist\PortShare.exe release\ >nul
copy /y dist\PortShareServer.exe release\ >nul
echo.
echo DONE. Your files are in the "release" folder:
echo    release\PortShare.exe         (client app - give to users)
echo    release\PortShareServer.exe   (server - run on your VPS/PC)
echo.
echo Server examples:
echo    set PORTSHARE_SECRET=long-random-string
echo    PortShareServer.exe serve --port 9000
echo    PortShareServer.exe setplan user@mail.com pro --days 30
pause
exit /b 0
:fail
echo BUILD FAILED. Make sure Python is installed and on PATH.
pause
exit /b 1
