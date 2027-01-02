"""Liest Straßen und Hintergrund aus PMTiles-Dateien (Kartenkacheln)."""
import gzip
import math
import struct
import threading

WELT = math.pi * 300000.0          # halbe Kartenbreite in Spielmetern


def zahl(daten, pos):
    """Liest eine Zahl variabler Länge ("Varint"). Liefert (Wert, neue Position)."""
    wert = schiebe = 0
    while True:
        b = daten[pos]
        pos += 1
        wert |= (b & 0x7F) << schiebe
        if b < 0x80:
            return wert, pos
        schiebe += 7


def felder(daten):
    """Zerlegt eine Protobuf-Nachricht in (Feldnummer, Inhalt)."""
    pos = 0
    while pos < len(daten):
        kopf, pos = zahl(daten, pos)
        art = kopf & 7
        if art == 0:
            wert, pos = zahl(daten, pos)
        elif art == 2:
            laenge, pos = zahl(daten, pos)
            wert, pos = daten[pos:pos + laenge], pos + laenge
        else:
            laenge = 8 if art == 1 else 4
            wert, pos = daten[pos:pos + laenge], pos + laenge
        yield kopf >> 3, wert


def kachel_nummer(z, x, y):
    """Position der Kachel in der Datei (Hilbert-Kurve, wie im PMTiles-Format)."""
    nummer = sum(4 ** i for i in range(z))
    s = 1 << (z - 1) if z else 0
    while s:
        rx = 1 if x & s else 0
        ry = 1 if y & s else 0
        nummer += s * s * ((3 * rx) ^ ry)
        if not ry:
            if rx:
                x, y = s - 1 - x, s - 1 - y
            x, y = y, x
        s >>= 1
    return nummer


class Kacheldatei:
    def __init__(self, datei):
        self.daten = datei.read_bytes()
        kopf = struct.unpack_from("<8Q", self.daten, 8)
        self.wurzel, self.wurzel_len = kopf[0], kopf[1]
        self.blaetter, self.kacheln = kopf[4], kopf[6]
        self.verzeichnis = {}
        self.fertig = {}           # schon gelesene Kacheln
        self.sperre = threading.Lock()
        self._lesen(self.wurzel, self.wurzel_len)

    def _lesen(self, ab, laenge):
        d = gzip.decompress(self.daten[ab:ab + laenge])
        anzahl, pos = zahl(d, 0)
        spalten = []
        for _ in range(4):         # Nummern, Wiederholungen, Längen, Positionen
            spalte = []
            for _ in range(anzahl):
                wert, pos = zahl(d, pos)
                spalte.append(wert)
            spalten.append(spalte)
        nummer = ende = 0
        for delta, lauf, lang, versatz in zip(*spalten):
            nummer += delta
            start = versatz - 1 if versatz else ende
            ende = start + lang
            if lauf == 0:          # Verweis auf ein Unterverzeichnis
                self._lesen(self.blaetter + start, lang)
            else:
                for i in range(lauf):
                    self.verzeichnis[nummer + i] = (self.kacheln + start, lang)

    def rohdaten(self, z, x, y):
        eintrag = self.verzeichnis.get(kachel_nummer(z, x, y))
        if not eintrag:
            return b""
        d = self.daten[eintrag[0]:eintrag[0] + eintrag[1]]
        return gzip.decompress(d) if d[:2] == b"\x1f\x8b" else d

    def kachel(self, z, x, y):
        """Inhalt einer Kachel in Spielkoordinaten (mit Zwischenspeicher)."""
        schluessel = (z, x, y)
        with self.sperre:
            if schluessel in self.fertig:
                return self.fertig[schluessel]
        inhalt = self.auswerten(z, x, y, self.rohdaten(z, x, y))
        with self.sperre:
            if len(self.fertig) > 3000:
                self.fertig.clear()
            self.fertig[schluessel] = inhalt
        return inhalt

    def bereich(self, stufe, x, z, radius):
        """Alle Kacheln einer Zoomstufe rund um eine Position."""
        n = 1 << stufe

        def nummer(wert):
            return max(0, min(n - 1, int((wert + WELT) / (2 * WELT) * n)))

        for kx in range(nummer(x - radius), nummer(x + radius) + 1):
            for ky in range(nummer(z - radius), nummer(z + radius) + 1):
                yield self.kachel(stufe, kx, ky)


