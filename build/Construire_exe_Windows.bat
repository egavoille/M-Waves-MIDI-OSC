@echo off
rem Construit dist\MWavesMidiOSC.exe (un seul fichier, aucune installation de Python necessaire ensuite)
cd /d "%~dp0\.."
if not exist ".venv\Scripts\python.exe" (
  echo Lance d'abord Lancer_Windows.bat une fois pour creer l'environnement.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install -q pyinstaller
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --onefile --name MWavesMidiOSC ^
  --add-data "web;web" ^
  --collect-all rtmidi --collect-submodules pygame ^
  mwaves_midi_osc.py
echo.
echo Termine : dist\MWavesMidiOSC.exe
pause
