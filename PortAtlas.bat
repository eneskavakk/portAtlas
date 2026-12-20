@echo off
setlocal EnableExtensions DisableDelayedExpansion
title PortAtlas
pushd "%~dp0" || goto :failed
set "PYTHONUTF8=1"
set "VENV_PY=.venv\Scripts\python.exe"
if exist "%VENV_PY%" goto :start

echo PortAtlas icin Python ortami hazirlaniyor...
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 (
    py -3 -m venv .venv
) else (
    python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
    if errorlevel 1 (
        echo Python 3.11 veya ustunu kurun ve PATH secenegini isaretleyin.
        echo https://www.python.org/downloads/windows/
        goto :failed
    )
    python -m venv .venv
)
if errorlevel 1 goto :failed

:start
"%VENV_PY%" -m scripts.launch
if errorlevel 1 goto :failed
popd
exit /b 0

:failed
echo PortAtlas baslatilamadi. Yukaridaki hata mesajini kontrol edin.
pause
exit /b 1
