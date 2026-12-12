@echo off
rem ===== Crea l'eseguibile e l'installer di HAM RADIO VIRTUAL MIKE =====
rem Metti in questa cartella (es. C:\VirtualMike, NON dentro OneDrive):
rem   VirtualMike_IZ6KCQ.py, VirtualMike_IZ6KCQ.iss, VirtualMike_IZ6KCQ.ico e questo file.
rem Serve Inno Setup 6 (gratuito): https://jrsoftware.org/isinfo.php
cd /d "%~dp0"

echo.
echo [1/2] Creo l'eseguibile con PyInstaller...
python -m PyInstaller --clean --noconfirm --onefile --windowed --uac-admin --icon VirtualMike_IZ6KCQ.ico --name VirtualMike_IZ6KCQ VirtualMike_IZ6KCQ.py
if errorlevel 1 goto errore
if not exist "dist\VirtualMike_IZ6KCQ.exe" goto errore

echo.
echo [2/2] Creo l'installer con Inno Setup...
set ISCC=
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
if "%ISCC%"=="" goto noinno
"%ISCC%" VirtualMike_IZ6KCQ.iss
if errorlevel 1 goto errore

echo.
echo FATTO. L'installer e' nella cartella "installer":
dir /b installer\*.exe
pause
exit /b 0

:noinno
echo.
echo Inno Setup 6 non trovato. Installalo da https://jrsoftware.org/isinfo.php
echo poi rilancia questo file. L'eseguibile e' comunque pronto in dist\VirtualMike_IZ6KCQ.exe
pause
exit /b 1

:errore
echo.
echo ERRORE: guarda i messaggi qui sopra.
pause
exit /b 1
