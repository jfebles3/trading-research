@echo off
rem Double-click to start the Trading Research. It opens in its own window; close that window to stop it.
title Starting Trading Research
cd /d "%~dp0"

rem Find Python 3.11 or newer: the "py" launcher first, then "python".
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=py -3"
if not defined PY (python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=python")
if not defined PY (
    echo Python 3.11 or newer isn't installed.
    echo.
    echo Opening the download page. Run the installer and tick "Add python.exe to PATH",
    echo then double-click start.bat again.
    start "" https://www.python.org/downloads/
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo First start: installing what the dashboard needs. This takes a minute or two...
    %PY% -m venv .venv || goto failed
)
rem Install on the first start, and again whenever an update needs something new.
".venv\Scripts\python.exe" -c "import webview" >nul 2>nul || (
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q "pywebview>=6.2" || goto failed
)
rem Desktop and Start menu shortcuts, so it opens like any other app and can be pinned to the taskbar.
rem The Start menu copy happens here because Microsoft Store Python can't write to that folder.
set "MENU=%APPDATA%\Microsoft\Windows\Start Menu\Programs"
if not exist "%MENU%\Trading Research.lnk" (
    for /f "delims=" %%i in ('.venv\Scripts\python.exe app.py --install 2^>nul') do copy /y "%%i" "%MENU%" >nul && echo Added "Trading Research" to your desktop and Start menu.
)

rem Open the dashboard in its own window. pythonw runs it without this black window.
start "" ".venv\Scripts\pythonw.exe" app.py
exit /b

:failed
echo.
echo Setup failed. Check your internet connection, then double-click start.bat again.
echo If it keeps failing, delete the .venv folder and try once more.
pause
exit /b 1
