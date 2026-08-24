#!/usr/bin/env python3
"""Alle Pruefungen auf einmal - und die Abgleichsprobe.

    python3 tests/test_alles.py

Der letzte Block ist der wichtigste und der unscheinbarste: Die Dateien
unter `pico/` gibt es auch anderswo (dort, wo sie entstanden sind). Zwei
Kopien derselben Datei laufen frueher oder spaeter auseinander, und dann
funkt der Pico etwas anderes, als die Pruefungen behaupten. Steht in der
Umgebung ein Herkunftsordner, wird hier verglichen; sonst gibt es eine
ehrliche LUECKE - keine stille Zustimmung.

    BRMESH_HERKUNFT=/pfad/zum/original python3 tests/test_alles.py
"""

import os
import subprocess
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent

PRUEFUNGEN = [
    ("Umrechnung HA <-> Bruecke", [sys.executable, "tests/test_befehle.py"]),
    ("Raumnamen und Symbole", [sys.executable, "tests/test_raeume.py"]),
    ("Funksprueche lesen", [sys.executable, "tools/funk_lesen.py", "--selbsttest"]),
    ("Pakete bauen (fastcon)", [sys.executable, "pico/fastcon.py", "--selbsttest"]),
    ("Lampenbefehle", [sys.executable, "pico/lampen_befehle.py", "--selbsttest"]),
    ("Bruecke (Logik)", [sys.executable, "tests/test_bruecke.py"]),
    ("Optionale KI-Hilfe", [sys.executable, "tools/hilfe_ki.py", "--selbsttest"]),
]

# Dateien, die es doppelt gibt und die deshalb nie auseinanderlaufen duerfen.
GEMEINSAM = ["fastcon.py", "lampen_befehle.py", "lampen_deutung.py",
             "lampen_lesen.py", "bruecke_wlan.py", "main.py", "bruecke.py"]


def main() -> int:
    fehler, luecken = [], []

    for name, befehl in PRUEFUNGEN:
        pfad = WURZEL / befehl[1]
        if not pfad.is_file():
            print("  LUECKE  %-28s - %s fehlt" % (name, befehl[1]))
            luecken.append(name)
            continue
        lauf = subprocess.run(befehl, cwd=WURZEL, capture_output=True, text=True)
        if lauf.returncode == 0:
            print("  ok      %s" % name)
        else:
            print("  FEHLER  %s" % name)
            for zeile in (lauf.stdout + lauf.stderr).splitlines():
                if "FEHLER" in zeile:
                    print("            %s" % zeile.strip())
            fehler.append(name)

    # --- Abgleich mit dem Herkunftsordner ---
    herkunft = os.environ.get("BRMESH_HERKUNFT")
    if not herkunft:
        print("  LUECKE  Abgleich mit dem Herkunftsordner - BRMESH_HERKUNFT "
              "nicht gesetzt")
        luecken.append("Abgleich")
    elif not Path(herkunft).is_dir():
        print("  LUECKE  Abgleich - %s ist kein Ordner" % herkunft)
        luecken.append("Abgleich")
    else:
        auseinander = []
        for name in GEMEINSAM:
            hier = WURZEL / "pico" / name
            dort = Path(herkunft) / name
            if not dort.is_file():
                continue
            if hier.read_bytes() != dort.read_bytes():
                auseinander.append(name)
        if auseinander:
            print("  FEHLER  Abgleich - auseinandergelaufen: %s"
                  % ", ".join(auseinander))
            fehler.append("Abgleich")
        else:
            print("  ok      Abgleich mit dem Herkunftsordner")

    print("")
    if fehler:
        print("%d Pruefung(en) fehlgeschlagen: %s" % (len(fehler),
                                                      ", ".join(fehler)))
    if luecken:
        print("%d Luecke(n): %s" % (len(luecken), ", ".join(luecken)))
        print("Eine Luecke ist kein Erfolg - sie sagt nur, dass etwas "
              "ungeprueft blieb.")
    if not fehler and not luecken:
        print("Alles gruen.")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
