@echo off
setlocal
echo ==========================================
echo   Uninstalling Desktop Pet...
echo ==========================================

taskkill /f /im DesktopPet.exe >nul 2>nul
taskkill /f /im PurrPal.exe >nul 2>nul
taskkill /f /im CatPet.exe >nul 2>nul

reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "DesktopPet" /f >nul 2>nul
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "PurrPal" /f >nul 2>nul
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "DesktopCat" /f >nul 2>nul

set "INSTALL_DIR=%LocalAppData%\Programs\DesktopPet"
if exist "%INSTALL_DIR%" rmdir /s /q "%INSTALL_DIR%"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$desktop = [Environment]::GetFolderPath('Desktop'); ^
   $startMenu = [Environment]::GetFolderPath('Programs'); ^
   $startup = [Environment]::GetFolderPath('Startup'); ^
   foreach ($dir in @($desktop, $startMenu, $startup)) { ^
     foreach ($name in @('Desktop Pet.lnk', 'PurrPal.lnk', 'Desktop Cat.lnk')) { ^
       $lnk = Join-Path $dir $name; ^
       if (Test-Path $lnk) { Remove-Item $lnk -Force -ErrorAction SilentlyContinue }; ^
     }; ^
   }; ^
   foreach ($name in @('Desktop Pet Uninstall.lnk', 'PurrPal Uninstall.lnk', 'Desktop Cat Uninstall.lnk')) { ^
     $uninstall = Join-Path $startMenu $name; ^
     if (Test-Path $uninstall) { Remove-Item $uninstall -Force -ErrorAction SilentlyContinue }; ^
   }"

echo.
echo Desktop Pet uninstalled successfully!
pause
