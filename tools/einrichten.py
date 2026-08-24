#!/usr/bin/env python3
"""Einrichtungs-Assistent: vom nackten Pico W zur fertigen Funkbruecke.

Fuehrt Schritt fuer Schritt durch alles, was noetig ist - auch durch die
zwei Dinge, an denen man sonst haengenbleibt:

* **Der Mesh-Schluessel der Lampen.** Er steht in keiner App sichtbar.
  Die gaengigen Anleitungen verlangen ein Android-Geraet mit
  `adb logcat`. Hier hoert die Bruecke stattdessen mit, waehrend du in
  der Hersteller-App eine Lampe schaltest, und rechnet ihn aus dem
  Funkspruch zurueck.
* **Die Raumnummern.** Sie stehen ebenfalls im Funkspruch. Du musst die
  Lampe also nicht sehen: einmal in der App druecken, Namen eintippen,
  fertig.

Aufruf:

    python3 tools/einrichten.py

Es wird nichts ueberschrieben, ohne zu fragen, und der Assistent laesst
sich jederzeit mit Strg-C abbrechen und spaeter neu starten - schon
Erledigtes wird dann uebernommen.

Laeuft eine KI auf diesem Rechner (Ollama), erklaert sie Fehlermeldungen
auf Wunsch in ruhigem Deutsch. Ohne sie geht alles genauso.
"""

from __future__ import annotations

import getpass
import json
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
PICO = WURZEL / "pico"
KONFIG = PICO / "bruecke_konfig.json"
ZUGANG = WURZEL / "bruecke_zugang.json"

sys.path.insert(0, str(WURZEL / "tools"))
import funk_lesen                     # noqa: E402
import hilfe_ki                       # noqa: E402
import pico_draht                     # noqa: E402

# Was auf den Pico gehoert. fastcon, lampen_befehle und lampen_deutung
# sind DIESELBEN Dateien, die auch ein Rechner benutzen wuerde - keine
# portierten Kopien mit eigenem Leben.
DATEIEN = ["fastcon.py", "lampen_befehle.py", "lampen_deutung.py",
           "bruecke_wlan.py", "main.py", "bruecke_konfig.json"]

PLATZHALTER = ("HIER_DEIN_WLAN_NAME", "HIER_DEIN_WLAN_PASSWORT",
               "WIRD_BEIM_EINRICHTEN_ERZEUGT", "DEIN_MESH_KEY_8_HEXZIFFERN")


# ----------------------------------------------------------------------
# Kleine Helfer fuers Gespraech
# ----------------------------------------------------------------------

def titel(text: str) -> None:
    print("\n" + "=" * 68)
    print("  " + text)
    print("=" * 68)


def frage(text: str, vorgabe: str = "") -> str:
    hinweis = " [%s]" % vorgabe if vorgabe else ""
    try:
        antwort = input("  %s%s: " % (text, hinweis)).strip()
    except (EOFError, KeyboardInterrupt):
        print("\n  Abgebrochen. Nichts Halbes bleibt zurueck - beim naechsten")
        print("  Start geht es hier weiter.")
        sys.exit(1)
    return antwort or vorgabe


def ja(text: str, vorgabe: bool = True) -> bool:
    antwort = frage("%s (j/n)" % text, "j" if vorgabe else "n").lower()
    return antwort.startswith("j")


def klemmt(meldung: str, zusatz: str = "") -> None:
    """Ein Problem melden - und auf Wunsch erklaeren lassen."""
    print("\n  PROBLEM: %s" % meldung)
    if hilfe_ki.erreichbar() and ja("Soll die KI auf diesem Rechner das "
                                    "erklaeren?", True):
        hilfe_ki.vielleicht_erklaeren(meldung, zusatz)


# ----------------------------------------------------------------------
# Schritt 1: Werkzeuge und Geraet
# ----------------------------------------------------------------------

def mpremote_finden() -> list[str] | None:
    """mpremote als Befehl oder als Modul - eins von beidem genuegt."""
    if (pfad := shutil.which("mpremote")):
        return [pfad]
    probe = subprocess.run([sys.executable, "-m", "mpremote", "--help"],
                           capture_output=True, text=True)
    if probe.returncode == 0:
        return [sys.executable, "-m", "mpremote"]
    return None


