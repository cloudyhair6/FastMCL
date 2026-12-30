@echo off
cd /d "%~dp0"
set "PYTHONPATH="
set "PYTHONHOME="
set "_MEIPASS2="
set "PY_CMD="
set "IS_LEGACY_WIN=0"
ver | findstr /r /c:" 6\.[0-3]\." /c:" 5\." >nul 2>&1 && set "IS_LEGACY_WIN=1"

if "%IS_LEGACY_WIN%"=="1" (
    set "FASTMCL_QT_API=5"
    if exist "%LOCALAPPDATA%\Programs\Python\Python38-Win7\python.exe" (
        set PY_CMD="%LOCALAPPDATA%\Programs\Python\Python38-Win7\python.exe"
    )
    if not defined PY_CMD (
        where py >nul 2>&1 && (
            py -3.8 -c "import sys" >nul 2>&1 && set "PY_CMD=py -3.8"
        )
    )
    if not defined PY_CMD if exist "%LOCALAPPDATA%\Programs\Python\Python38\python.exe" (
        set PY_CMD="%LOCALAPPDATA%\Programs\Python\Python38\python.exe"
    )
)

if not defined PY_CMD (
    where py >nul 2>&1 && (
        py -3 -c "import sys" >nul 2>&1 && set "PY_CMD=py -3"
    )
)
if not defined PY_CMD (
    where py >nul 2>&1 && (
        py -3.8 -c "import sys" >nul 2>&1 && set "PY_CMD=py -3.8"
    )
)
if not defined PY_CMD (
    where python >nul 2>&1 && (
        python -c "import sys; raise SystemExit(0 if sys.version_info[0]>=3 else 1)" >nul 2>&1 && set "PY_CMD=python"
    )
)
if not defined PY_CMD if exist "%LOCALAPPDATA%\Programs\Python\Python38-Win7\python.exe" (
    set PY_CMD="%LOCALAPPDATA%\Programs\Python\Python38-Win7\python.exe"
)
if not defined PY_CMD (
    echo [Error] Python 3 was not found on this computer.
    echo - On Windows 7 / 8: install Python 3.8.10 ^(x64/x86^) from https://www.python.org/downloads/release/python-3810/ or use FastMCL-Win7.exe
    echo - On Windows 10 / 11: install Python 3.10+ from https://www.python.org/downloads/ or use FastMCL.exe
    pause
    exit /b 1
)
%PY_CMD% -m pip install --upgrade certifi --quiet 2>nul
%PY_CMD% -m pip install --prefer-binary -r backend\requirements.txt
%PY_CMD% launcher.py
echo The script will exit after you continue.
pause
