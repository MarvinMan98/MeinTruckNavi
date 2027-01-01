"""Wo liegt eine Bushaltestelle? Selbst angefahrene, sonst aus den Spieldateien, sonst Stadtmitte."""
from pfade import DATEN, spieldatei
import json
import math
import re
from pathlib import Path

ORDNER = DATEN
GELERNT = ORDNER / "bushalte_gelernt.json"
MITSCHNITT = ORDNER / "bus_mitschnitt.txt"


def laden(datei, sonst):
    try:
        return json.loads(datei.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return sonst


gelernt = laden(GELERNT, {})                 # Kennung -> [x, z]
aus_spiel = laden(spieldatei("bushalte.json"), [])
vorher = {}                                  # Kennung -> war schon erledigt?
geschrieben = None


def teile(wort):
    return [t for t in re.split(r"[^a-z0-9]+", wort.casefold()) if t]


def stadt_finden(halt, staedte):
    """Sucht die Stadt in Kennung und Name. staedte: Ortsliste der Karte (art == city)."""
    worte = teile(halt["id"]) + teile(halt["name"])
    text = " " + " ".join(teile(halt["name"])) + " "
    treffer = [s for s in staedte
               if s["stadt"].casefold() in worte or " " + " ".join(teile(s["name"])) + " " in text]
    return max(treffer, key=lambda s: len(s["name"]), default=None)


def ort(halt, staedte):
    if halt["id"] in gelernt:
        return tuple(gelernt[halt["id"]])
    if halt.get("typ") != "city":            # Aussichtspunkte u. ä. haben eine eigene Kennung
        for h in aus_spiel:
            if h.get("id") == halt["id"]:
                return (h["x"], h["z"])
    stadt = stadt_finden(halt, staedte)
    if not stadt:
        return None
    mitte = (stadt["x"], stadt["z"])
    eigene = [h for h in aus_spiel if h["stadt"] == stadt["stadt"]]
    bahnhoefe = [h for h in aus_spiel if h["art"] == "bahnhof" and math.dist((h["x"], h["z"]), mitte) < 2500]
    for auswahl in (bahnhoefe, eigene):
        if auswahl:
            h = min(auswahl, key=lambda h: math.dist((h["x"], h["z"]), mitte))
            return (h["x"], h["z"])
    return mitte


def beobachten(liste, fahrt, x, z, schreiben=True, mitschnitt=False):
    """Merkt sich den Platz, an dem eine Haltestelle abgehakt wurde, und protokolliert die Rohdaten."""
    global geschrieben
    for h in fahrt["haltestellen"]:
        if vorher.get(h["id"]) is False and h["erledigt"] and h["id"]:
            gelernt[h["id"]] = [round(x), round(z)]
            if schreiben:
                GELERNT.write_text(json.dumps(gelernt), encoding="utf-8")
        vorher[h["id"]] = h["erledigt"]
    if schreiben and mitschnitt and liste != geschrieben:
        geschrieben = list(liste)
        with MITSCHNITT.open("a", encoding="utf-8") as datei:
            datei.write(json.dumps({"x": round(x), "z": round(z), "werte": liste}, ensure_ascii=False) + "\n")


def umkreis(x, z, radius):
    """Alle Haltestellen für die Karte, dicht beieinanderliegende nur einmal."""
    orte = [(h["x"], h["z"]) for h in aus_spiel] + [tuple(o) for o in list(gelernt.values())]
    ergebnis = []
    for a, b in orte:
        if abs(a - x) < radius and abs(b - z) < radius and not any(math.dist((a, b), o) < 60 for o in ergebnis):
            ergebnis.append((a, b))
    return ergebnis
