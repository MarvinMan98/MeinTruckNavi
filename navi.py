"""MeinTruckNavi - Etappe 2: Live-Daten, Karte und Route auf dem Handy.

Start:     python navi.py          (mit laufendem Spiel)
Testmodus: python navi.py --demo   (ohne Spiel, mit Beispielwerten)
"""
import traceback
from pfade import ALS_EXE, DATEN, DEV, MITGELIEFERT
import update
import version
import json
import socket
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import auftrag
import blitzer
import bus
import haltorte
from karte import Karte

PORT = 8000
GROESSE = 32 * 1024                 # Größe des Speicherbereichs des Plugins
NAME_BUS = "Local\\TSGPSTelemetry"   # TruckSim-GPS-Plugin (kann auch Busaufträge)
NAME = "Local\\SCSTelemetry"        # so heißt er beim RenCloud-Plugin
DEMO = "--demo" in sys.argv
KARTE = None                        # wird beim Start geladen


def speicher_lesen(name, groesse=GROESSE):
    """Liefert eine Kopie eines Speicherbereichs oder None, wenn es ihn nicht gibt."""
    import ctypes
    from ctypes import wintypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenFileMappingW.restype = wintypes.HANDLE
    k.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k.MapViewOfFile.restype = ctypes.c_void_p
    k.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                wintypes.DWORD, ctypes.c_size_t]
    k.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
    k.CloseHandle.argtypes = [wintypes.HANDLE]

    lesen = 0x0004                  # nur lesen, nichts verändern
    griff = k.OpenFileMappingW(lesen, False, name)
    if not griff:
        return None
    try:
        adresse = k.MapViewOfFile(griff, lesen, 0, 0, groesse)
        if not adresse:
            return None
        try:
            return ctypes.string_at(adresse, groesse)
        finally:
            k.UnmapViewOfFile(adresse)
    finally:
        k.CloseHandle(griff)


def auswerten(roh):
    """Holt die einzelnen Werte aus den Rohdaten (Zahl = Position im Speicher)."""
    def zahl(art, position):
        return struct.unpack_from("<" + art, roh, position)[0]

    def text(position):
        return roh[position:position + 64].split(b"\0")[0].decode("utf-8", "replace")

    if roh is None or not zahl("?", 0):
        return {"verbunden": False}
    return {
        "verbunden": True,
        "pause": zahl("?", 4),
        "version": zahl("I", 40),
        "gang": zahl("i", 508),
        "tempo": abs(zahl("f", 948)) * 3.6,        # m/s -> km/h
        "v": zahl("f", 948),                       # m/s, rückwärts negativ
        "limit": max(zahl("f", 1068), 0) * 3.6,
        "tank": zahl("f", 1000),
        "tank_max": zahl("f", 704),
        "reichweite": zahl("f", 1008),
        "strecke_km": zahl("f", 1060) / 1000,
        "zeit_min": zahl("f", 1064) / 60,          # Spielzeit
        "auftrag": zahl("?", 4300),
        "fracht": text(2620),
        "lkw": (text(2364) + " " + text(2492)).strip(),
        "stadt": text(2748),
        "firma": text(2876),
        "stadt_id": text(2684),
        "strafe": zahl("?", 4304),
        "massstab": zahl("f", 700),                # Spielzeit je echter Zeit
        "spielzeit": zahl("I", 64),                # Minuten seit Montag 0 Uhr
        "frist": zahl("I", 88),
        "km_geplant": zahl("I", 100),
        "gewicht": zahl("f", 748),
        "verguetung": zahl("Q", 4000),
        "start_stadt": text(3004),
        "start_firma": text(3132),
        "ereignis_maut": zahl("?", 4305),
        "ereignis_faehre": zahl("?", 4306),
        "ereignis_zug": zahl("?", 4307),
        "ereignis_strafe": zahl("?", 4304),
        "ereignis_geliefert": zahl("?", 4303),
        "ereignis_abgebrochen": zahl("?", 4302),
        "abbruch_strafe": zahl("q", 4200),
        "erloes": zahl("q", 4208),
        "strafe_betrag": zahl("q", 4216),
        "maut_betrag": zahl("q", 4224),
        "faehre_betrag": zahl("q", 4232),
        "zug_betrag": zahl("q", 4240),
        "xp": zahl("i", 640),
        "frachtschaden": zahl("f", 1456),
        "km_gefahren": zahl("f", 1460),
        "vergehen": text(3436),
        "x": zahl("d", 2200),                      # Ost
        "z": zahl("d", 2216),                      # Süd
        "kurs": zahl("d", 2224),                   # 0..1, 0 = Norden, gegen den Uhrzeigersinn
    }


