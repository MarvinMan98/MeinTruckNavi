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

from pfade import DATEN, MITGELIEFERT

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
    ziel = DATEN / "ANLEITUNG.txt"
    shutil.copyfile(MITGELIEFERT / "ANLEITUNG.txt", ziel)
    os.startfile(ziel)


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
    w.title("MeinTruckNavi")
    w.configure(bg=GRUND, padx=22, pady=16)
    w.resizable(False, False)

    tk.Label(w, text="MeinTruckNavi", bg=GRUND, fg=TEXT, font=("Segoe UI Semibold", 20)).pack(anchor="w")
    tk.Label(w, text=f"Version {version}", bg=GRUND, fg=GRAU, font=("Segoe UI", 9)).pack(anchor="w")

    def karte():
        r = tk.Frame(w, bg=KARTE, padx=14, pady=10)
        r.pack(fill="x", pady=(10, 0))
        return r

    status = karte()
    zeilen = {}
    for name in ("Navi", "Spiel", "Handy"):
        z = tk.Frame(status, bg=KARTE)
        z.pack(fill="x", pady=1)
        punkt = tk.Label(z, text="●", bg=KARTE, fg=GRAU, font=("Segoe UI", 12))
        punkt.pack(side="left")
        tk.Label(z, text=name, bg=KARTE, fg=TEXT, width=7, anchor="w", font=("Segoe UI", 10)).pack(side="left")
        wert = tk.Label(z, text="", bg=KARTE, fg=GRAU, anchor="w", font=("Segoe UI", 10))
        wert.pack(side="left")
        zeilen[name] = (punkt, wert)

    mitte = karte()
    tk.Label(mitte, text="In der Handy-App eingeben", bg=KARTE, fg=GRAU, font=("Segoe UI", 10)).pack()
    ohne_http = adresse.removeprefix("http://")
    tk.Label(mitte, text=ohne_http, bg=KARTE, fg=BLAU, font=("Consolas", 22, "bold")).pack(pady=4)

    def kopieren():
        w.clipboard_clear()
        w.clipboard_append(ohne_http)

    knopf(mitte, "Adresse kopieren", kopieren, GRUND).pack()
    qr = tk.Canvas(mitte, width=168, height=168, bg="white", highlightthickness=0)
    if qr_zeichnen(qr, adresse):
        qr.pack(pady=(10, 4))
        tk.Label(mitte, text="Ohne App: mit der Handykamera scannen", bg=KARTE, fg=GRAU,
                 font=("Segoe UI", 9)).pack()

    knoepfe = tk.Frame(w, bg=GRUND)
    knoepfe.pack(fill="x", pady=(12, 0))
    for i, (text, befehl) in enumerate((
            ("Plugin installieren", plugin_installieren),
            ("Blitzer und Haltestellen", blitzer_auslesen),
            ("Anleitung", anleitung),
            ("App fürs Handy", lambda: webbrowser.open(
                "https://github.com/MarvinMan98/MeinTruckNavi/releases/latest")))):
        knopf(knoepfe, text, befehl).grid(row=i // 2, column=i % 2, sticky="ew", padx=3, pady=3)
    knoepfe.columnconfigure((0, 1), weight=1, uniform="k")
    meldung = tk.Label(w, text="", bg=GRUND, fg=GRAU, font=("Segoe UI", 9), wraplength=360, justify="left")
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
            setzen("Navi", GRUEN, "läuft (dieses Fenster offen lassen)")
        if d and d.get("verbunden"):
            setzen("Spiel", GRUEN, "verbunden")
        else:
            setzen("Spiel", GRAU, "wartet auf ETS2")
        if time.time() - handy_zuletzt() < 3:
            setzen("Handy", GRUEN, "verbunden")
        else:
            setzen("Handy", GRAU, "noch nicht verbunden")
        meldung["text"] = stand["fehler"] or ("" if d else protokoll.zeile)
        w.after(500, takt)

    threading.Thread(target=hintergrund, daemon=True).start()
    takt()
    w.mainloop()
