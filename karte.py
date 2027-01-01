"""Karte und Routenberechnung.

Die Kartendaten (Straßennetz und Orte) stammen aus dem Projekt TruckNav-Maps
von Rares Muntean und werden beim ersten Start einmalig heruntergeladen.
Aufbau der Daten und Regeln für die Routensuche nach TruckNav-Sim (GPL-3.0).
"""
from pfade import DATEN
import hashlib
import heapq
import json
import math
import re
import shutil
import subprocess
import urllib.request
import zipfile
from array import array
from pathlib import Path

from faehren import Faehrennetz
from kacheln import Hintergrundkacheln, Strassenkacheln

ORDNER = DATEN / "kartendaten"
LISTE = "https://raw.githubusercontent.com/Rares-Muntean/TruckNav-Maps/main/maps-manifest.json"
KARTE = "ets2"                     # Grundkarte mit den offiziellen Karten-DLCs
DATEIEN = ["roadnetwork/graph.bin", "roadnetwork/geometry.bin", "map-data/search.json",
           "map-data/yards.geojson",
           "map-data/tiles/roads.mp3",   # .mp3 heißen sie nur, es sind Kartenkacheln
           "map-data/tiles/map-data-combined.mp3"]
R = 300000.0                       # Umrechnung Kartendaten <-> Spielkoordinaten
ZELLE = 2000                       # Rastergröße für die schnelle Umkreissuche

# Routenarten: Aufschlag auf die Länge je Straßenrang (0 = Landstraße ... 3 = Autobahn).
# "kurz" zählt nur die Meter, "schnell" meidet alles außer der Autobahn deutlich.
ARTEN = {"beste": (1.35, 1.2, 1.2, 1.0), "schnell": (1.9, 1.4, 1.4, 1.0), "kurz": (1.0, 1.0, 1.0, 1.0)}


def pruefsumme(datei):
    summe = hashlib.sha256()
    with open(datei, "rb") as f:
        for stueck in iter(lambda: f.read(1 << 20), b""):
            summe.update(stueck)
    return summe.hexdigest()


