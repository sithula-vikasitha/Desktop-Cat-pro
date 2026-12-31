@echo off
setlocal
set "DIR=%~dp0"

rem Remove legacy startup shortcuts so Windows does not show permission warnings or launch duplicates
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Desktop Cat.lnk" >nul 2>nul
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Desktop Pet.lnk" >nul 2>nul
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\PurrPal.lnk" >nul 2>nul
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "PurrPal" /f >nul 2>nul
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "DesktopCat" /f >nul 2>nul

if exist "%DIR%DesktopPet.exe" (
  reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "DesktopPet" /t REG_SZ /d "\"%DIR%DesktopPet.exe\"" /f >nul
  echo.
  echo  Done! Desktop Pet will now start automatically with Windows (no permission prompt).
  timeout /t 4 >nul
  exit /b 0
)

if exist "%LocalAppData%\Programs\DesktopPet\DesktopPet.exe" (
  reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "DesktopPet" /t REG_SZ /d "\"%LocalAppData%\Programs\DesktopPet\DesktopPet.exe\"" /f >nul
  echo.
  echo  Done! Desktop Pet will now start automatically with Windows (no permission prompt).
  timeout /t 4 >nul
  exit /b 0
)

set "PYW="
where pythonw >nul 2>nul && for /f "delims=" %%P in ('where pythonw') do if not defined PYW set "PYW=%%P"
if not defined PYW for /d %%D in ("%LocalAppData%\Programs\Python\Python3*") do if exist "%%D\pythonw.exe" set "PYW=%%D\pythonw.exe"
if not defined PYW (
  echo.
  echo  Python was not found. Run "1. Start Cat.bat" first or install using setup.exe.
  pause
  exit /b 1
)

reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "DesktopPet" /t REG_SZ /d "\"%PYW%\" \"%DIR%cat_pet.py\"" /f >nul
echo.
echo  Done! Desktop Pet will now start automatically with Windows (no permission prompt).
timeout /t 4 >nul