letzter_bus = []


def bus_ergaenzen(d, liste):
    """Baut die Busfahrt in dieselben Felder ein wie einen Frachtauftrag."""
    global letzter_bus
    if liste is None:                 # gerade beim Schreiben: letzten Stand behalten
        liste = letzter_bus
    letzter_bus = liste
    fahrt = bus.auftrag(liste)
    if not fahrt or d.get("auftrag"):
        return d
    halte, i = fahrt["haltestellen"], fahrt["naechste"]
    ziel = halte[i if i is not None else -1]
    if d.get("x") is not None:
        haltorte.beobachten(liste, fahrt, d["x"], d["z"], schreiben=not DEMO, mitschnitt=DEV)
    d.update(auftrag=True, bus=fahrt, fracht="Busfahrt", firma="", gewicht=0,
             stadt=ziel["name"], stadt_id=ziel["id"],
             start_stadt=halte[0]["name"], start_firma="", frist=halte[-1]["plan"],
             km_geplant=fahrt["km"], verguetung=fahrt["verguetung"])
    return d


def spiel_lesen():
    roh = speicher_lesen(NAME_BUS)
    if roh is None:                   # altes Plugin: alles außer Busaufträgen
        return auswerten(speicher_lesen(NAME))
    d = auswerten(roh)
    if not d["verbunden"] or d["version"] < 16:
        return d

    def zahl(art, position):
        return struct.unpack_from("<" + art, roh, position)[0]

    # Ende einer Busfahrt meldet das Spiel getrennt von der Fracht
    d["ereignis_geliefert"] = (d["ereignis_geliefert"], zahl("?", 30088))
    d["ereignis_abgebrochen"] = (d["ereignis_abgebrochen"], zahl("?", 30089))
    d.update(bus_erloes=zahl("q", 30056), bus_strafe=zahl("q", 30064), bus_xp=zahl("i", 30072),
             bus_zufriedenheit=zahl("f", 30076), bus_km=zahl("f", 30080))
    return bus_ergaenzen(d, bus.eintraege(speicher_lesen(bus.NAME, bus.GROESSE)))


def demo_daten():
    return {"verbunden": True, "pause": False, "version": 12, "gang": 11, "lkw": "Volvo FH6",
            "tempo": 78.4, "v": 0, "limit": 80, "tank": 430, "tank_max": 700,
            "reichweite": 1280, "strecke_km": 342.6, "zeit_min": 275,
            "auftrag": True, "fracht": "Maschinenteile", "stadt": "Hamburg",
            "firma": "Beispiel GmbH", "stadt_id": "hamburg", "massstab": 19,
            "spielzeit": 2000, "frist": 2900, "km_geplant": 355, "gewicht": 18500,
            "verguetung": 14250, "start_stadt": "Berlin", "start_firma": "Muster AG",
            **demo_position()}


def demo_fahrt():
    d = demo_daten()
    if "--bus" in sys.argv:
        d.update(auftrag=False, version=16)
        bus_ergaenzen(d, bus.eintraege(bus.beispiel()))
    return d


