@echo off
setlocal
chcp 65001 >nul

where py >nul 2>nul
if errorlevel 1 goto NO_PY

py -3 ovftool_export_gui.py
if errorlevel 1 (
  echo [ERROR] Failed to start GUI. Please check Python installation.
  pause
)
exit /b 0

:NO_PY
echo [ERROR] Python launcher ^(py^) not found.
echo Please install Python 3.10+ first.
pause
exit /b 1
