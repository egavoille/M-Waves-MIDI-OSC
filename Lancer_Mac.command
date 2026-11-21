#!/bin/bash
# Double-clic dans le Finder pour lancer M-Waves MIDI→OSC
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 est introuvable."
  echo "Installe-le depuis https://www.python.org/downloads/ puis relance ce fichier."
  read -r -p "Entrée pour fermer…"
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "Première installation : création de l'environnement Python…"
  python3 -m venv .venv || { read -r -p "Échec. Entrée pour fermer…"; exit 1; }
fi

.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt \
  || { echo "Installation des dépendances impossible (connexion internet ?)."; read -r -p "Entrée pour fermer…"; exit 1; }

exec .venv/bin/python mwaves_midi_osc.py "$@"
