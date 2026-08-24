#!/usr/bin/env python3
"""Eigene Prueflinge anlegen: echte Funkpakete deiner Lampen mitschneiden.

**Wozu das gut ist.** Die Kodierung dieser Lampen ist verwickelt
(Verschluesselung, Bit-Spiegelung, Whitening, CRC). Wer sie nachbaut,
kann sie durchgaengig falsch bauen UND falsch zerlegen - der Rundlauf
stimmt dann trotzdem, und nichts faellt auf. Genau so galt die falsche
CRC verbreiteter Vorlagen lange als richtig. Erst zwei aus der Luft
gegriffene Pakete einer echten App haben sie ueberfuehrt.

Solche Pakete sind deshalb der wertvollste Test dieses Projekts. Sie
liegen aber NICHT im Repo, denn:

**Ein mitgeschnittenes Paket enthaelt deinen Mesh-Schluessel im
Klartext.** Die Nutzlast wird mit Nullen auf zwoelf Byte aufgefuellt,
und diese Fuellbytes werden mit dem Schluessel XOR-verknuepft - und
0 XOR k ergibt k. Wer ein Paket veroeffentlicht, veroeffentlicht seinen
Schluessel gleich mit. (Genau darauf beruht auch die Schluesselsuche
dieses Projekts: Deshalb braucht es hier kein Android und kein
`adb logcat`, anders als in den ueblichen Anleitungen.)

Was der Schluessel wert ist: Er gilt nur fuer deine Lampen und nur in
Bluetooth-Reichweite - also im Haus oder davor. Wer ihn hat, kann dort
Licht schalten. Mehr nicht: kein Zugang zum Netz, zu Konten oder zu
anderen Geraeten.

**Ablauf:**

    python3 tools/anker_erzeugen.py

Das Werkzeug laesst die Bruecke zuhoeren, waehrend du in der
Hersteller-App schaltest, rechnet den Schluessel zurueck, prueft ihn
(Paket wird damit neu gebaut und Byte fuer Byte verglichen) und legt
`pico/mitschnitte.json` an. Danach pruefen die Selbsttests gegen echte
Geraete statt nur gegen sich selbst.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "pico"))
sys.path.insert(0, str(WURZEL / "tools"))

import fastcon          # noqa: E402
import funk_lesen       # noqa: E402

ZUGANG = WURZEL / "bruecke_zugang.json"
ZIEL = WURZEL / "pico" / "mitschnitte.json"


def lauschen(ziel, ms):
    anfrage = urllib.request.Request(
        ziel["adresse"].rstrip("/") + "/lauschen",
        data=json.dumps({"ms": ms}).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Token": ziel["token"]},
        method="POST")
    with urllib.request.urlopen(anfrage, timeout=ms / 1000 + 15) as antwort:
        return json.loads(antwort.read().decode("utf-8"))


def main() -> int:
    print(__doc__)

    if not ZUGANG.is_file():
        print("FEHLER %s fehlt - erst tools/einrichten.py laufen lassen."
              % ZUGANG.name)
        return 1
    ziel = json.loads(ZUGANG.read_text(encoding="utf-8"))

    if ZIEL.is_file():
        print("Es gibt schon %s." % ZIEL.name)
        if not input("  Ueberschreiben? (j/n) [n]: ").strip().lower().startswith("j"):
            return 0

    print("\nGleich wird 15 Sekunden gehorcht. Schalte waehrenddessen in")
    print("der Hersteller-App mehrfach einen RAUM (an, aus, Farbe).")
    input("Bereit? Enter druecken ")

    # Die Bruecke meldet die Rohpakete nicht - sie deutet sie. Deshalb
    # geht es hier ueber ihren Lauschweg und den Schluessel, den sie
    # dabei zurueckrechnet, wenn ihr eigener nicht passt.
    ergebnis = lauschen(ziel, 15000)
    print("\n  %d Pakete gehoert, %d gedeutet."
          % (ergebnis.get("pakete", 0), ergebnis.get("gedeutet", 0)))

    if not ergebnis.get("pakete"):
        print("  Nichts gehoert. Die Lampen funken nur, WAEHREND die App")
        print("  sendet - also waehrend des Lauschens druecken.")
        return 1

    print("\nDie Bruecke gibt Rohpakete nicht heraus - das ist Absicht.")
    print("Fuer echte Anker brauchst du den USB-Weg, weil dort die")
    print("ungedeuteten Bytes anfallen:")
    print()
    print("    python3 -c \"import sys; sys.path.insert(0,'tools');")
    print("      import pico_draht, funk_lesen")
    print("      d = pico_draht.Draht(); d.programm_starten('bruecke.py')")
    print("      for z in d.frage_viele('SCAN 15000', 20):")
    print("          g = funk_lesen.lies_geraet_zeile(z)")
    print("          if g and g['ist_lampe']: print(g['roh'].hex())")
    print("      d.schliessen()\"")
    print()
    print("Die ausgegebenen Hexzeilen kannst du hier einsetzen:")

    roh = input("\n  Ein Paket (Hex, leer = abbrechen): ").strip()
    if not roh:
        return 0
    try:
        paket = bytes.fromhex(roh)
    except ValueError:
        print("  Das ist kein Hex.")
        return 1

    schluessel = fastcon.mesh_key_aus_paket(funk_lesen._angleichen(paket))
    if not schluessel:
        print("  Aus diesem Paket laesst sich kein Schluessel zurueckrechnen.")
        print("  Es war vermutlich kein Fastcon-Befehl (z.B. der Zeitstempel).")
        return 1

    info = fastcon.zerlege_paket(funk_lesen._angleichen(paket))
    gelesen = funk_lesen.lies_befehl(paket, schluessel)
    print("\n  Schluessel zurueckgerechnet: %s" % schluessel.hex())
    print("  (bewiesen: das Paket laesst sich damit bitgenau nachbauen)")

    eintrag = {
        "name": "A",
        "advertisement": paket.hex(),
        "mesh_key": schluessel.hex(),
        "sequenz": info["sequenz"],
        "lampe": gelesen["lampe"] if gelesen else 0,
        "daten": gelesen["daten"] if gelesen else "",
        "koerper": info["koerper_roh"].hex(),
        "crc": info["crc_berechnet"],
    }
    ZIEL.write_text(json.dumps(
        {"_hinweis": "ECHTE Funkmitschnitte. Sie enthalten den "
                     "Mesh-Schluessel im Klartext - diese Datei gehoert "
                     "NICHT in ein oeffentliches Repo (steht in .gitignore).",
         "mitschnitte": [eintrag]}, indent=2) + "\n", encoding="utf-8")
    print("\n  %s geschrieben." % ZIEL)
    print("  Gegenprobe:  python3 pico/fastcon.py --selbsttest")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nAbgebrochen.")
        sys.exit(1)
