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
# Zuschlag, wenn es an einer Gabelung unnötig auf die Abfahrts- oder Parallelspur ginge
ABFAHREN = {"beste": 500, "schnell": 500, "kurz": 120}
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


LAENDERNAMEN = {"uk": "United Kingdom", "czech": "Czechia", "bosnia": "Bosnia and Herzegovina",
                "macedonia": "North Macedonia"}
SONDERORTE = ("dealer", "service", "recruitment_agency", "viewpoint", "landmark")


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
            self.orte.append({"art": o["ca"], "name": o["n"], "stadt": o.get("t", ""), "land": o.get("co", ""),
                              "x": x, "z": z})

        self.anzeige = Strassenkacheln(ORDNER / "roads.mp3")

        self.hintergrund = Hintergrundkacheln(ORDNER / "map-data-combined.mp3")

        # Autobahn- und Straßennummern, Mautstellen, Waagen, Grenzen, Brücken
        self.schilder = self.hintergrund.schilder()
        for o in self.orte:
            if o["art"] == "landmark" and "Bridge" in o["name"]:
                self.schilder.append(["bruecke", o["name"], round(o["x"]), round(o["z"])])

        self.echt = {}                    # Grenzlinie -> echte Grenze?
        self.grenznamen = self.grenzen_beschriften()
        self.strassenzuege = self.zuege_bauen()
        self.fern_fertig = {}

        # Fährverbindungen (jede Strecke nur einmal)
        paare = {}
        for e in range(len(self.u)):
            if self.faehre[e]:
                paare[min(self.u[e], self.v[e]), max(self.u[e], self.v[e])] = e
        self.faehren = [[round(w) for p in self.punkte(e) for w in p] for e in paare.values()]
        self.faehrennetz = Faehrennetz(self.faehren)
        self.haefen_bauen(paare.values())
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
    def land_bei(self, x, z):
        """Das Land an einer Stelle: das des nächstgelegenen bekannten Ortes."""
        if not hasattr(self, "laenderpunkte"):
            # Städte, Firmen, Tankstellen, Parkplätze ...: je dichter, desto sicherer das Land
            self.laenderpunkte = {}
            for o in self.orte:
                if o["land"]:
                    self.laenderpunkte.setdefault((int(o["x"] // 3000), int(o["z"] // 3000)), []).append(o)
        cx, cz = int(x // 3000), int(z // 3000)
        for weite in (1, 3, 9):
            nah = [o for dx in range(-weite, weite + 1) for dz in range(-weite, weite + 1)
                   for o in self.laenderpunkte.get((cx + dx, cz + dz), ())]
            if nah:
                o = min(nah, key=lambda o: (o["x"] - x) ** 2 + (o["z"] - z) ** 2)
                return LAENDERNAMEN.get(o["land"], o["land"].title())
        return ""

    def echte_grenze(self, l):
        """Die Kartendaten enthalten auch kleine Umrisse ohne Grenze (z. B. an Flüssen).
        Kurze Linien, auf deren beiden Seiten überall dasselbe Land liegt, sind keine."""
        if max(max(l[0::2]) - min(l[0::2]), max(l[1::2]) - min(l[1::2])) >= 5000:
            return True
        schluessel = (len(l), *l[:2], *l[-2:])
        if schluessel not in self.echt:
            self.echt[schluessel] = False
            for i in range(0, len(l) - 3, 2):
                ax, az, bx, bz = l[i:i + 4]
                lang = math.hypot(bx - ax, bz - az)
                if not lang:
                    continue
                x, z, nx, nz = (ax + bx) / 2, (az + bz) / 2, -(bz - az) / lang, (bx - ax) / lang
                if self.land_bei(x + nx * 700, z + nz * 700) != self.land_bei(x - nx * 700, z - nz * 700):
                    self.echt[schluessel] = True
                    break
        return self.echt[schluessel]

    def grenzen_beschriften(self):
        """Stellen entlang der Grenzen mit den Ländern beider Seiten: [x, z, nx, nz, a, b].
        Das Land einer Seite ist das des nächstgelegenen bekannten Ortes."""
        land = self.land_bei
        stellen, raster = [], {}
        for l in self.hintergrund.alle_grenzen():
            weg = 1200.0
            for i in range(0, len(l) - 3, 2):
                ax, az, bx, bz = l[i:i + 4]
                lang = math.hypot(bx - ax, bz - az)
                weg += lang
                if weg < 2500 or not lang:
                    continue
                x, z, nx, nz = (ax + bx) / 2, (az + bz) / 2, -(bz - az) / lang, (bx - ax) / lang
                a, b = land(x + nx * 700, z + nz * 700), land(x - nx * 700, z - nz * 700)
                if a == b or not a or not b:
                    continue
                cx, cz = int(x // 2000), int(z // 2000)
                paar = {a, b}
                if any({s[4], s[5]} == paar and math.hypot(s[0] - x, s[1] - z) < 2000
                       for dx in (-1, 0, 1) for dz in (-1, 0, 1) for s in raster.get((cx + dx, cz + dz), ())):
                    continue
                stelle = [round(x), round(z), round(nx, 3), round(nz, 3), a, b]
                raster.setdefault((cx, cz), []).append(stelle)
                stellen.append(stelle)
                weg = 0.0
        return stellen

    def haefen_bauen(self, kanten):
        """Symbole für Fähren und Eurotunnel. Die Linien werden bis zum Symbol verlängert;
        was zu einem Verladebahnhof führt, ist ein Bahntunnel."""
        self.haefen = [[o["art"], o["name"], round(o["x"]), round(o["z"])] for o in self.orte
                       if o["art"] in ("ferry", "train")]
        nachbarn, gruppe = {}, {}

        def wurzel(k):
            while gruppe.setdefault(k, k) != k:
                gruppe[k] = k = gruppe[gruppe[k]]
            return k

        for e in kanten:
            u, v = self.u[e], self.v[e]
            nachbarn.setdefault(u, set()).add(v)
            nachbarn.setdefault(v, set()).add(u)
            gruppe[wurzel(u)] = wurzel(v)
        enden, bahn = {}, set()             # lose Enden nahe einem Symbol
        for k, n in nachbarn.items():
            if len(n) != 1 or not self.haefen:
                continue
            x, z = self.knoten[k]
            art, _, hx, hz = min(self.haefen, key=lambda h: math.hypot(h[2] - x, h[3] - z))
            if math.hypot(hx - x, hz - z) < 600:
                enden[k] = [round(x), round(z), hx, hz]
                if art == "train":
                    bahn.add(wurzel(k))
        self.tunnel, faehren = [], []
        for e, linie in zip(kanten, self.faehren):
            (self.tunnel if wurzel(self.u[e]) in bahn else faehren).append(linie)
        for k, linie in enden.items():
            (self.tunnel if wurzel(k) in bahn else faehren).append(linie)
        self.faehren = faehren

    def zuege_bauen(self):
        """Fügt die Straßenstücke zu durchgehenden Linien zusammen (ohne Fähren).
        Für die weit herausgezoomte Karte: so entstehen beim Vereinfachen keine Lücken."""
        kanten, nachbarn = {}, {}
        for e in range(len(self.u)):
            u, v = self.u[e], self.v[e]
            paar = (min(u, v), max(u, v))
            if self.faehre[e] or paar in kanten or u == v:
                continue
            kanten[paar] = e
            nachbarn.setdefault(u, []).append(v)
            nachbarn.setdefault(v, []).append(u)
        benutzt, zuege = set(), []
        anfaenge = sorted(nachbarn, key=lambda k: len(nachbarn[k]) == 2)   # Kreuzungen und Enden zuerst
        for start in anfaenge:
            for naechster in nachbarn[start]:
                a, b, linie = start, naechster, []
                while (min(a, b), max(a, b)) not in benutzt:
                    benutzt.add((min(a, b), max(a, b)))
                    e = kanten[min(a, b), max(a, b)]
                    stueck = self.punkte(e)
                    if self.u[e] != a:
                        stueck.reverse()
                    linie += [round(w) for p in stueck for w in p]
                    if len(nachbarn[b]) != 2:
                        break
                    a, b = b, nachbarn[b][0] if nachbarn[b][0] != a else nachbarn[b][1]
                if linie:
                    xs, zs = linie[0::2], linie[1::2]
                    stichstrasse = len(nachbarn[start]) == 1 or len(nachbarn[b]) == 1
                    zuege.append((min(xs), min(zs), max(xs), max(zs), stichstrasse, linie))
        return zuege

    def strassen_fern(self, x, z, radius):
        fein = int(radius / 700)
        if fein not in self.fern_fertig:
            # kurze Stichstraßen sieht man von so weit nicht, alles andere bleibt verbunden
            self.fern_fertig[fein] = [(*zug[:4], vereinfachen(zug[5], fein)) for zug in self.strassenzuege
                                      if not (zug[4] and max(zug[2] - zug[0], zug[3] - zug[1]) < fein * 4)]
        return [l for x0, z0, x1, z1, l in self.fern_fertig[fein]
                if x1 > x - radius and x0 < x + radius and z1 > z - radius and z0 < z + radius]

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
        if radius <= 45000:               # Händler, Werkstätten usw. sieht man schon weiter weg
            orte += [[o["art"], o["name"], round(o["x"]), round(o["z"])] for o in self.orte
                     if o["art"] in SONDERORTE
                     and abs(o["x"] - x) < radius and abs(o["z"] - z) < radius]
        schilder = [s for s in self.schilder
                    if abs(s[2] - x) < radius and abs(s[3] - z) < radius] if radius <= 45000 else []
        staedte = [[o["name"], round(o["x"]), round(o["z"])] for o in self.orte
                   if o["art"] == "city" and abs(o["x"] - x) < radius and abs(o["z"] - z) < radius]
        strassen = self.anzeige.umgebung(x, z, radius) if nah else self.strassen_fern(x, z, radius)
        grenznamen = [s for s in self.grenznamen
                      if abs(s[0] - x) < radius and abs(s[1] - z) < radius] if radius <= 120000 else []
        hintergrund = self.hintergrund.umgebung(x, z, radius)
        hintergrund["grenzen"] = [l for l in hintergrund["grenzen"] if self.echte_grenze(l)]
        ergebnis = {"strassen": strassen, "staedte": staedte, "grenznamen": grenznamen,
                    "hoefe": hoefe, "orte": orte, "faehren": self.faehren, "schilder": schilder,
                    "haefen": self.haefen, "tunnel": self.tunnel, **hintergrund}
        if not nah:                      # weit weg: weniger Punkte, läuft flüssiger
            fein = radius / 1200
            for art in ("land", "grenzen"):
                ergebnis[art] = [vereinfachen(l, fein) for l in ergebnis[art]]
        return ergebnis

    def ziel_vom_auftrag(self, stadt_id, firma):
        """Sucht die Zielfirma, sonst die Stadtmitte."""
        for art in ("company", "city"):
            for o in self.orte:
                if o["art"] == art and o["stadt"] == stadt_id and (art == "city" or o["name"] == firma):
                    return o["x"], o["z"]
        return None

    # ---------- Routensuche ----------
    def start_kanten(self, x, z, kurs, weit=False):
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
                treffer.append((beste[0], e, beste[1]))
        if not treffer:
            return []
        # Nachbarfahrbahnen zählen nicht, sonst springt die Route am Start zur Seite
        naechste = min(treffer)[0]
        return [(d * 20, e, p) for d, e, p in sorted(treffer) if weit or d <= naechste + 5][:4]

    def ziel_knoten(self, x, z):
        cx, cz = zelle(x, z)
        nah = []
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for nr in self.knoten_raster.get((cx + dx, cz + dz), ()):
                    nah.append((math.hypot(self.knoten[nr][0] - x, self.knoten[nr][1] - z), nr))
        nah.sort()
        return {nr: d * 5 for d, nr in nah[:30] if d < nah[0][0] + 250}

    def winkel(self, e, f):
        """Wie stark man beim Wechsel von Stück e auf Stück f lenken muss."""
        w = abs(self.hin[e] - self.hout[f]) % (2 * math.pi)
        return min(w, 2 * math.pi - w)

    def verlaesst_geradeaus(self, e, f):
        """True, wenn f abfährt oder die Spur wechselt, obwohl eine gleich gute Straße geradeaus führt."""
        if self.manoever[f] not in (5, 6, 7):
            return False
        grad = self.winkel(e, f)
        return any(g != f and self.v[g] != self.u[e] and not self.faehre[g]
                   and self.rang[g] >= self.rang[f] and self.winkel(e, g) + 0.01 < grad
                   for g in self.aus.get(self.v[e], ()))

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
                if self.verlaesst_geradeaus(e, f):
                    neu += ABFAHREN.get(art, ABFAHREN["beste"])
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
        hinweise, kreisel, auf_see = [], False, []
        for nummer, (zx, zz) in enumerate(ziele):
            weg = self.suche(starts, zx, zz, art)
            if weg is None and nummer == 0:  # Sackgasse unter dem LKW: auch Nachbarstraßen zulassen
                starts = self.start_kanten(x, z, kurs, weit=True) or starts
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
                if self.faehre[e]:                  # Fährabschnitte werden gestrichelt
                    auf_see.extend(2 * j for j in range(max(0, len(linie) - 1), len(linie) + len(pkt) - 1))
                linie.extend(pkt)
            ende = weg[-1]
            starts = [(0, f, self.ab[f]) for f in self.aus.get(self.v[ende], ())
                      if self.v[f] != self.u[ende]] or [(0, f, self.ab[f]) for f in self.aus.get(self.v[ende], ())]
        for (ax, az), (bx, bz) in zip(linie, linie[1:]):
            meter += math.hypot(bx - ax, bz - az)
        return {"linie": [round(w) for p in linie for w in p], "km": meter * 19 / 1000,
                "hinweise": hinweise, "faehre": auf_see}      # [Stelle in der Linie, Art, Kreisel-Ausfahrt]
