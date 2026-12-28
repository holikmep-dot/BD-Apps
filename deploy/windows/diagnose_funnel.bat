@echo off
REM Right-click > "Run as administrator" on the server PC. Writes funnel_diagnosis.txt next to this file - paste its content when asking for help.
set "OUT=%~dp0funnel_diagnosis.txt"
set "TS=tailscale"
where tailscale >nul 2>nul || set "TS=C:\Program Files\Tailscale\tailscale.exe"
set "HOST=administrator.tailc993c2.ts.net"
echo ===== Funnel diagnosis %DATE% %TIME% ===== > "%OUT%"
echo. >> "%OUT%" & echo [1] tailscale version >> "%OUT%"
"%TS%" version >> "%OUT%" 2>&1
echo. >> "%OUT%" & echo [2] tailscale status >> "%OUT%"
"%TS%" status >> "%OUT%" 2>&1
echo. >> "%OUT%" & echo [3] tailscale funnel status  (must show "Available on the internet" + proxy http://127.0.0.1:8000) >> "%OUT%"
"%TS%" funnel status >> "%OUT%" 2>&1
echo. >> "%OUT%" & echo [4] tailscale serve status >> "%OUT%"
"%TS%" serve status >> "%OUT%" 2>&1
echo. >> "%OUT%" & echo [5] who listens on 443 / 8000 >> "%OUT%"
netstat -ano | findstr /R ":443 :8000" >> "%OUT%" 2>&1
echo. >> "%OUT%" & echo [6] the app itself (expect HTTP 200) >> "%OUT%"
curl.exe -s -m 10 -o NUL -w "http://127.0.0.1:8000/ -> HTTP %%{http_code}" http://127.0.0.1:8000/ >> "%OUT%" 2>&1
echo. >> "%OUT%" & echo. >> "%OUT%" & echo [7] PUBLIC DNS (must return an IP when Funnel is live) >> "%OUT%"
nslookup %HOST% 8.8.8.8 >> "%OUT%" 2>&1
nslookup %HOST% 1.1.1.1 >> "%OUT%" 2>&1
echo. >> "%OUT%" & echo [8] DNS used by this PC >> "%OUT%"
nslookup %HOST% >> "%OUT%" 2>&1
echo. >> "%OUT%" & echo [9] HTTPS from this PC (expect HTTP 200) >> "%OUT%"
curl.exe -sS -m 25 -o NUL -w "https://%HOST%/ -> HTTP %%{http_code}" https://%HOST%/ >> "%OUT%" 2>&1
echo. >> "%OUT%" & echo. >> "%OUT%" & echo [10] tailscale netcheck >> "%OUT%"
"%TS%" netcheck >> "%OUT%" 2>&1
type "%OUT%"
echo.
echo ==== Saved to %OUT% ====
pause
