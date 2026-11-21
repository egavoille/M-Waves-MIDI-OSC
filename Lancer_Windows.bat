@echo off
chcp 65001 >nul
title M-Waves MIDI-OSC
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
  set "PY=py -3"
) else (
  set "PY=python"
)

if not exist ".venv\Scripts\python.exe" (
  echo Premiere installation : creation de l'environnement Python...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo.
    echo Python est introuvable. Installe-le depuis https://www.python.org/downloads/
    echo en cochant "Add python.exe to PATH", puis relance ce fichier.
    pause
    exit /b 1
  )
)

".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Installation des dependances impossible. Verifie la connexion internet.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" mwaves_midi_osc.py %*
pause
