@echo off
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "DesktopPet" /f >nul 2>nul
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "PurrPal" /f >nul 2>nul
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "DesktopCat" /f >nul 2>nul
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Desktop Cat.lnk" >nul 2>nul
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Desktop Pet.lnk" >nul 2>nul
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\PurrPal.lnk" >nul 2>nul
echo.
echo  Done. Desktop Pet will no longer start with Windows.
timeout /t 4 >nul