def demo_position():
    berlin = next(o for o in KARTE.orte if o["art"] == "city" and o["stadt"] == "berlin")
    return {"x": berlin["x"], "z": berlin["z"], "kurs": 0.25}


letzte_daten = {"verbunden": False}
bereit = False
letzte_anfrage = 0.0


MITSCHNITT = DATEN / "auftrag_mitschnitt.txt"
letzter_eintrag = None


def mitschneiden(d):
    """Hält fest, was das Spiel bei jedem Auftragswechsel meldet (zur Fehlersuche bei Multidrop)."""
    global letzter_eintrag
    if DEMO or not DEV or not d.get("verbunden"):
        return
    felder = ("auftrag", "fracht", "start_stadt", "stadt", "firma", "verguetung", "km_geplant",
              "ereignis_geliefert", "ereignis_abgebrochen")
    eintrag = {k: d.get(k) for k in felder}
    if eintrag == letzter_eintrag:
        return
    letzter_eintrag = eintrag
    zeile = {"uhr": time.strftime("%d.%m. %H:%M:%S"), **eintrag,
             "strecke_km": round(d["strecke_km"], 1), "x": round(d["x"]), "z": round(d["z"])}
    with MITSCHNITT.open("a", encoding="utf-8") as datei:
        datei.write(json.dumps(zeile, ensure_ascii=False) + "\n")


def ueberwachen():
    """Läuft im Hintergrund, damit nichts verpasst wird, auch wenn das Handy aus ist."""
    global letzte_daten
    while True:
        try:
            daten = demo_fahrt() if DEMO else spiel_lesen()
            blitzer.pruefen(daten)
            auftrag.pruefen(daten)
            mitschneiden(daten)
            letzte_daten = daten
        except Exception as fehler:      # ein Fehler darf die Überwachung nicht beenden
            print("Fehler beim Lesen:", fehler)
            time.sleep(2)
        time.sleep(0.1)


def spieldaten():
    return letzte_daten


def suchen(wort):
    """Städte und Firmen nach Namen, Städte und Nahes zuerst."""
    wort = wort.strip().casefold()
    if len(wort) < 2:
        return []
    d = spieldaten()
    x, z = d.get("x", 0), d.get("z", 0)
    staedte = {o["stadt"]: o["name"] for o in KARTE.orte if o["art"] == "city"}
    treffer = []
    for o in KARTE.orte:
        if o["art"] not in ("city", "company"):
            continue
        ort = staedte.get(o["stadt"], "") if o["art"] == "company" else ""
        if all(w in f'{o["name"]} {ort}'.casefold() for w in wort.split()):
            km = ((o["x"] - x) ** 2 + (o["z"] - z) ** 2) ** 0.5 * 19 / 1000
            treffer.append((o["art"] != "city", km, o["name"], ort, round(o["x"]), round(o["z"])))
    return [{"name": n, "ort": ort, "km": round(km), "x": x, "z": z}
            for _, km, n, ort, x, z in sorted(treffer)[:25]]


def halt_ort(halt):
    return haltorte.ort(halt, [o for o in KARTE.orte if o["art"] == "city"])


