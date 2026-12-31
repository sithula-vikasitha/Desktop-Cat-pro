@echo off
setlocal
cd /d "%~dp0"
title Desktop Pet

rem --- portable version: just run the exe
if exist "DesktopPet.exe" (
  start "" "DesktopPet.exe"
  exit /b 0
)

rem --- script version: needs Python (installed automatically the first time)
set "PYW="
call :findpy
if defined PYW goto run

echo.
echo  Setting up Desktop Pet for the first time...
echo  Installing Python - this takes 1-3 minutes, needs internet. Please wait.
echo.
winget install -e --id Python.Python.3.12 --source winget --scope user --silent --accept-package-agreements --accept-source-agreements
call :findpy
if defined PYW goto run

echo  Downloading Python from python.org...
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $ProgressPreference='SilentlyContinue'; Invoke-WebRequest https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe -OutFile $env:TEMP\pyinst.exe"
echo  Installing Python (no window will appear, please wait)...
"%TEMP%\pyinst.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_tcltk=1
call :findpy
if defined PYW goto run

echo.
echo  Could not install Python automatically.
echo  Please install it from https://www.python.org/downloads/  then run this file again.
pause
exit /b 1

:run
start "" "%PYW%" cat_pet.py
exit /b 0

:findpy
where pythonw >nul 2>nul && set "PYW=pythonw"
if not defined PYW for /d %%D in ("%LocalAppData%\Programs\Python\Python3*") do if exist "%%D\pythonw.exe" set "PYW=%%D\pythonw.exe"
exit /b 0
