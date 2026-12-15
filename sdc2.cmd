@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "WORK=%LOCALAPPDATA%\SDC2-Starter"
set "PLATFORMIO_CORE_DIR=%USERPROFILE%\.s2pio"
set "PY=%WORK%\venv\Scripts\python.exe"
if /i "%~1"=="setup" goto setup
if not exist "%PY%" (
  echo Run .\sdc2.cmd setup first.
  exit /b 1
)
"%PY%" -B -m tools.cli %*
exit /b %errorlevel%
:setup
where uv >nul 2>nul || (
  echo Install uv first. See README.md.
  exit /b 1
)
if not exist "%PY%" (
  uv venv --python 3.12 "%WORK%\venv" || exit /b 1
)
uv pip sync --python "%PY%" requirements.lock || exit /b 1
"%PY%" -B -c "import sys, PIL, cryptography, platformio; assert sys.version_info[:2]==(3,12); print('Python', sys.version.split()[0], 'PlatformIO', platformio.__version__, 'Pillow', PIL.__version__)"
