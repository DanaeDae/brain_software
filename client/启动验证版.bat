@echo off
cd /d "%~dp0.."
call npm run build --workspace frontend
if errorlevel 1 (
  echo Frontend build failed.
  pause
  exit /b 1
)
if not exist "client\node_modules\electron\dist\electron.exe" (
  echo Electron runtime missing. Run npm install in the client directory.
  pause
  exit /b 1
)
start "" "client\node_modules\electron\dist\electron.exe" "%~dp0."
