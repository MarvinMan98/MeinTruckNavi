"""Erkennt Linienstücke, die auf einer Fährstrecke liegen.

Die Straßenkacheln enthalten auch die Fähren, ohne sie zu kennzeichnen.
"""
import math

ZELLE = 2000
RAND = 400                       # größte Toleranz, die abgefragt wird


class Faehrennetz:
    def __init__(self, linien):
        self.raster = {}
        for l in linien:
            for i in range(0, len(l) - 3, 2):
                stueck = l[i:i + 4]
                ax, az, bx, bz = stueck
                schritte = int(math.hypot(bx - ax, bz - az) // ZELLE) + 1
                zellen = set()
                for s in range(schritte + 1):
                    x, z = ax + (bx - ax) * s / schritte, az + (bz - az) * s / schritte
                    for dx in (-RAND, 0, RAND):
                        for dz in (-RAND, 0, RAND):
                            zellen.add((int((x + dx) // ZELLE), int((z + dz) // ZELLE)))
                for zelle in zellen:
                    self.raster.setdefault(zelle, []).append(stueck)

    def nah(self, x, z, abstand):
        for ax, az, bx, bz in self.raster.get((int(x // ZELLE), int(z // ZELLE)), ()):
            dx, dz = bx - ax, bz - az
            t = max(0, min(1, ((x - ax) * dx + (z - az) * dz) / (dx * dx + dz * dz or 1)))
            if math.hypot(x - ax - t * dx, z - az - t * dz) <= abstand:
                return True
        return False

    def auf_faehre(self, ax, az, bx, bz, abstand):
        """Liegt das ganze Stück (Anfang, Mitte, Ende) auf einer Fähre?"""
        return (self.nah((ax + bx) / 2, (az + bz) / 2, abstand)
                and self.nah(ax, az, abstand) and self.nah(bx, bz, abstand))

    def ohne_faehren(self, linie, abstand):
        """Zerlegt eine Straßenlinie und lässt die Fährstücke weg."""
        teile, teil = [], linie[:2]
        for i in range(0, len(linie) - 3, 2):
            if self.auf_faehre(*linie[i:i + 4], abstand):
                if len(teil) > 2:
                    teile.append(teil)
                teil = linie[i + 2:i + 4]
            else:
                teil += linie[i + 2:i + 4]
        if len(teil) > 2:
            teile.append(teil)
        return teile