def werkzeuge_pruefen() -> list[str] | None:
    titel("Schritt 1 von 6: Werkzeuge")

    try:
        import serial                              # noqa: F401
        print("  ok   pyserial ist da")
    except ImportError:
        klemmt("pyserial fehlt.",
               "Es wird gebraucht, um mit dem Pico zu sprechen.")
        print("\n  Installieren mit:\n    pip install pyserial mpremote")
        return None

    mpremote = mpremote_finden()
    if not mpremote:
        klemmt("mpremote fehlt.",
               "Damit werden die Dateien auf den Pico kopiert.")
        print("\n  Installieren mit:\n    pip install mpremote")
        return None
    print("  ok   mpremote ist da")
    return mpremote


def geraet_pruefen() -> bool:
    titel("Schritt 2 von 6: Der Pico W")

    anschluss = pico_draht.anschluss_finden()
    if not anschluss:
        klemmt("Am USB ist kein Pico zu finden.",
               "Der Pico W soll per USB-Kabel am Rechner stecken.")
        print("\n  Zwei haeufige Ursachen:")
        print("   - Das Kabel uebertraegt nur Strom, keine Daten.")
        print("   - Auf dem Pico laeuft noch kein MicroPython. Dann zuerst")
        print("     die Firmware von micropython.org/download/RPI_PICO_W/")
        print("     aufspielen (BOOTSEL gedrueckt halten, einstecken, die")
        print("     .uf2-Datei auf das erscheinende Laufwerk ziehen).")
        return False
    print("  ok   gefunden an %s" % anschluss)

    try:
        with pico_draht.Draht() as draht:
            fassung = draht.micropython_fassung()
            if fassung:
                print("  ok   MicroPython: %s" % fassung)
            if not draht.kann_bluetooth():
                klemmt("Dieser Pico kann kein Bluetooth.",
                       "MicroPython bis 1.19 hat auf dem Pico W kein "
                       "Bluetooth. Ohne Bluetooth kann die Bruecke nichts "
                       "funken.")
                print("\n  Abhilfe: MicroPython aktualisieren (1.20 oder neuer)")
                print("  von micropython.org/download/RPI_PICO_W/")
                print("  Aus der Ferne geht das so - der Pico meldet sich")
                print("  danach als Laufwerk, auf das die .uf2-Datei gehoert:")
                print("    python3 -c \"import serial; s=serial.Serial('%s');"
                      " s.write(b'\\x03import machine\\r\\n"
                      "machine.bootloader()\\r\\n')\"" % anschluss)
                return False
            print("  ok   Bluetooth ist an Bord")
    except pico_draht.KeinPico as fehler:
        klemmt(str(fehler))
        return False
    return True


# ----------------------------------------------------------------------
# Schritt 3: WLAN
# ----------------------------------------------------------------------

def konfig_laden() -> dict:
    if KONFIG.is_file():
        return json.loads(KONFIG.read_text(encoding="utf-8"))
    vorlage = PICO / "bruecke_konfig_vorlage.json"
    return json.loads(vorlage.read_text(encoding="utf-8"))


def konfig_sichern(konfig: dict) -> None:
    KONFIG.write_text(json.dumps(konfig, indent=2, ensure_ascii=False) + "\n",
                      encoding="utf-8")


def wlan_erfragen(konfig: dict) -> dict:
    titel("Schritt 3 von 6: WLAN-Zugang")
    print("  Der Pico braucht dein WLAN, um von Home Assistant erreichbar")
    print("  zu sein. Beides bleibt auf diesem Rechner und auf dem Pico.")
    print("  (2,4 GHz - der Pico W kann kein 5-GHz-Netz.)\n")

    alt = konfig.get("wlan_ssid", "")
    if alt in PLATZHALTER:
        alt = ""
    konfig["wlan_ssid"] = frage("WLAN-Name", alt)

    if konfig.get("wlan_passwort") not in PLATZHALTER and konfig.get("wlan_passwort"):
        if not ja("Ein Passwort ist gespeichert. Behalten?", True):
            konfig["wlan_passwort"] = getpass.getpass("  WLAN-Passwort: ")
    else:
        konfig["wlan_passwort"] = getpass.getpass("  WLAN-Passwort: ")

    if konfig.get("token") in PLATZHALTER or not konfig.get("token"):
        konfig["token"] = secrets.token_hex(16)
        print("\n  Token erzeugt. Es schuetzt die Bruecke davor, dass jeder")
        print("  im WLAN dein Licht schalten kann - du brauchst es gleich")
        print("  fuer Home Assistant.")

    konfig_sichern(konfig)
    return konfig