def route_berechnen(punkte, art="beste"):
    """punkte = eigene Wegpunkte "x,z;x,z". Am Ende folgt das Auftragsziel."""
    d = spieldaten()
    if not d["verbunden"]:
        return {"fehler": "Spiel nicht verbunden"}
    ziele = [tuple(float(w) for w in p.split(",")) for p in punkte.split(";") if p][:10]
    fahrt = d.get("bus")
    unbekannt = []                       # Haltestellen, deren Lage niemand kennt
    if fahrt:                            # alle noch offenen Haltestellen der Reihe nach
        if fahrt["naechste"] is not None:
            for halt in fahrt["haltestellen"][fahrt["naechste"]:]:
                ziel = halt_ort(halt)
                if not ziel:
                    unbekannt.append(halt["name"])
                elif ziel not in ziele[-1:]:
                    ziele.append(ziel)
    elif d["auftrag"]:                   # eigene Punkte liegen vor dem Auftragsziel
        ziel = KARTE.ziel_vom_auftrag(d["stadt_id"], d["firma"])
        ziele += [ziel] if ziel else []
    hinweis = "Lage unbekannt: " + ", ".join(unbekannt) if unbekannt else ""
    if not ziele:
        return {"fehler": hinweis or "Kein Ziel: Auftrag annehmen oder auf die Karte tippen"}
    ergebnis = KARTE.route(d["x"], d["z"], d["kurs"], ziele, art)
    if ergebnis:                        # Fährabschnitte, damit sie gestrichelt werden
        l = ergebnis["linie"]
        ergebnis["faehre"] = [i for i in range(0, len(l) - 3, 2)
                              if KARTE.faehrennetz.auf_faehre(*l[i:i + 4], 30)]
        if hinweis:
            ergebnis["hinweis"] = hinweis
    return ergebnis or {"fehler": "Keine Route gefunden"}


class Anfrage(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"   # Verbindung offen halten, spart Zeit

    def do_GET(self):
        teile = urlsplit(self.path)
        frage = {k: v[0] for k, v in parse_qs(teile.query).items()}
        try:
            if teile.path == "/data":
                global letzte_anfrage
                if self.client_address[0] != "127.0.0.1":
                    letzte_anfrage = time.time()
                self.json({**spieldaten(), "blitzer": blitzer.alle(), "buch": auftrag.stand()})
            elif teile.path == "/strassen":
                radius = min(float(frage["r"]), 300000)
                x, z = float(frage["x"]), float(frage["z"])
                halte = haltorte.umkreis(x, z, radius) if radius <= 45000 else []
                self.json({**KARTE.umgebung(x, z, radius), "bushalte": halte})
            elif teile.path == "/suche":
                self.json(suchen(frage.get("q", "")))
            elif teile.path == "/route":
                self.json(route_berechnen(frage.get("punkte", ""), frage.get("art", "beste")))
            elif teile.path == "/":
                seite = (MITGELIEFERT / "anzeige.html").read_bytes()
                self.senden(seite, "text/html; charset=utf-8")
            else:
                self.send_error(404)
        except (KeyError, ValueError):
            self.send_error(400)

    def json(self, daten):
        self.senden(json.dumps(daten).encode(), "application/json")

    def senden(self, inhalt, typ):
        self.send_response(200)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(inhalt)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(inhalt)

    def log_message(self, *args):
        pass                        # Fenster nicht mit Meldungen füllen


def eigene_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))   # sendet nichts, ermittelt nur die Adresse
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def starten():
    global KARTE, bereit
    if sys.platform != "win32" and not DEMO:
        sys.exit("Ohne Windows geht nur der Testmodus: python navi.py --demo")
    KARTE = Karte()
    auftrag.speichern_an = not DEMO
    threading.Thread(target=ueberwachen, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Anfrage)
    print("MeinTruckNavi läuft" + (" (TESTMODUS)" if DEMO else ""))
    print(f"\n  Am Handy im Browser öffnen:  http://{eigene_ip()}:{PORT}\n")
    print("Zum Beenden dieses Fenster schließen.")
    bereit = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def arbeit():
    """Im Fenster-Betrieb: erst Update prüfen, dann Navi starten."""
    if not DEMO and update.pruefen():
        return True
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
    except OSError:
        starten()
    else:
        raise RuntimeError("MeinTruckNavi läuft schon. Bitte das andere Fenster benutzen.")


if __name__ == "__main__":
    if ALS_EXE:
        import fenster
        fenster.zeigen(arbeit, f"http://{eigene_ip()}:{PORT}",
                       lambda: letzte_daten if bereit else None,
                       lambda: letzte_anfrage, version.NAME)
    else:                       # aus dem Quelltext: wie bisher im Textfenster
        starten()
