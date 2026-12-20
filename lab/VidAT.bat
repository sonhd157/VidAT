@echo off
rem Mo giao dien VidAT (http://127.0.0.1:7860). App chay ngam, nhat ky o app.log; tat bang nut "Tat VidAT" (tab Cai dat).
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:7860/ | Out-Null; exit 0 } catch { exit 1 }"
if %errorlevel%==0 (
  start "" http://127.0.0.1:7860/
  exit /b
)
docker info >nul 2>&1 || (echo [!] Docker Desktop chua chay: mo Docker Desktop truoc khi tao video. & timeout /t 4 >nul)
echo Dang khoi dong VidAT (chay ngam, trinh duyet se tu mo)...
start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0launcher.py"
timeout /t 2 >nul