# ----------------------------------------------------------------------
# Schritt 4: Mesh-Schluessel mitschneiden
# ----------------------------------------------------------------------

def horchen(draht, dauer_ms: int = 20000) -> list[bytes]:
    """Eine Runde zuhoeren und die Lampenpakete zurueckgeben."""
    zeilen = draht.frage_viele("SCAN %d" % dauer_ms, dauer_ms / 1000 + 5)
    pakete = []
    for zeile in zeilen:
        geraet = funk_lesen.lies_geraet_zeile(zeile)
        if geraet and geraet["ist_lampe"]:
            pakete.append(geraet["roh"])
    return pakete


def mesh_key_erfragen(konfig: dict) -> dict:
    titel("Schritt 4 von 6: Der Mesh-Schluessel deiner Lampen")

    alt = konfig.get("mesh_key", "")
    if alt not in PLATZHALTER and re.fullmatch(r"[0-9a-fA-F]{8}", alt or ""):
        print("  Gespeichert ist: %s" % alt)
        if ja("Diesen behalten?", True):
            return konfig

    print("  Der Schluessel ist die Zahl, mit der deine Lampen verschluesselt")
    print("  angesprochen werden. Er steht in keiner App sichtbar - aber in")
    print("  jedem Funkspruch, den die App sendet. Der Pico hoert kurz mit.\n")
    print("  Wenn du ihn schon kennst (8 Hexziffern), kannst du ihn auch")
    print("  eintippen.\n")

    getippt = frage("Schluessel eintippen (oder leer lassen zum Mitschneiden)")
    if getippt:
        if not re.fullmatch(r"[0-9a-fA-F]{8}", getippt):
            print("  Das sind keine 8 Hexziffern - ich schneide lieber mit.")
        else:
            konfig["mesh_key"] = getippt.lower()
            konfig_sichern(konfig)
            return konfig

    print("\n  Gleich geht es los. Halte dein Handy mit der Hersteller-App")
    print("  bereit (BRMesh, BRLight o.ae.) und bleib in der Naehe des Pico.")
    print("  Waehrend gehorcht wird, druecke in der App mehrfach eine Lampe")
    print("  an und aus.\n")
    frage("Bereit? Enter druecken")

    try:
        with pico_draht.Draht() as draht:
            if not draht.programm_starten("bruecke.py"):
                klemmt("Das Mithoer-Programm startet nicht.",
                       "Es sollte als bruecke.py auf dem Pico liegen.")
                return konfig

            for runde in range(1, 7):
                print("  Runde %d von 6 - JETZT in der App schalten ..."
                      % runde)
                pakete = horchen(draht)
                schluessel = funk_lesen.mesh_key_finden(pakete)
                if schluessel:
                    print("\n  GEFUNDEN: %s" % schluessel)
                    print("  (nachgeprueft: das Paket laesst sich damit")
                    print("   bitgenau nachbauen - geraten ist das nicht)")
                    konfig["mesh_key"] = schluessel
                    konfig_sichern(konfig)
                    return konfig
                print("     nichts Brauchbares gehoert (%d Lampenpakete)"
                      % len(pakete))
    except pico_draht.KeinPico as fehler:
        klemmt(str(fehler))
        return konfig

    klemmt("Kein Schluessel gefunden.",
           "Die Lampen funken nur, waehrend die App tatsaechlich einen "
           "Befehl sendet. Moeglich ist auch, dass das Handy zu weit weg "
           "vom Pico war.")
    return konfig


# ----------------------------------------------------------------------
# Schritt 5: Raeume anlernen
# ----------------------------------------------------------------------

