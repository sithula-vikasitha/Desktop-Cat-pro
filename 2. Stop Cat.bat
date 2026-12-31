@echo off
taskkill /f /im DesktopPet.exe >nul 2>nul
taskkill /f /im PurrPal.exe >nul 2>nul
taskkill /f /im CatPet.exe >nul 2>nul
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*cat_pet.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo.
echo  Desktop Pet has gone to sleep.  Double-click "1. Start Cat.bat" to wake her up.
timeout /t 3 >nul
