@echo off
setlocal
set "FAB_QUICK_ROOT=%~dp0"
if not "%FAB_PYTHON%"=="" (
  "%FAB_PYTHON%" "%FAB_QUICK_ROOT%quick_start.py" %*
  goto :end
)
if exist "%FAB_QUICK_ROOT%.venv-win\Scripts\python.exe" (
  "%FAB_QUICK_ROOT%.venv-win\Scripts\python.exe" "%FAB_QUICK_ROOT%quick_start.py" %*
  goto :end
)
if exist "%FAB_QUICK_ROOT%.venv\Scripts\python.exe" (
  "%FAB_QUICK_ROOT%.venv\Scripts\python.exe" "%FAB_QUICK_ROOT%quick_start.py" %*
  goto :end
)
py -3 "%FAB_QUICK_ROOT%quick_start.py" %*
:end
exit /b %ERRORLEVEL%