def raeume_anlernen(konfig: dict) -> dict:
    titel("Schritt 5 von 6: Raeume anlernen")

    bekannt = {str(v): k for k, v in (konfig.get("raeume") or {}).items()}
    beispiel = {"wohnzimmer": 1, "kueche": 2}
    if konfig.get("raeume") == beispiel:
        bekannt = {}                    # die Beispielwerte der Vorlage

    if bekannt:
        print("  Schon bekannt:")
        for nummer, name in sorted(bekannt.items(), key=lambda p: int(p[0])):
            print("    Nummer %-4s = %s" % (nummer, name))
        if not ja("Weitere anlernen?", False):
            return konfig

    print("\n  Die Raumnummer steht im Funkspruch. Du druckst in der App")
    print("  einen Raum, der Pico hoert mit, du tippst den Namen ein.")
    print("  Namen bitte klein und ohne Umlaute (z.B. 'kueche') - so")
    print("  heissen sie spaeter auch in Home Assistant.\n")

    mesh_key = bytes.fromhex(konfig["mesh_key"])
    try:
        with pico_draht.Draht() as draht:
            if not draht.programm_starten("bruecke.py"):
                klemmt("Das Mithoer-Programm startet nicht.")
                return konfig

            while True:
                print("\n  Horche - JETZT in der App EINEN Raum schalten ...")
                gefunden = set()
                for paket in horchen(draht):
                    befehl = funk_lesen.lies_befehl(paket, mesh_key)
                    if befehl and befehl["raum"] is not None:
                        gefunden.add(befehl["raum"])

                if not gefunden:
                    print("  Nichts gehoert.")
                    if not ja("Nochmal versuchen?", True):
                        break
                    continue

                for nummer in sorted(gefunden):
                    kennung = str(nummer)
                    if kennung in bekannt:
                        print("  Nummer %s ist schon \"%s\"."
                              % (kennung, bekannt[kennung]))
                        continue
                    name = frage("Nummer %s - wie heisst dieser Raum? "
                                 "(leer = ueberspringen)" % kennung)
                    if name:
                        bekannt[kennung] = name.lower()
                        konfig["raeume"] = {v: int(k)
                                            for k, v in bekannt.items()}
                        konfig_sichern(konfig)
                        print("  Gemerkt: %s = Nummer %s" % (name.lower(),
                                                             kennung))

                if not ja("Noch einen Raum anlernen?", True):
                    break
    except pico_draht.KeinPico as fehler:
        klemmt(str(fehler))

    konfig["raeume"] = {v: int(k) for k, v in bekannt.items()}
    konfig_sichern(konfig)
    return konfig


# ----------------------------------------------------------------------
# Schritt 6: Aufspielen und pruefen
# ----------------------------------------------------------------------

def aufspielen(konfig: dict, mpremote: list[str]) -> tuple[str, int] | None:
    titel("Schritt 6 von 6: Aufspielen und in Betrieb nehmen")

    anschluss = pico_draht.anschluss_finden()
    if not anschluss:
        klemmt("Kein Pico am USB.")
        return None

    print("  Kopiere %d Dateien ..." % len(DATEIEN))
    befehl = mpremote + ["connect", anschluss, "cp"] \
        + [str(PICO / d) for d in DATEIEN] + [":"]
    lauf = subprocess.run(befehl, capture_output=True, text=True, timeout=300)
    if lauf.returncode != 0:
        klemmt("Das Kopieren ist fehlgeschlagen.",
               (lauf.stdout + lauf.stderr)[-600:])
        return None
    print("  ok   %s" % ", ".join(DATEIEN))

    print("\n  Starte neu und warte auf die Startmeldung.")
    print("  (Die WLAN-Verbindung kann eine Weile dauern.)")
    try:
        import serial
        s = serial.Serial(anschluss, pico_draht.GESCHWINDIGKEIT, timeout=2)
    except Exception as fehler:
        klemmt("Anschluss nicht nutzbar: %s" % fehler)
        return None

    try:
        s.write(b"\x03\x03")
        time.sleep(0.3)
        s.reset_input_buffer()
        s.write(b"\x04")
        ende = time.time() + 90
        gesammelt = ""
        while time.time() < ende:
            gesammelt += s.read_all().decode("utf-8", "replace")
            fund = re.search(r"BEREIT WLAN-Bruecke [\d.]+ auf "
                             r"(\d+\.\d+\.\d+\.\d+):(\d+)", gesammelt)
            if fund:
                return fund.group(1), int(fund.group(2))
            if "FEHLER WLAN" in gesammelt:
                klemmt("Der Pico kommt nicht ins WLAN.",
                       "Meist stimmt der WLAN-Name oder das Passwort nicht. "
                       "Der Pico W kann ausserdem nur 2,4-GHz-Netze.")
                return None
            time.sleep(0.5)
    finally:
        s.close()

    klemmt("Die Bruecke hat sich nicht gemeldet.", gesammelt[-500:])
    return None


