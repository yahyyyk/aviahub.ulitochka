@echo off
setlocal
pushd "%~dp0" || exit /b 1

set "cnc_python=.venv\Scripts\python.exe"
if exist "%cnc_python%" goto validate
set "cnc_python=py -3"
py -3 -B -c "import sys; assert sys.version_info >= (3, 10); import reportlab" >nul 2>&1
if not errorlevel 1 goto execute
set "cnc_python=python"

:validate
%cnc_python% -B -c "import sys; assert sys.version_info >= (3, 10); import reportlab" >nul 2>&1
if errorlevel 1 goto missing

:execute
if "%~1"=="" goto launch
%cnc_python% -B app\main.py %*
goto done

:launch
%cnc_python% -B app\main.py serve --open
goto done

:missing
echo Python 3.10+ and ReportLab are required. See README.md.
popd
exit /b 2

:done
set "cnc_exit=%errorlevel%"
popd
exit /b %cnc_exit%
