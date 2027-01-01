"""Busaufträge (Coaches DLC): liest den Block "TSGPSBusJob" des TruckSim-GPS-Plugins.

Aufbau: Zähler, Version, dann eine Liste aus (Etappe, Art, Name, Wert).
"""
import struct

NAME = "Local\\TSGPSBusJob"
GROESSE = 72 * 1024
PLAETZE = 512
ANFANG = 84          # hier beginnt die Liste
EINTRAG = 136        # Bytes je Eintrag
OHNE_ETAPPE = 0xFFFFFFFF


def text(roh, position):
    return roh[position:position + 64].split(b"\0")[0].decode("utf-8", "replace")


def eintraege(roh):
    """[(Etappe, Name, Wert)] oder [] wenn es keinen Busauftrag gibt."""
    if not roh or len(roh) < ANFANG or not struct.unpack_from("<I", roh, 4)[0]:
        return []
    if struct.unpack_from("<i", roh, 0)[0] & 1:        # Plugin schreibt gerade
        return None
    anzahl = min(struct.unpack_from("<I", roh, 16)[0], PLAETZE, (len(roh) - ANFANG) // EINTRAG)
    liste = []
    for i in range(anzahl):
        p = ANFANG + i * EINTRAG
        liste.append((struct.unpack_from("<I", roh, p)[0], text(roh, p + 8), text(roh, p + 72)))
    return liste


def zahl(wert):
    try:
        n = int(float(wert))
    except (TypeError, ValueError, OverflowError):
        return 0
    return n if 0 < n < OHNE_ETAPPE else 0


def auftrag(liste):
    """Macht aus den Einträgen die Haltestellenliste, oder None."""
    etappen, allgemein = {}, {}
    for etappe, name, wert in liste or []:
        if etappe == OHNE_ETAPPE:
            allgemein[name.removeprefix("bus_job.")] = wert
        else:
            etappen.setdefault(etappe, {})[name] = wert
    if not etappen:
        return None
    reihe = [etappen[i] for i in sorted(etappen)]

    def halt(e, seite, zeit, gaeste):
        return {"name": e.get(seite + ".name", "?"), "id": e.get(seite + ".id", ""), "typ": e.get(seite + ".type", ""),
                "plan": zahl(e.get(f"{seite}.{zeit}.planned")),
                "erledigt": bool(zahl(e.get(f"{seite}.{zeit}.actual"))),
                "gaeste": zahl(e.get(f"{seite}.{gaeste}.planned"))}

    halte = [halt(reihe[0], "source_stop", "departure_time", "entering_passengers")]
    halte += [halt(e, "destination_stop", "arrival_time", "leaving_passengers") for e in reihe]
    # wurde eine spätere Haltestelle erreicht, sind auch die davor erledigt
    letzte = max((i for i, h in enumerate(halte) if h["erledigt"]), default=-1)
    for h in halte[:letzte + 1]:
        h["erledigt"] = True
    offen = next((i for i, h in enumerate(halte) if not h["erledigt"]), None)

    def suche(teil):                  # Namen dieser Werte sind noch nicht dokumentiert
        return next((zahl(w) for n, w in allgemein.items() if teil in n), 0)

    return {"haltestellen": halte, "naechste": offen,
            "verguetung": suche("income"), "km": suche("distance_km")}


def beispiel():
    """Testdaten im selben Aufbau wie beim Plugin (für --demo --bus)."""
    orte = [("berlin", "Berlin"), ("hannover", "Hannover"), ("dortmund", "Dortmund")]
    liste = [(OHNE_ETAPPE, "bus_job.market", "quick_job")]
    for i in range(len(orte) - 1):
        for seite, (kennung, name) in (("source_stop", orte[i]), ("destination_stop", orte[i + 1])):
            liste += [(i, seite + ".id", kennung), (i, seite + ".name", name)]
        liste += [(i, "source_stop.departure_time.planned", str(2000 + i * 200)),
                  (i, "destination_stop.arrival_time.planned", str(2180 + i * 200)),
                  (i, "source_stop.entering_passengers.planned", str(31 - i * 20)),
                  (i, "destination_stop.leaving_passengers.planned", str(14 + i * 14))]
    liste.append((0, "source_stop.departure_time.actual", "2000"))
    roh = bytearray(ANFANG + len(liste) * EINTRAG)
    struct.pack_into("<iI", roh, 0, 2, 1)
    struct.pack_into("<I", roh, 16, len(liste))
    for i, (etappe, name, wert) in enumerate(liste):
        struct.pack_into("<II64s64s", roh, ANFANG + i * EINTRAG, etappe, 1, name.encode(), wert.encode())
    return bytes(roh)
