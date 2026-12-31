"""Wo liegen die Dateien? Als EXE: eigene Daten neben der EXE, Mitgeliefertes darin."""
import sys
from pathlib import Path

ALS_EXE = getattr(sys, "frozen", False)
DATEN = Path(sys.executable).parent if ALS_EXE else Path(__file__).parent
MITGELIEFERT = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))


def spieldatei(name):
    """Selbst ausgelesene Datei, sonst die mitgelieferte aus dem Ordner daten."""
    eigene = DATEN / name
    return eigene if eigene.exists() else MITGELIEFERT / "daten" / name
