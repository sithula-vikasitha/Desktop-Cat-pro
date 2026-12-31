@echo off
setlocal
cd /d "%~dp0"
echo Building DesktopPet.exe ...
set "PY="
where py >nul 2>nul && set "PY=py"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY for /d %%D in ("%LocalAppData%\Programs\Python\Python3*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY (
  echo Python is missing. Double-click "1. Start Cat.bat" once first - it installs Python - then run this again.
  pause
  exit /b 1
)
"%PY%" -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
  "%PY%" -m pip install pyinstaller
  if errorlevel 1 (
    echo Could not install PyInstaller.
    pause
    exit /b 1
  )
)
"%PY%" -m PyInstaller --noconfirm --clean DesktopPet.spec
if errorlevel 1 (
  echo DesktopPet.exe build failed - see messages above.
  pause
  exit /b 1
)
if not exist "dist\DesktopPet.exe" (
  echo Build failed - see messages above.
  pause
  exit /b 1
)
rmdir /s /q "Customer_Package" 2>nul
mkdir "Customer_Package"
copy /y "README for customer.txt" "Customer_Package\" >nul
if not exist "build\Setup" mkdir "build\Setup"
if exist "build\Setup\payload" rmdir /s /q "build\Setup\payload"
mkdir "build\Setup\payload"
copy /y "dist\DesktopPet.exe" "build\Setup\payload\" >nul
copy /y "cat_icon.ico" "build\Setup\payload\" >nul
copy /y "frames\idle_1.png" "build\Setup\payload\" >nul
copy /y "Uninstall_DesktopPet.bat" "build\Setup\payload\" >nul
"%PY%" -m PyInstaller --noconfirm --clean --noconsole --onefile --name setup --icon "%CD%\cat_icon.ico" --add-data "%CD%\build\Setup\payload;payload" --distpath "Customer_Package" --workpath "build\Setup\work" --specpath "build\Setup" setup_installer.py
if errorlevel 1 (
  echo Setup.exe build failed - see messages above.
  pause
  exit /b 1
)
if not exist "Customer_Package\setup.exe" (
  echo Setup.exe was not created.
  pause
  exit /b 1
)
rmdir /s /q "build" 2>nul
rmdir /s /q "dist" 2>nul
echo.
echo  DONE! Customers can double-click Customer_Package\setup.exe to install.
echo  Zip the "Customer_Package" folder to share it.
echo  Customers do NOT need Python.
explorer "Customer_Package"
pause