def lade_datei(url, ziel, groesse):
    """Lädt mit Python. Klappt das nicht, übernimmt curl, das Windows mitbringt."""
    try:
        with urllib.request.urlopen(url, timeout=60) as a, open(ziel, "wb") as f:
            geladen = 0
            for stueck in iter(lambda: a.read(1 << 20), b""):
                f.write(stueck)
                geladen += len(stueck)
                print(f"\r  {geladen // 1_000_000} von {groesse // 1_000_000} MB", end="")
        print()
        return
    except OSError as fehler:
        print(f"Python-Download nicht möglich ({fehler}).")
    curl = shutil.which("curl")
    if curl:
        print("Versuche es mit dem Windows-Downloader ...")
        if subprocess.run([curl, "--location", "--fail", "--output", str(ziel), url],
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0:
            return
    raise SystemExit(
        "\nDownload fehlgeschlagen. Bitte selbst herunterladen:\n"
        f"  1) Im Browser öffnen: {url}\n"
        f"  2) Die Datei als karte.zip in diesen Ordner legen: {ziel.parent}\n"
        "  3) Das Programm erneut starten.")


def herunterladen():
    if all((ORDNER / Path(d).name).exists() for d in DATEIEN):
        return
    ORDNER.mkdir(exist_ok=True)
    print("Erster Start: Kartendaten werden heruntergeladen ...")
    liste = ORDNER / "liste.json"
    lade_datei(LISTE, liste, 0)
    info = json.loads(liste.read_text(encoding="utf-8-sig"))["maps"][KARTE]
    url = next(u for u in info["urls"] if u.startswith("https://github.com/"))
    paket = ORDNER / "karte.zip"
    # Eine schon vorhandene, vollständige karte.zip (z. B. selbst geladen) wird benutzt
    if not (paket.exists() and pruefsumme(paket) == info["zipSha256"]):
        lade_datei(url, paket, info["size"])
        if pruefsumme(paket) != info["zipSha256"]:
            paket.unlink()
            raise SystemExit("Download beschädigt. Bitte noch einmal starten.")
    with zipfile.ZipFile(paket) as z:
        for name in DATEIEN:
            with z.open(name) as q, open(ORDNER / Path(name).name, "wb") as ziel:
                shutil.copyfileobj(q, ziel)
    paket.unlink()


def zelle(x, z):
    return int(x // ZELLE), int(z // ZELLE)


def vereinfachen(linie, abstand):
    """Lässt Punkte weg, die weit herausgezoomt ohnehin aufeinanderliegen würden."""
    aus = linie[:2]
    for i in range(2, len(linie) - 2, 2):
        if abs(linie[i] - aus[-2]) + abs(linie[i + 1] - aus[-1]) >= abstand:
            aus += linie[i:i + 2]
    return aus + linie[-2:]


class Karte:
    def __init__(self):
        herunterladen()
        print("Karte wird geladen (dauert einen Moment) ...")
        g = array("f", (ORDNER / "graph.bin").read_bytes())
        geo = array("f", (ORDNER / "geometry.bin").read_bytes())
        neu = g[0] == -2
        start, schritt = (4, int(g[2])) if neu else (0, 12)

        # Punkte in Spielkoordinaten umrechnen: x = Ost, z = Süd
        k = math.pi / 180 * R
        self.x = array("f", (lng * k for lng in geo[0::2]))
        self.z = array("f", (-math.log(math.tan(math.pi / 4 + lat * math.pi / 360)) * R
                             for lat in geo[1::2]))

        # Straßenstücke ("Kanten") von Knoten u nach Knoten v
        self.u, self.v, self.ab, self.n = array("i"), array("i"), array("i"), array("i")
        self.gewicht, self.hin, self.hout = array("f"), array("f"), array("f")
        self.faehre, self.manoever, self.rang = array("b"), array("b"), array("b")
        self.ausfahrt = array("b")
        self.aus = {}              # Knoten -> abgehende Kanten
        self.knoten = {}           # Knoten -> (x, z)
        for i in range(start, len(g) - schritt + 1, schritt):
            e = len(self.u)
            u, v = int(g[i]), int(g[i + 1])
            ab, n = int(g[i + 8]) // 2, int(g[i + 9])
            self.u.append(u)
            self.v.append(v)
            self.ab.append(ab)
            self.n.append(n)
            self.gewicht.append(g[i + 2])
            self.hin.append(g[i + 3])
            self.hout.append(g[i + 4])
            self.faehre.append(g[i + 5] == 1)
            self.manoever.append(int(g[i + 10]))
            self.ausfahrt.append(int(g[i + 11]))
            self.rang.append(int(g[i + 12]) if neu else 0)
            self.aus.setdefault(u, []).append(e)
            self.knoten[u] = (self.x[ab], self.z[ab])
            self.knoten[v] = (self.x[ab + n - 1], self.z[ab + n - 1])

        self.kanten_raster = {}
        for e in range(len(self.u)):
            if self.faehre[e]:
                continue
            a, b = self.ab[e], self.ab[e] + self.n[e]
            for c in {zelle(self.x[p], self.z[p]) for p in range(a, b)}:
                self.kanten_raster.setdefault(c, []).append(e)
        self.knoten_raster = {}
        for nr, (x, z) in self.knoten.items():
            self.knoten_raster.setdefault(zelle(x, z), []).append(nr)

        self.orte = []
        for o in json.loads((ORDNER / "search.json").read_text(encoding="utf-8")):
            x, z = o["x"] * k, -math.log(math.tan(math.pi / 4 + o["y"] * math.pi / 360)) * R
            self.orte.append({"art": o["ca"], "name": o["n"], "stadt": o.get("t", ""), "x": x, "z": z})

        self.anzeige = Strassenkacheln(ORDNER / "roads.mp3")

        self.hintergrund = Hintergrundkacheln(ORDNER / "map-data-combined.mp3")

        # Autobahn- und Straßennummern, Mautstellen, Waagen, Grenzen, Brücken
        self.schilder = self.hintergrund.schilder()
        for o in self.orte:
            if o["art"] == "landmark" and "Bridge" in o["name"]:
                self.schilder.append(["bruecke", o["name"], round(o["x"]), round(o["z"])])

        # Fährverbindungen (jede Strecke nur einmal)
        paare = {}
        for e in range(len(self.u)):
            if self.faehre[e]:
                paare[min(self.u[e], self.v[e]), max(self.u[e], self.v[e])] = e
        self.faehren = [[round(w) for p in self.punkte(e) for w in p] for e in paare.values()]
        self.faehrennetz = Faehrennetz(self.faehren)
        self.anzeige.faehren = self.faehrennetz

        # Firmengelände (Umrisse)
        self.hoefe = {}
        daten = json.loads((ORDNER / "yards.geojson").read_text(encoding="utf-8"))
        for f in daten["features"]:
            g = f["geometry"]
            flaechen = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
            if g["type"] not in ("Polygon", "MultiPolygon"):
                continue
            for flaeche in flaechen:
                ring = []
                for lng, lat in (p[:2] for p in flaeche[0]):
                    ring.append(round(lng * k))
                    ring.append(round(-math.log(math.tan(math.pi / 4 + lat * math.pi / 360)) * R))
                self.hoefe.setdefault(zelle(ring[0], ring[1]), []).append(ring)

    # ---------- Anzeige ----------
    def punkte(self, e):
        return [(self.x[p], self.z[p]) for p in range(self.ab[e], self.ab[e] + self.n[e])]

    def umgebung(self, x, z, radius):
        """Alles, was rund um eine Position gezeichnet wird. Weit weg: weniger Details."""
        nah = radius <= 14000
        hoefe, orte = [], []
        if nah:
            x0, z0 = zelle(x - radius, z - radius)
            x1, z1 = zelle(x + radius, z + radius)
            hoefe = [ring for cx in range(x0, x1 + 1) for cz in range(z0, z1 + 1)
                     for ring in self.hoefe.get((cx, cz), ())]
            orte = [[o["art"], o["name"], round(o["x"]), round(o["z"])] for o in self.orte
                    if o["art"] in ("company", "gas", "parking")
                    and abs(o["x"] - x) < radius and abs(o["z"] - z) < radius]
        schilder = [s for s in self.schilder
                    if abs(s[2] - x) < radius and abs(s[3] - z) < radius] if radius <= 45000 else []
        staedte = [[o["name"], round(o["x"]), round(o["z"])] for o in self.orte
                   if o["art"] == "city" and abs(o["x"] - x) < radius and abs(o["z"] - z) < radius]
        ergebnis = {"strassen": self.anzeige.umgebung(x, z, radius), "staedte": staedte,
                    "hoefe": hoefe, "orte": orte, "faehren": self.faehren, "schilder": schilder,
                    **self.hintergrund.umgebung(x, z, radius)}
        if not nah:                      # weit weg: weniger Punkte, läuft flüssiger
            fein = radius / 1200
            for art in ("strassen", "land", "grenzen"):
                ergebnis[art] = [vereinfachen(l, fein) for l in ergebnis[art]
                                 if art != "strassen" or len(l) > 4
                                 or abs(l[0] - l[-2]) + abs(l[1] - l[-1]) >= fein]
        return ergebnis

    def ziel_vom_auftrag(self, stadt_id, firma):
        """Sucht die Zielfirma, sonst die Stadtmitte."""
        for art in ("company", "city"):
            for o in self.orte:
                if o["art"] == art and o["stadt"] == stadt_id and (art == "city" or o["name"] == firma):
                    return o["x"], o["z"]
        return None

    # ---------- Routensuche ----------
    def start_kanten(self, x, z, kurs):
        """Straßen in der Nähe, die in Fahrtrichtung verlaufen: (Kosten, Kante, Punktnummer)."""
        vx, vz = -math.sin(kurs * 2 * math.pi), -math.cos(kurs * 2 * math.pi)
        cx, cz = zelle(x, z)
        kanten = set()
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                kanten.update(self.kanten_raster.get((cx + dx, cz + dz), ()))
        treffer = []
        for e in kanten:
            beste = None
            for p in range(self.ab[e], self.ab[e] + self.n[e] - 1):
                ax, az = self.x[p], self.z[p]
                bx, bz = self.x[p + 1] - ax, self.z[p + 1] - az
                laenge = math.hypot(bx, bz)
                if laenge == 0:
                    continue
                t = max(0, min(1, ((x - ax) * bx + (z - az) * bz) / laenge ** 2))
                d = math.hypot(x - ax - t * bx, z - az - t * bz)
                if d < 300 and (bx * vx + bz * vz) / laenge > 0.3 and (beste is None or d < beste[0]):
                    beste = (d, p + 1)
            if beste:
                treffer.append((beste[0] * 10, e, beste[1]))
        return sorted(treffer)[:4]

    def ziel_knoten(self, x, z):
        cx, cz = zelle(x, z)
        nah = []
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for nr in self.knoten_raster.get((cx + dx, cz + dz), ()):
                    nah.append((math.hypot(self.knoten[nr][0] - x, self.knoten[nr][1] - z), nr))
        nah.sort()
        return {nr: d * 5 for d, nr in nah[:30] if d < nah[0][0] + 250}

    def suche(self, starts, zx, zz, art="beste"):
        """A*-Suche über Straßenstücke. Liefert die Liste der Kanten oder None."""
        aufschlag = ARTEN.get(art, ARTEN["beste"])

        def preis(e):
            laenge = max(1.0, self.gewicht[e])
            return laenge if self.faehre[e] else laenge * aufschlag[min(self.rang[e], 3)]

        enden = self.ziel_knoten(zx, zz)
        if not enden or not starts:
            return None

        def rest(e):
            kx, kz = self.knoten[self.v[e]]
            return math.hypot(kx - zx, kz - zz)

        kosten, vorher, offen, fertig = {}, {}, [], set()
        for c, e, _ in starts:
            kosten[e] = c + preis(e)
            vorher[e] = None
            heapq.heappush(offen, (kosten[e] + rest(e), e))
        beste, beste_kosten = None, float("inf")
        while offen:
            schaetzung, e = heapq.heappop(offen)
            if schaetzung >= beste_kosten:
                break
            if e in fertig:
                continue
            fertig.add(e)
            knoten = self.v[e]
            if knoten in enden and kosten[e] + enden[knoten] < beste_kosten:
                beste, beste_kosten = e, kosten[e] + enden[knoten]
            for f in self.aus.get(knoten, ()):
                if f in fertig or self.v[f] == self.u[e]:
                    continue
                if not (self.faehre[e] or self.faehre[f] or self.manoever[f] == 3):
                    winkel = abs(self.hin[e] - self.hout[f]) % (2 * math.pi)
                    if min(winkel, 2 * math.pi - winkel) > 2.35:
                        continue          # Wenden auf der Stelle geht mit dem LKW nicht
                neu = kosten[e] + preis(f)
                if neu < kosten.get(f, float("inf")):
                    kosten[f] = neu
                    vorher[f] = e
                    heapq.heappush(offen, (neu + rest(f), f))
        if beste is None:
            return None
        weg = []
        while beste is not None:
            weg.append(beste)
            beste = vorher[beste]
        return weg[::-1]

    def route(self, x, z, kurs, ziele, art="beste"):
        """Route vom Truck über alle Ziele [(x, z), ...] in der angegebenen Reihenfolge."""
        starts = self.start_kanten(x, z, kurs)
        if not starts:                    # z. B. auf einem Firmenhof
            for nr in self.ziel_knoten(x, z):
                for e in self.aus.get(nr, ()):
                    starts.append((0, e, self.ab[e]))
        linie, meter = [], 0.0
        hinweise, kreisel = [], False
        for nummer, (zx, zz) in enumerate(ziele):
            weg = self.suche(starts, zx, zz, art)
            if weg is None:
                return None
            for i, e in enumerate(weg):
                pkt = self.punkte(e)
                if nummer == 0 and i == 0:          # nur ab der Truck-Position
                    pkt = pkt[next(p for c, k, p in starts if k == e) - self.ab[e]:]
                    pkt.insert(0, (x, z))
                zug = self.manoever[e]
                if zug in (1, 2, 3, 5, 6, 7) and not (zug == 3 and kreisel) and (i or nummer):
                    hinweise.append([2 * len(linie), zug, self.ausfahrt[e] if zug == 3 else 0])
                kreisel = zug == 3
                linie.extend(pkt)
            ende = weg[-1]
            starts = [(0, f, self.ab[f]) for f in self.aus.get(self.v[ende], ())
                      if self.v[f] != self.u[ende]] or [(0, f, self.ab[f]) for f in self.aus.get(self.v[ende], ())]
        for (ax, az), (bx, bz) in zip(linie, linie[1:]):
            meter += math.hypot(bx - ax, bz - az)
        return {"linie": [round(w) for p in linie for w in p], "km": meter * 19 / 1000,
                "hinweise": hinweise}      # [Stelle in der Linie, Art, Kreisel-Ausfahrt]
