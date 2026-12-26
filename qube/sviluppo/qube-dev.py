"""Collegamento per avviare Qube dal sorgente: python3 sviluppo/qube-dev.py.
Avvia src/main.py con lo stesso Python; gli argomenti vengono passati così come sono."""
import os
import runpy
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # sviluppo -> sorgente
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(ROOT)
sys.argv[0] = os.path.join(SRC, "main.py")
runpy.run_path(sys.argv[0], run_name="__main__")
