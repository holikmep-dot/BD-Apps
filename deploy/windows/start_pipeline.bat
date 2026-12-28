@echo off
REM Starts the Pipeline app. Keep this window open, or use install_autostart.ps1 to run it automatically at boot.
cd /d "%~dp0\..\.."
python -m pip install --quiet --upgrade openpyxl pywebpush
python app.py
pause
