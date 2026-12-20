@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist .venv (
  echo Creating virtual environment...
  %PY% -m venv .venv || goto :fail
)
call .venv\Scripts\activate.bat || goto :fail
python -m pip install --upgrade pip || goto :fail
python -m pip install -r requirements.txt || goto :fail
python -m pip install --no-deps basic-pitch==0.4.0 || goto :fail
echo.
echo Done. Run FretScribe.bat to start.
pause
exit /b 0
:fail
echo.
echo Install failed. Make sure Python 3.10+ is installed from python.org (with tcl/tk, the default).
pause
exit /b 1
