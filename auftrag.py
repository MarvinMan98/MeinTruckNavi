"""Fahrtenbuch: merkt sich den laufenden Auftrag, alle Kosten und die Abrechnung."""
from pfade import DATEN
import json
import threading
from pathlib import Path

DATEI = DATEN / "fahrtenbuch.json"
sperre = threading.Lock()
speichern_an = True                # im Testmodus wird nichts gespeichert

# Ereignis -> Feld mit dem Betrag. Das Spiel kippt den Ereigniswert bei jedem Mal um.
KOSTEN = {"maut": "maut_betrag", "faehre": "faehre_betrag",
          "zug": "zug_betrag", "strafe": "strafe_betrag"}
EREIGNISSE = list(KOSTEN) + ["geliefert", "abgebrochen"]

try:
    buch = json.loads(DATEI.read_text(encoding="utf-8"))
except (OSError, ValueError):
    buch = {"nummer": 0, "aktuell": None, "abrechnung": None}

vorher = None                      # letzter Stand des Spiels
offen = []                         # Ereignisse, deren Betrag beim nächsten Mal gelesen wird
tanken_liter = 0.0                 # laufender Tankvorgang


def neuer_auftrag(d):
    buch["nummer"] += 1
    neu = {"nummer": buch["nummer"], "schluessel": schluessel(d), "fracht": d["fracht"],
            "von": d.get("start_stadt", ""), "von_firma": d.get("start_firma", ""),
            "nach": d["stadt"], "nach_firma": d["firma"],
            "verguetung": d.get("verguetung", 0), "km_geplant": d.get("km_geplant", 0),
            "gewicht": d.get("gewicht", 0), "frist": d.get("frist", 0),
            "start_zeit": d.get("spielzeit", 0), "maut": 0, "faehre": 0, "zug": 0,
            "strafe": 0, "liter": 0, "tankstopps": 0,
            "fahrer": d.get("profil", ""), "lkw": d.get("lkw", "")}
    if d.get("bus"):
        halte = d["bus"]["haltestellen"]
        neu.update(art="bus", nach=halte[-1]["name"], gaeste=sum(h["gaeste"] for h in halte[1:]),
                   haltestellen=[{"name": h["name"], "plan": h["plan"]} for h in halte])
    return neu


def schluessel(d):
    if d.get("bus"):                   # bleibt gleich, während die Haltestellen abgehakt werden
        return "bus|" + "|".join(f'{h["id"]}@{h["plan"]}' for h in d["bus"]["haltestellen"])
    return "|".join(str(d.get(k, "")) for k in ("fracht", "stadt", "firma", "frist", "verguetung"))


def pruefen(d):
    """Wird mehrmals pro Sekunde mit dem aktuellen Spielstand aufgerufen."""
    global vorher, tanken_liter
    with sperre:
        if not d.get("verbunden"):
            vorher = None
            offen.clear()
            return
        alt = json.dumps(buch)
        auftrag = buch["aktuell"]

        # 1) Ereignisse vom letzten Durchlauf abrechnen
        for art in offen:
            if art in KOSTEN:
                if auftrag:
                    auftrag[art] += d.get(KOSTEN[art], 0)
            elif auftrag:
                geliefert = art == "geliefert"
                buch["abrechnung"] = {
                    **auftrag, "geliefert": geliefert,
                    "erloes": d.get("erloes", 0) if geliefert else -d.get("abbruch_strafe", 0),
                    "xp": d.get("xp", 0) if geliefert else 0,
                    "km": d.get("km_gefahren", 0) if geliefert else 0,
                    "schaden": d.get("frachtschaden", 0) if geliefert else 0,
                    "ende_zeit": d.get("spielzeit", 0),
                    "dauer_min": max(0, d.get("spielzeit", 0) - auftrag["start_zeit"])}
                if auftrag.get("art") == "bus":
                    buch["abrechnung"].update(
                        erloes=d.get("bus_erloes", 0) if geliefert else -d.get("bus_strafe", 0),
                        xp=d.get("bus_xp", 0) if geliefert else 0,
                        km=d.get("bus_km", 0) if geliefert else 0, schaden=0,
                        zufriedenheit=d.get("bus_zufriedenheit", 0) if geliefert else 0)
                buch["erledigt"] = auftrag["schluessel"]   # nicht gleich wieder anlegen
                buch["aktuell"] = auftrag = None
        fertig = any(a in ("geliefert", "abgebrochen") for a in offen)
        offen.clear()

        # 2) neue Ereignisse merken
        if vorher:
            offen.extend(a for a in EREIGNISSE if d.get("ereignis_" + a) != vorher.get("ereignis_" + a))

        # 3) neuer Auftrag?
        if not d.get("auftrag"):
            buch.pop("erledigt", None)
        if d.get("auftrag") and not fertig and buch.get("erledigt") != schluessel(d) and (not auftrag or auftrag["schluessel"] != schluessel(d)):
            buch["aktuell"] = auftrag = neuer_auftrag(d)

        # 4) Tanken: der Füllstand steigt, während der LKW steht
        if vorher:
            mehr = d.get("tank", 0) - vorher.get("tank", 0)
            steht = abs(d.get("v", 0)) < 0.5
            if steht and mehr > 0:
                tanken_liter += mehr
            elif not steht and tanken_liter:
                if auftrag and tanken_liter > 5:
                    auftrag["liter"] += round(tanken_liter)
                    auftrag["tankstopps"] += 1
                tanken_liter = 0.0
        vorher = d

        neu = json.dumps(buch)
        if neu != alt and speichern_an:
            DATEI.write_text(neu, encoding="utf-8")


def stand():
    with sperre:
        return json.loads(json.dumps(buch))
