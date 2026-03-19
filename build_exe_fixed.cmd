@echo off
setlocal
chcp 65001 >nul

where py >nul 2>nul
if errorlevel 1 goto NO_PY

echo [INFO] Checking pip...
py -3 -m pip --version >nul 2>nul
if errorlevel 1 goto NO_PIP

echo [INFO] Installing PyInstaller...
py -3 -m pip install pyinstaller
if errorlevel 1 goto PYI_FAIL

echo [INFO] Generating icon...
py -3 gen_icon.py
if errorlevel 1 goto ICON_FAIL

echo [INFO] Building EXE...
py -3 -m PyInstaller --noconfirm --onefile --windowed --icon=app_icon.ico --name OVFToolExportGUI ovftool_export_gui.py
if errorlevel 1 goto BUILD_FAIL

echo.
echo [DONE] EXE created:
echo dist\OVFToolExportGUI.exe
pause
exit /b 0

:NO_PY
echo [ERROR] Python launcher (py) not found. Please install Python 3.10+.
pause
exit /b 1

:NO_PIP
echo [ERROR] pip not found. Please run: py -3 -m ensurepip --upgrade
echo         or reinstall Python and check "Add pip" during setup.
pause
exit /b 1

:ICON_FAIL
echo [ERROR] Failed to generate icon (gen_icon.py).
pause
exit /b 1

:PYI_FAIL
echo [ERROR] Failed to install PyInstaller.
pause
exit /b 1

:BUILD_FAIL
echo [ERROR] Build failed. See output above for details.
pause
exit /b 1
