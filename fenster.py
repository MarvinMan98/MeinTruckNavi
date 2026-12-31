"""Das Fenster am PC: Status, Adresse fürs Handy, QR-Code und Knöpfe."""
import filecmp
import os
import re
import shutil
import sys
import threading
import time
import tkinter as tk
import traceback
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox

from pfade import DATEN, DEV, MITGELIEFERT

GRUND, KARTE, TEXT, GRAU = "#14202b", "#1e2d3b", "#ffffff", "#9fb3c4"
BLAU, GRUEN, GELB, ROT = "#35a7ff", "#3ddc84", "#ffc247", "#ff5d5d"
DLL = "trucksim-gps-telemetry.dll"


class Protokoll:
    """Ersetzt das schwarze Textfeld: letzte Zeile fürs Fenster, alles in eine Datei."""

    def __init__(self):
        self.zeile = ""
        try:
            self.datei = open(DATEN / "navi_protokoll.txt", "w", encoding="utf-8")
        except OSError:
            self.datei = None

    def write(self, text):
        if text.strip():
            self.zeile = text.strip().splitlines()[-1]
        if self.datei:
            self.datei.write(text)
            self.flush()

    def flush(self):
        if self.datei:
            self.datei.flush()


def spielordner():
    """Sucht ETS2 in allen Steam-Bibliotheken."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            steam = Path(winreg.QueryValueEx(k, "SteamPath")[0])
        vdf = (steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        bibliotheken = [steam] + [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', vdf)]
    except (ImportError, OSError):
        return None
    for b in bibliotheken:
        ordner = b / "steamapps" / "common" / "Euro Truck Simulator 2"
        if (ordner / "base.scs").exists():
            return ordner
    return None


def plugin_installieren():
    ordner = spielordner()
    if not ordner:
        wahl = filedialog.askdirectory(title="Ordner 'Euro Truck Simulator 2' auswählen")
        if not wahl:
            return
        ordner = Path(wahl)
    if not (ordner / "base.scs").exists():
        messagebox.showerror("Plugin", "Das ist nicht der ETS2-Ordner.")
        return
    quelle = MITGELIEFERT / "plugin" / DLL
    ziel = ordner / "bin" / "win_x64" / "plugins" / DLL
    if ziel.exists():
        if filecmp.cmp(quelle, ziel, shallow=False):
            messagebox.showinfo("Plugin", "Das Plugin ist schon installiert.")
            return
        if not messagebox.askyesno("Plugin", "Dort liegt eine andere Version (z. B. von TruckSim GPS). Ersetzen?"):
            return
    try:
        ziel.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(quelle, ziel)
    except OSError as fehler:
        messagebox.showerror("Plugin", f"Kopieren ging nicht. ETS2 und HaulMP beenden.\n\n{fehler}")
        return
    messagebox.showinfo("Plugin", f"Installiert in:\n{ziel.parent}\n\nBeim Spielstart die SDK-Frage bestätigen.")


def blitzer_auslesen():
    if not messagebox.askokcancel("Blitzer und Haltestellen",
                                  "Normalerweise nicht nötig: Die Daten sind eingebaut.\n\n"
                                  "Zum Selbst-Auslesen müssen Node.js und die Microsoft C++ Build Tools installiert sein "
                                  "(siehe Anleitung).\nETS2 vorher schließen.\n\n"
                                  "Danach MeinTruckNavi neu starten."):
        return
    ziel = DATEN / "blitzer_werkzeug"
    shutil.copytree(MITGELIEFERT / "blitzer_werkzeug", ziel, dirs_exist_ok=True)
    os.startfile(ziel / "BLITZER_AUSLESEN.bat")


def anleitung():
    name = "ANLEITUNG.txt" if DEV else "ANLEITUNG_SPIELER.txt"
    ziel = DATEN / name
    shutil.copyfile(MITGELIEFERT / name, ziel)
    os.startfile(ziel)


def plugin_da():
    """True, wenn im gefundenen Spielordner genau unser Plugin liegt."""
    ordner = spielordner()
    if not ordner:
        return False
    ziel = ordner / "bin" / "win_x64" / "plugins" / DLL
    try:
        return filecmp.cmp(MITGELIEFERT / "plugin" / DLL, ziel, shallow=False)
    except OSError:
        return False


def qr_zeichnen(flaeche, text):
    try:
        import qrcode
    except ImportError:
        return False
    code = qrcode.QRCode(border=2)
    code.add_data(text)
    matrix = code.get_matrix()
    k = int(flaeche["width"]) // len(matrix)
    rand = (int(flaeche["width"]) - k * len(matrix)) // 2
    flaeche.create_rectangle(0, 0, 999, 999, fill="white", width=0)
    for y, reihe in enumerate(matrix):
        for x, an in enumerate(reihe):
            if an:
                flaeche.create_rectangle(rand + x * k, rand + y * k, rand + (x + 1) * k, rand + (y + 1) * k,
                                         fill="black", width=0)
    return True


def knopf(eltern, text, befehl, farbe=KARTE):
    return tk.Button(eltern, text=text, command=befehl, bg=farbe, fg=TEXT, activebackground=BLAU,
                     activeforeground=TEXT, relief="flat", bd=0, font=("Segoe UI", 10), padx=12, pady=8,
                     cursor="hand2")


def zeigen(arbeit, adresse, spiel, handy_zuletzt, version):
    """arbeit() läuft im Hintergrund und liefert True, wenn das Fenster zugehen soll (Update)."""
    protokoll = Protokoll()
    sys.stdout = sys.stderr = protokoll
    stand = {"ende": False, "fehler": None}

    def hintergrund():
        try:
            stand["ende"] = bool(arbeit())
        except BaseException as fehler:
            traceback.print_exc()
            stand["fehler"] = str(fehler)

    w = tk.Tk()
    titel = "MeinTruckNavi Dev" if DEV else "MeinTruckNavi"
    w.title(titel)
    w.configure(bg=GRUND, padx=22, pady=18)
    w.resizable(False, False)
    try:
        w.iconbitmap(MITGELIEFERT / "symbol.ico")
    except tk.TclError:
        pass

    def schrift(eltern, text, groesse=10, farbe=TEXT, fett=False, grund=GRUND):
        return tk.Label(eltern, text=text, bg=grund, fg=farbe,
                        font=("Segoe UI Semibold" if fett else "Segoe UI", groesse))

    def karte(eltern):
        return tk.Frame(eltern, bg=KARTE, padx=16, pady=12, highlightthickness=1,
                        highlightbackground="#2d4154")

    # Kopf mit Symbol
    kopf = tk.Frame(w, bg=GRUND)
    kopf.pack(fill="x")
    zeichen = tk.Canvas(kopf, width=44, height=44, bg=KARTE, highlightthickness=0)
    zeichen.create_polygon(22, 7, 34, 35, 22, 29, 10, 35, fill=BLAU)
    zeichen.pack(side="left", padx=(0, 12))
    namen = tk.Frame(kopf, bg=GRUND)
    namen.pack(side="left")
    schrift(namen, titel, 18, fett=True).pack(anchor="w")
    schrift(namen, f"Version {version}", 9, GRAU).pack(anchor="w")

    status = karte(w)
    status.pack(fill="x", pady=(14, 0))
    zeilen = {}
    for spalte, name in enumerate(("Navi", "Spiel", "Handy")):
        feld = tk.Frame(status, bg=KARTE)
        feld.grid(row=0, column=spalte, sticky="w")
        punkt = schrift(feld, "●", 12, GRAU, grund=KARTE)
        punkt.pack(side="left")
        schrift(feld, name, 10, fett=True, grund=KARTE).pack(side="left", padx=(4, 0))
        wert = schrift(status, "", 9, GRAU, grund=KARTE)
        wert.grid(row=1, column=spalte, sticky="w")
        zeilen[name] = (punkt, wert)
    status.columnconfigure((0, 1, 2), weight=1, uniform="s")

    mitte = karte(w)
    mitte.pack(fill="x", pady=(10, 0))
    links = tk.Frame(mitte, bg=KARTE)
    links.pack(side="left", fill="y")
    schrift(links, "In der Handy-App eingeben", 10, GRAU, grund=KARTE).pack(anchor="w", pady=(8, 0))
    ohne_http = adresse.removeprefix("http://")
    tk.Label(links, text=ohne_http, bg=KARTE, fg=BLAU, font=("Consolas", 18, "bold")).pack(anchor="w", pady=6)

    def kopieren():
        w.clipboard_clear()
        w.clipboard_append(ohne_http)

    knopf(links, "Adresse kopieren", kopieren, GRUND).pack(anchor="w")
    rechts = tk.Frame(mitte, bg=KARTE)
    rechts.pack(side="right", padx=(18, 0))
    qr = tk.Canvas(rechts, width=140, height=140, bg="white", highlightthickness=0)
    if qr_zeichnen(qr, adresse):
        qr.pack()
        schrift(rechts, "Ohne App: scannen", 9, GRAU, grund=KARTE).pack(pady=(4, 0))

    eintraege = [
        ("Plugin installieren", plugin_installieren),
        ("App fürs Handy", lambda: webbrowser.open("https://github.com/MarvinMan98/MeinTruckNavi/releases/latest")),
        ("Anleitung", anleitung),
    ]
    if DEV:
        eintraege += [
            ("Blitzer und Haltestellen", blitzer_auslesen),
            ("Datenordner öffnen", lambda: os.startfile(DATEN)),
            ("Protokoll öffnen", lambda: os.startfile(DATEN / "navi_protokoll.txt")),
        ]
    knoepfe = tk.Frame(w, bg=GRUND)
    knoepfe.pack(fill="x", pady=(10, 0))
    gemacht = []
    for i, (text, befehl) in enumerate(eintraege):
        k = knopf(knoepfe, text, befehl)
        k.grid(row=i // 3, column=i % 3, sticky="ew", padx=3, pady=3)
        gemacht.append(k)
    knoepfe.columnconfigure((0, 1, 2), weight=1, uniform="k")

    def plugin_knopf():
        """Blau, solange das Plugin fehlt; danach mit Haken."""
        da = plugin_da()
        gemacht[0].configure(text="✓ Plugin installiert" if da else "Plugin installieren",
                             bg=KARTE if da else "#2563eb")

    def installieren():
        plugin_installieren()
        plugin_knopf()

    gemacht[0].configure(command=installieren)
    plugin_knopf()
    meldung = tk.Label(w, text="", bg=GRUND, fg=GRAU, font=("Segoe UI", 9), wraplength=400, justify="left")
    meldung.pack(anchor="w", pady=(8, 0))

    def setzen(name, farbe, text):
        zeilen[name][0]["fg"] = farbe
        zeilen[name][1]["text"] = text

    def takt():
        if stand["ende"]:
            w.destroy()
            return
        d = spiel()
        if stand["fehler"]:
            setzen("Navi", ROT, "Fehler, siehe unten")
        elif d is None:
            setzen("Navi", GELB, "startet ...")
        else:
            setzen("Navi", GRUEN, "läuft")
        if d and d.get("verbunden"):
            setzen("Spiel", GRUEN, "verbunden")
        else:
            setzen("Spiel", GRAU, "wartet auf ETS2")
        if time.time() - handy_zuletzt() < 3:
            setzen("Handy", GRUEN, "verbunden")
        else:
            setzen("Handy", GRAU, "nicht verbunden")
        meldung["text"] = stand["fehler"] or (
            "Dieses Fenster offen lassen, solange du fährst." if d else protokoll.zeile)
        w.after(500, takt)

    threading.Thread(target=hintergrund, daemon=True).start()
    takt()
    w.mainloop()