def abnehmen(adresse: str, token: str) -> bool:
    """Zum Schluss von aussen nachsehen, ob wirklich alles laeuft."""
    import urllib.request

    try:
        with urllib.request.urlopen(adresse + "/status", timeout=5) as antwort:
            status = json.loads(antwort.read().decode("utf-8"))
    except Exception as fehler:
        klemmt("Die Bruecke antwortet nicht im Netz: %s" % fehler)
        return False
    print("  ok   erreichbar: Fassung %s, %d Raeume"
          % (status.get("version"), len(status.get("raeume") or [])))

    raeume = status.get("raeume") or []
    if not raeume:
        print("  HINWEIS: Noch keine Raeume angelernt.")
        return False

    # Das Token pruefen, ohne im Haus Licht zu schalten: /pruef baut das
    # Paket und wirft es weg.
    anfrage = urllib.request.Request(
        adresse + "/pruef",
        data=json.dumps({"raum": raeume[0], "befehl": "an",
                         "sequenz": 1}).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Token": token},
        method="POST")
    try:
        with urllib.request.urlopen(anfrage, timeout=5) as antwort:
            ergebnis = json.loads(antwort.read().decode("utf-8"))
    except Exception as fehler:
        klemmt("Das Token wird nicht angenommen: %s" % fehler)
        return False
    if ergebnis.get("gefunkt") is not False:
        print("  HINWEIS: /pruef haette nicht funken duerfen.")
        return False
    print("  ok   Token stimmt (geprueft, ohne Licht zu schalten)")
    return True


# ----------------------------------------------------------------------

def main() -> int:
    print(__doc__)

    mpremote = werkzeuge_pruefen()
    if not mpremote:
        return 1
    if not geraet_pruefen():
        return 1

    konfig = konfig_laden()
    konfig = wlan_erfragen(konfig)
    konfig = mesh_key_erfragen(konfig)
    if konfig.get("mesh_key") in PLATZHALTER:
        print("\n  Ohne Mesh-Schluessel geht es nicht weiter.")
        print("  Starte den Assistenten spaeter einfach neu.")
        return 1
    konfig = raeume_anlernen(konfig)
    if not konfig.get("raeume"):
        print("\n  Ohne angelernte Raeume gibt es nichts zu schalten.")
        print("  Starte den Assistenten spaeter einfach neu.")
        return 1

    ergebnis = aufspielen(konfig, mpremote)
    if not ergebnis:
        return 1
    ip, port = ergebnis
    adresse = "http://%s:%d" % (ip, port)
    print("\n  ok   Bruecke laeuft auf %s" % adresse)

    if not abnehmen(adresse, konfig["token"]):
        return 1

    ZUGANG.write_text(json.dumps({"adresse": adresse,
                                  "token": konfig["token"]}, indent=2) + "\n",
                      encoding="utf-8")

    titel("Fertig")
    print("  Jetzt in Home Assistant:")
    print("    Einstellungen -> Geraete & Dienste -> Integration hinzufuegen")
    print("    -> \"BRMesh Bridge\"\n")
    print("    Adresse: %s" % ip)
    print("    Port:    %d" % port)
    print("    Token:   %s" % konfig["token"])
    print("\n  (steht auch in %s)" % ZUGANG.name)
    print("\n  Zwei Empfehlungen:")
    print("   - Dem Pico im Router eine feste IP geben. Sonst wandert die")
    print("     Adresse beim naechsten Neustart und Home Assistant sucht")
    print("     ins Leere.")
    print("   - Den Pico dorthin stecken, wo er die Lampen gut erreicht.")
    print("     Er braucht nur ein USB-Netzteil - keinen Rechner.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n\nAbgebrochen. Beim naechsten Start geht es weiter.")
        sys.exit(1)
