@echo off
rem Mở giao diện VidAT (http://127.0.0.1:7860). Đóng cửa sổ này để tắt app.
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:7860/ | Out-Null; exit 0 } catch { exit 1 }"
if %errorlevel%==0 (
  echo VidAT dang chay, mo trinh duyet...
  start "" http://127.0.0.1:7860/
  exit /b
)
docker info >nul 2>&1 || echo [!] Docker Desktop chua chay: mo Docker Desktop truoc khi tao video.
echo Dang khoi dong VidAT... (dong cua so nay de tat app)
"%~dp0venv\Scripts\python.exe" app.py
pause
