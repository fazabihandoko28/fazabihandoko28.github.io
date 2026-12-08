@echo off
setlocal DisableDelayedExpansion
if "%~1"=="" goto help
if /i "%~1"=="help" goto help
if /i "%~1"=="dashboard" goto dashboard
if /i "%~1"=="status" goto python
if /i "%~1"=="radar-check" goto python
if /i "%~1"=="test" goto python
echo Perintah tidak dikenal. Jalankan hanz help.
exit /b 2

:help
echo HANZCUAN Command Center
echo   hanz dashboard    Buka dashboard Swing
echo   hanz status       Lihat hasil GitHub Actions terbaru
echo   hanz radar-check  Cek tanggal data monitor dengan akses baca saja
echo   hanz test         Jalankan uji pemulihan watchdog dan CMD
exit /b 0

:dashboard
start "" "https://fazabihandoko28.github.io/dashboard/swing/"
exit /b %errorlevel%

:python
set "HANZ_PYTHON=py -3"
where py >nul 2>&1
if not errorlevel 1 goto run
set "HANZ_PYTHON=python"
where python >nul 2>&1
if not errorlevel 1 goto run
echo Python 3 diperlukan. Periksa dengan py -3 --version.
exit /b 2

:run
pushd "%~dp0" || exit /b 2
set "PYTHONPATH=%CD%\src"
if /i "%~1"=="status" %HANZ_PYTHON% -B tools\hanz_status.py
if /i "%~1"=="radar-check" %HANZ_PYTHON% -B -m hanz_app.autonomous_watchdog --check-only
if /i "%~1"=="test" %HANZ_PYTHON% -B -m unittest discover -s tests -p test_autonomous_watchdog.py -v
set "HANZ_RESULT=%errorlevel%"
popd
exit /b %HANZ_RESULT%