def ebenen(d, nur=None):
    """Liefert je Ebene: Name, Kachelgröße und ihre Objekte mit Eigenschaften."""
    for nr, ebene in felder(d):
        if nr != 3:
            continue
        teile = list(felder(ebene))
        name = next(w for n, w in teile if n == 1).decode()
        if nur and name != nur:
            continue
        groesse = next((w for n, w in teile if n == 5), 4096)
        schluessel = [w.decode() for n, w in teile if n == 3]
        werte = [next(felder(w))[1] for n, w in teile if n == 4]
        objekte = []
        for n, merkmal in teile:
            if n != 2:
                continue
            f = dict(felder(merkmal))
            tags, pos, roh = [], 0, f.get(2, b"")
            while pos < len(roh):
                wert, pos = zahl(roh, pos)
                tags.append(wert)
            eig = {schluessel[tags[i]]: werte[tags[i + 1]] for i in range(0, len(tags), 2)}
            objekte.append((eig, f.get(4, b"")))
        yield name, groesse, objekte


def teilstuecke(g):
    """Entschlüsselt eine Geometrie in Listen von Punkten (Kachelkoordinaten)."""
    pos = px = py = 0
    teile = []
    while pos < len(g):
        befehl, pos = zahl(g, pos)
        art, anzahl = befehl & 7, befehl >> 3
        if art == 7:               # Fläche schließen
            teile[-1].append(teile[-1][0])
            continue
        for _ in range(anzahl):
            dx, pos = zahl(g, pos)
            dy, pos = zahl(g, pos)
            px += (dx >> 1) ^ -(dx & 1)
            py += (dy >> 1) ^ -(dy & 1)
            if art == 1:           # neuer Teil beginnt
                teile.append([])
            teile[-1].append((px, py))
    return teile


def umrechner(z, kx, ky, groesse):
    faktor = 2 * WELT / (1 << z)

    def um(punkte):
        aus = []
        for px, py in punkte:
            aus.append(round((kx + px / groesse) * faktor - WELT))
            aus.append(round((ky + py / groesse) * faktor - WELT))
        return aus

    return um


