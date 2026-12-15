@echo off
REM Builds dist\STM32F4_UART_Monitor.exe on Windows.
REM Needs Python 3.10+ from python.org (tick "Add python.exe to PATH" when installing).
setlocal
cd /d "%~dp0"

where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% --version || (echo Python not found. Install it from https://www.python.org/downloads/ & pause & exit /b 1)

if not exist .venv (%PY% -m venv .venv || goto :fail)
call .venv\Scripts\activate.bat || goto :fail
python -m pip install --upgrade pip || goto :fail
python -m pip install -r requirements.txt pyinstaller || goto :fail

pyinstaller --noconfirm --clean --onefile --windowed ^
  --name STM32F4_UART_Monitor ^
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.Qt3DCore ^
  run_gui.py || goto :fail

echo.
echo Done: %CD%\dist\STM32F4_UART_Monitor.exe
pause
exit /b 0

:fail
echo Build failed, see the messages above.
pause
exit /b 1
