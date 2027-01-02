"""Name des ETS2-Profils für den Frachtbrief.

Das Spiel meldet den Namen nicht. Er steckt aber im Ordnernamen des Profils (als Hex-Zahlen).
Genommen wird das Profil, in dem zuletzt etwas gespeichert wurde.
"""
import sys
import time
from pathlib import Path

zuletzt, gemerkt = 0.0, ""


def dokumente():
    """Der Ordner "Dokumente", auch wenn Windows ihn z. B. nach OneDrive verlegt hat."""
    if sys.platform == "win32":
        import ctypes
        pfad = ctypes.create_unicode_buffer(520)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, pfad) == 0:
            return Path(pfad.value)
    return Path.home() / "Documents"


def entschluesseln(ordner):
    try:
        return bytes.fromhex(ordner).decode("utf-8").strip()
    except ValueError:
        return ""


def stand(ordner):
    """Wann zuletzt in diesem Profil gespeichert wurde."""
    zeiten = [0.0]
    for muster in ("*", "save/*"):
        for datei in ordner.glob(muster):
            try:
                zeiten.append(datei.stat().st_mtime)
            except OSError:
                pass
    return max(zeiten)


def suchen(spielordner):
    profile = [o for art in ("profiles", "steam_profiles") for o in (spielordner / art).glob("*")
               if o.is_dir() and entschluesseln(o.name)]
    return entschluesseln(max(profile, key=stand).name) if profile else ""


def name():
    """Wird oft aufgerufen, schaut aber nur alle 30 Sekunden auf die Festplatte."""
    global zuletzt, gemerkt
    if not zuletzt or time.monotonic() - zuletzt > 30:
        zuletzt = time.monotonic()
        try:
            gemerkt = suchen(dokumente() / "Euro Truck Simulator 2")
        except OSError:
            pass
    return gemerkt