def mittellinien(linien, grenze=300):
    """Die Grenzen liegen als schmales Band vor (zwei Ränder). Daraus wird eine Linie:
    jeder Punkt rückt in die Mitte zwischen sich und dem gegenläufigen Rand."""
    fein = []
    for l in linien:
        punkte = [(l[0], l[1])]
        for i in range(2, len(l) - 1, 2):
            ax, az = punkte[-1]
            n = int(math.hypot(l[i] - ax, l[i + 1] - az) // 200) + 1
            punkte += [(ax + (l[i] - ax) * s / n, az + (l[i + 1] - az) * s / n) for s in range(1, n + 1)]
        fein.append(punkte)
    raster = {}
    for punkte in fein:
        for (ax, az), (bx, bz) in zip(punkte, punkte[1:]):
            c = (int((ax + bx) / 2 // 1000), int((az + bz) / 2 // 1000))
            raster.setdefault(c, []).append((ax, az, bx - ax, bz - az))
    ergebnis = []
    for punkte in fein:
        neu = []
        for i, (x, z) in enumerate(punkte):
            vx, vz = punkte[min(i + 1, len(punkte) - 1)]
            ux, uz = punkte[max(i - 1, 0)]
            rx, rz = vx - ux, vz - uz
            beste = None
            for cx in (-1, 0, 1):
                for cz in (-1, 0, 1):
                    for ax, az, dx, dz in raster.get((int(x // 1000) + cx, int(z // 1000) + cz), ()):
                        lang = math.hypot(dx, dz) * math.hypot(rx, rz)
                        if not lang or (dx * rx + dz * rz) / lang > -0.7:
                            continue
                        t = max(0, min(1, ((x - ax) * dx + (z - az) * dz) / (dx * dx + dz * dz)))
                        qx, qz = ax + t * dx, az + t * dz
                        d = math.hypot(x - qx, z - qz)
                        if d < grenze and (beste is None or d < beste[0]):
                            beste = (d, qx, qz)
            if beste:
                x, z = (x + beste[1]) / 2, (z + beste[2]) / 2
            neu += [round(x), round(z)]
        ergebnis.append(neu)
    return ergebnis


class Strassenkacheln(Kacheldatei):
    faehren = None          # Faehrennetz: diese Stücke werden weggelassen

    def auswerten(self, z, x, y, d):
        linien = []
        for _, groesse, objekte in ebenen(d):
            um = umrechner(z, x, y, groesse)
            for _, g in objekte:
                linien.extend(um(t) for t in teilstuecke(g) if len(t) > 1)
        if self.faehren:
            abstand = {11: 30, 9: 60, 7: 150}.get(z, 300)     # weit weg ist die Karte gröber
            linien = [teil for l in linien for teil in self.faehren.ohne_faehren(l, abstand)]
        return linien

    def umgebung(self, x, z, radius):
        stufe = 11 if radius <= 5000 else 9 if radius <= 14000 else 7 if radius <= 45000 else 5
        return [l for kachel in self.bereich(stufe, x, z, radius) for l in kachel]


class Hintergrundkacheln(Kacheldatei):
    """Land, Ländergrenzen und Ländernamen."""

    def auswerten(self, z, x, y, d):
        bild = {"land": [], "grenzen": [], "laender": [], "flaechen": [], "gebaeude": []}
        for name, groesse, objekte in ebenen(d):
            um = umrechner(z, x, y, groesse)

            def am_rand(a, b):     # Schnittkante der Kachel, keine echte Grenze
                return any((a[i] <= 0 and b[i] <= 0) or (a[i] >= groesse and b[i] >= groesse)
                           for i in (0, 1))

            for eig, g in objekte:
                if name in ("prefabs", "mapAreas", "footprints"):    # Rastplätze, Höfe, Gebäude
                    if z >= 9:
                        bild["gebaeude" if name == "footprints" else "flaechen"].extend(
                            um(t) for t in teilstuecke(g) if len(t) > 2)
                elif name == "water":          # enthält trotz des Namens die Landflächen
                    bild["land"].extend(um(t) for t in teilstuecke(g))
                elif name == "countries":
                    for ring in teilstuecke(g):
                        linie = [ring[0]]
                        for a, b in zip(ring, ring[1:]):
                            if am_rand(a, b):
                                if len(linie) > 1:
                                    bild["grenzen"].append(um(linie))
                                linie = [b]
                            else:
                                linie.append(b)
                        if len(linie) > 1:
                            bild["grenzen"].append(um(linie))
                elif name == "countrynames":
                    for t in teilstuecke(g):
                        px, py = t[0]
                        if 0 <= px < groesse and 0 <= py < groesse:
                            bild["laender"].append([eig.get("name", b"").decode(), *um(t[:1])])
        bild["grenzen"] = mittellinien(bild["grenzen"])
        return bild

    def umgebung(self, x, z, radius):
        stufe = 9 if radius <= 14000 else 7 if radius <= 45000 else 5
        gesamt = {"land": [], "grenzen": [], "laender": [], "flaechen": [], "gebaeude": []}
        for kachel in self.bereich(stufe, x, z, radius):
            for art, liste in kachel.items():
                gesamt[art].extend(liste)
        return gesamt

    def alle_grenzen(self, stufe=7):
        n = 1 << stufe
        for kx in range(n):
            for ky in range(n):
                yield from self.kachel(stufe, kx, ky)["grenzen"]

    def schilder(self, stufe=7):
        """Alle Straßennummern und Symbole der ganzen Karte: [art, text, x, z]."""
        erste = sum(4 ** i for i in range(stufe))
        symbole = {b"toll_ico": "maut", b"weigh_ico": "waage",
                   b"weigh_station_ico": "waage", b"border_ico": "grenze"}
        gefunden, gesehen = [], set()
        n = 1 << stufe
        for kx in range(n):
            for ky in range(n):
                if not erste <= kachel_nummer(stufe, kx, ky) < erste + 4 ** stufe:
                    continue
                for _, groesse, objekte in ebenen(self.rohdaten(stufe, kx, ky), "spritelocations"):
                    um = umrechner(stufe, kx, ky, groesse)
                    for eig, g in objekte:
                        sprite = eig.get("sprite", b"")
                        px, py = teilstuecke(g)[0][0]
                        if not (0 <= px < groesse and 0 <= py < groesse):
                            continue
                        if sprite in symbole:
                            art, text = symbole[sprite], ""
                        elif eig.get("poiType") == b"road" and b"_" in sprite:
                            art, text = "strasse", sprite.decode().split("_")[1].upper()
                            text = text.replace("YLW", "")
                        else:
                            continue
                        x, z = um([(px, py)])
                        if (art, text, x, z) not in gesehen:
                            gesehen.add((art, text, x, z))
                            gefunden.append([art, text, x, z])
        return gefunden
