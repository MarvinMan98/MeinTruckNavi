"""Wo liegen die Dateien? Als EXE: eigene Daten neben der EXE, Mitgeliefertes darin."""
import sys
from pathlib import Path

ALS_EXE = getattr(sys, "frozen", False)
DATEN = Path(sys.executable).parent if ALS_EXE else Path(__file__).parent
MITGELIEFERT = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
