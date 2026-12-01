@echo off
REM ---------------------------------------------------------------
REM  Regenerates app\requirements.txt from the imports the code
REM  actually uses (pipreqs), then installs them into your normal
REM  (global) Python. No virtual environment.
REM
REM  Usage: double-click, or run from this folder:  requirements.bat
REM ---------------------------------------------------------------
setlocal
cd /d "%~dp0"

REM --- Find Python: prefer the py launcher (the plain "python" command may be the Microsoft Store stub)
set "PY="
py -3.11 --version >nul 2>&1 && set "PY=py -3.11"
if not defined PY py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python311\python.exe""
if not defined PY (
    echo Python not found. Install it from python.org or: winget install Python.Python.3.11
    goto :fail
)
echo Using: %PY%
%PY% --version

echo.
echo [1/3] Installing pipreqs...
%PY% -m pip install --upgrade --quiet --disable-pip-version-check pipreqs || goto :fail

echo.
echo [2/3] Generating app\requirements.txt from imports...
REM tests\ is scanned on purpose so pytest gets included.
%PY% -m pipreqs.pipreqs app --force --encoding utf-8 --ignore build,dist,__pycache__,.pytest_cache --savepath app\requirements.txt || goto :fail

REM pipreqs cannot see this one: keyring needs it on Windows but the code never imports it.
findstr /i /b "pywin32-ctypes" app\requirements.txt >nul || echo pywin32-ctypes>>app\requirements.txt

echo.
echo ----- app\requirements.txt -----
type app\requirements.txt
echo --------------------------------

echo.
echo [3/3] Installing requirements...
%PY% -m pip install --disable-pip-version-check -r app\requirements.txt || goto :fail

echo.
echo Done.
pause
exit /b 0

:fail
echo.
echo FAILED - see the messages above.
pause
exit /b 1
