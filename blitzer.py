"""Merkt sich Blitzer: Jedes Mal, wenn das Spiel "geblitzt" meldet, wird die Stelle gespeichert."""
from pfade import DATEN, spieldatei
import json
import math
import threading
from pathlib import Path

DATEI = DATEN / "blitzer.json"
sperre = threading.Lock()
letzter_stand = None               # das Spiel kippt diesen Wert bei jeder Strafe um

try:
    orte = json.loads(DATEI.read_text(encoding="utf-8"))
except (OSError, ValueError):
    orte = []

# alle festen Blitzer aus den Spieldateien (siehe blitzer_werkzeug)
try:
    fest = json.loads(spieldatei("blitzer_fest.json").read_text(encoding="utf-8"))
except (OSError, ValueError):
    fest = []


def alle():
    """Feste Blitzer plus die selbst erlebten, ohne Doppelte."""
    return fest + [o for o in orte if not any(math.dist(o, f) < 80 for f in fest)]


def pruefen(daten):
    global letzter_stand
    if not daten.get("verbunden") or "strafe" not in daten:
        return
    with sperre:
        neu = daten["strafe"] != letzter_stand and letzter_stand is not None
        letzter_stand = daten["strafe"]
        if not neu or daten["vergehen"] != "speeding_camera":
            return
        x, z = round(daten["x"]), round(daten["z"])
        if any(math.hypot(x - bx, z - bz) < 80 for bx, bz in orte):
            return
        orte.append([x, z])
        DATEI.write_text(json.dumps(orte), encoding="utf-8")
