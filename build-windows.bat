@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\pyinstaller.exe (
  echo Falta pyinstaller en .venv
  exit /b 1
)
.venv\Scripts\pyinstaller --noconfirm --clean --windowed ^
  --name ciberguajiro-correos ^
  --add-data "app\templates;app\templates" ^
  desktop.py
powershell -NoProfile -Command "Compress-Archive -Force -Path dist\ciberguajiro-correos -DestinationPath dist\ciberguajiro-correos-windows-x86_64.zip"
echo Listo: dist\ciberguajiro-correos-windows-x86_64.zip
