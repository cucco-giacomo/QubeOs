"""Avvia il Qube Developer Kit (doppio clic): crea, prova ed esporta pacchetti di suoni, musiche e icone."""
import runpy
import sys
from pathlib import Path

here = Path(__file__).resolve().parent.parent  # sviluppo -> sorgente
sys.argv[0] = str(here / "tools" / "qdk.py")
sys.path.insert(0, str(here / "tools"))       # le schede in file a parte (qdk_case.py) stanno accanto a qdk.py
runpy.run_path(str(here / "tools" / "qdk.py"), run_name="__main__")
