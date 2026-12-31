"""Die EXE holt sich neue Versionen selbst von GitHub. Eigene Dateien bleiben unberührt."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from pfade import ALS_EXE, DEV
from version import VERSION

NEUESTE = "https://api.github.com/repos/MarvinMan98/MeinTruckNavi/releases/latest"


def holen(url, ziel):
    """Lädt mit Python, notfalls mit dem curl von Windows."""
    try:
        with urllib.request.urlopen(url, timeout=20) as a, open(ziel, "wb") as f:
            shutil.copyfileobj(a, f)
    except OSError:
        subprocess.run(["curl", "-s", "-L", "-f", "--max-time", "300", "-o", str(ziel), url], check=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def pruefen():
    if not ALS_EXE:
        return
    exe = Path(sys.executable)
    alt, neu = exe.with_suffix(".alt"), exe.with_suffix(".neu")
    info = exe.with_suffix(".info")
    try:
        alt.unlink(missing_ok=True)
    except OSError:
        pass                        # alte Version läuft noch
    try:
        holen(NEUESTE, info)
        release = json.loads(info.read_text(encoding="utf-8"))
        nummer = int(release["tag_name"].lstrip("v"))
        if nummer <= VERSION:
            return
        datei = next(a for a in release["assets"] if a["name"] == ("MeinTruckNavi-Dev.exe" if DEV else "MeinTruckNavi.exe"))
        print(f"Neue {release.get('name') or nummer} wird geladen ...")
        holen(datei["browser_download_url"], neu)
        inhalt = neu.read_bytes()
        summe = "sha256:" + hashlib.sha256(inhalt).hexdigest()
        if len(inhalt) != datei["size"] or datei.get("digest") not in (None, summe):
            raise ValueError("Download unvollständig")
        os.replace(exe, alt)
        try:
            os.replace(neu, exe)
        except OSError:
            os.replace(alt, exe)    # zurück zur alten Version
            raise
    except Exception as fehler:     # ohne Internet läuft die vorhandene Version weiter
        print(f"Keine Update-Prüfung möglich ({fehler}).")
        return
    finally:
        for rest in (info, neu):
            rest.unlink(missing_ok=True)
    print("Update installiert, starte neu ...")
    umgebung = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    subprocess.Popen([str(exe), *sys.argv[1:]], env=umgebung)
    return True
