@echo off
REM Run as Administrator (right-click > Run as administrator). Publishes the app on the internet through Tailscale Funnel.
REM Prerequisite: the app is running (http://localhost:8000 works) and MagicDNS + HTTPS certificates are enabled in the Tailscale admin console.
tailscale funnel --bg 8000
echo.
tailscale funnel status
echo.
echo If a link to the Tailscale admin console appeared above, open it, approve "Funnel", then run this file again.
pause
