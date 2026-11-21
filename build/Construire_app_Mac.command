#!/bin/bash
# Construit dist/MWavesMidiOSC (exécutable autonome, aucune installation de Python nécessaire ensuite)
cd "$(dirname "$0")/.." || exit 1
if [ ! -x ".venv/bin/python" ]; then
  echo "Lance d'abord Lancer_Mac.command une fois pour créer l'environnement."
  read -r -p "Entrée pour fermer…"; exit 1
fi
.venv/bin/python -m pip install -q pyinstaller
.venv/bin/python -m PyInstaller --noconfirm --onefile --name MWavesMidiOSC \
  --add-data "web:web" \
  --collect-all rtmidi --collect-submodules pygame \
  mwaves_midi_osc.py
echo
echo "Terminé : dist/MWavesMidiOSC  (double-clic pour lancer ; au premier lancement :"
echo "clic droit > Ouvrir pour passer l'avertissement Gatekeeper)"
read -r -p "Entrée pour fermer…"
