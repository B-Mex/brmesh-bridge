#!/usr/bin/env python3
"""Selbsttest der WLAN-Funkbruecke.

Zwei Teile:

1. **Reine Logik** - Bruecke, HTTP-Zerlegung, Wegewahl. Laeuft immer,
   ganz ohne Hardware, weil bruecke_wlan.py seinen Kern von der
   Hardware-Schale trennt. Gefunkt wird hier nie: der "Funker" ist ein
   Schreiber, der nur mitschreibt.

2. **Die echte Bruecke im WLAN** - nur wenn bruecke_wlan.json (Adresse
   und Token) eingerichtet ist. Kernstueck ist der Bytevergleich: Der
   Pico baut ueber /pruef ein Paket mit fester Sequenz, der Mac baut
   dasselbe Paket selbst - beide Hexfolgen muessen identisch sein.
   Damit ist belegt, dass MicroPython und Python dieselben Bytes
   rechnen, nicht nur "vermutlich dieselben Dateien laden".
   Ohne Einrichtung meldet der Teil ehrlich eine LUECKE.
"""
import json
import sys
import time
from pathlib import Path

HIER = Path(__file__).resolve().parent.parent / "pico"
sys.path.insert(0, str(HIER))

import bruecke_wlan as bw
import fastcon
import lampen_befehle as lb

# Ein FREI ERFUNDENER Schluessel. Der echte gehoert dem Besitzer
# der Lampen und hat in einem Test nichts verloren - die Pruefungen
# rechnen mit jedem Schluessel gleich.
MESH_KEY = "aabbccdd"

KONFIG = {
    "token": "prueftoken",
    "mesh_key": MESH_KEY,
    "raeume": {"esszimmer": 1, "kinderbett": 2, "flur": 3, "wohnzimmer": 4,
               "kinderzimmer": 5, "buero": 6, "schlafzimmer": 7, "kueche": 8},
    "farben": {"abendlicht": {"rot": 255, "gruen": 100, "blau": 0}},
}

# Festwert-Anker, am 23.08.2026 mit dem gepruefte(n) fastcon des Mac
# berechnet. Aendert sich irgendwo die Baukette, bricht es hier zuerst.
ANKER_FLUR_ROT_SEQ7 = ("02011a1bfff0ff6db64368931ddd027ea9a19940152d"
                       "47427e5eeea4123e51")
ANKER_FLUR_DISKO_SEQ9 = ("02011a1bfff0ff6db64368931ddd0c7e3b4eb0d4d594"
                         "43bf785eeea4122bb7")
ANKER_KUECHE_AUS_SEQ200 = ("02011a1bfff0ff6db64368931dddcd7eec7199401e9"
                           "147bd7e5eeea4129381")


class Schreiber:
    """Funker-Ersatz: schreibt mit, statt zu funken."""

    def __init__(self):
        self.gesendet = []          # Liste (paket_bytes, ms)
        self.gestoppt = 0

    def __call__(self, paket, ms):
        self.gesendet.append((bytes(paket), ms))

    def stopp(self):
        self.gestoppt += 1


def neue_bruecke(start_sequenz=1):
    schreiber = Schreiber()
    bruecke = bw.Bruecke(KONFIG, schreiber, schreiber.stopp,
                         start_sequenz=start_sequenz)
    return bruecke, schreiber


def post(bruecke, pfad, daten, token="prueftoken"):
    kopf = {"x-token": token} if token is not None else {}
    return bw.bearbeite_anfrage(bruecke, "POST", pfad, kopf,
                                json.dumps(daten).encode("utf-8"))


def main():
    fehler = 0

    def pruefe(bedingung, text, zusatz=""):
        nonlocal fehler
        if bedingung:
            print("  ok      %s" % text)
        else:
            print("  FEHLER  %s%s" % (text, "  [%s]" % zusatz if zusatz else ""))
            fehler += 1

    print("bruecke_wlan Selbsttest (reine Logik):")

    # --- HTTP-Zerlegung ---
    roh = (b"POST /licht?x=1 HTTP/1.1\r\nHost: egal\r\nX-Token: abc\r\n"
           b"Content-Length: 2\r\n\r\n{}")
    anfrage = bw.zerlege_anfrage(roh)
    pruefe(anfrage is not None, "eine vollstaendige Anfrage wird zerlegt")
    if anfrage:
        methode, pfad, kopf, rumpf = anfrage
        pruefe(methode == "POST" and pfad == "/licht",
               "Methode und Pfad stimmen (Query faellt weg)",
               "%s %s" % (methode, pfad))
        pruefe(kopf.get("x-token") == "abc",
               "Kopfzeilen werden kleingeschrieben abgelegt")
        pruefe(rumpf == b"{}", "der Rumpf bleibt unangetastet")
    pruefe(bw.zerlege_anfrage(b"\x00\xff kein http") is None,
           "Datenmuell ergibt None statt einer halben Anfrage")

    # --- Grundzustand und offene Pfade ---
    bruecke, schreiber = neue_bruecke()
    status, antwort = bw.bearbeite_anfrage(bruecke, "GET", "/", {}, b"")
    pruefe(status == 200, "GET / antwortet")
    status, antwort = bw.bearbeite_anfrage(bruecke, "GET", "/status", {}, b"")
    pruefe(status == 200 and antwort.get("version") == bw.VERSION,
           "GET /status nennt die Version")
    pruefe(sorted(KONFIG["raeume"]) == antwort.get("raeume"),
           "GET /status listet die angelernten Raeume")
    status, antwort = bw.bearbeite_anfrage(bruecke, "GET", "/zustand", {}, b"")
    pruefe(status == 200 and antwort == {},
           "GET /zustand ist anfangs leer")
    status, antwort = bw.bearbeite_anfrage(bruecke, "GET", "/raeume", {}, b"")
    pruefe(status == 200 and antwort.get("raeume") == bruecke.raeume,
           "GET /raeume nennt Namen UND Nummern",
           str(antwort)[:70])
    pruefe(antwort["raeume"].get("flur") == 3,
           "und die Nummern stimmen")

    status, _ = bw.bearbeite_anfrage(bruecke, "GET", "/gibtsnicht", {}, b"")
    pruefe(status == 404, "ein unbekannter Pfad ergibt 404")
    status, _ = bw.bearbeite_anfrage(bruecke, "PUT", "/licht", {}, b"")
    pruefe(status == 405, "andere Methoden als GET/POST werden abgewiesen")

    # --- Token ---
    status, _ = post(bruecke, "/licht", {"raum": "flur", "befehl": "an"},
                     token=None)
    pruefe(status == 401, "POST ohne Token wird abgewiesen")
    status, _ = post(bruecke, "/licht", {"raum": "flur", "befehl": "an"},
                     token="falsch")
    pruefe(status == 401, "POST mit falschem Token wird abgewiesen")
    pruefe(schreiber.gesendet == [],
           "bei abgewiesenem Token wird nichts gefunkt")

    # --- Festwert-Anker: dieselben Bytes wie der Mac ---
    bruecke, schreiber = neue_bruecke(start_sequenz=6)   # naechste ist 7
    status, antwort = post(bruecke, "/licht", {"raum": "flur", "befehl": "rot"})
    pruefe(status == 200 and antwort.get("ok"), "flur.rot wird angenommen")
    pruefe(antwort.get("sequenz") == 7, "die Sequenz zaehlt weiter (6 -> 7)",
           str(antwort.get("sequenz")))
    pruefe(antwort.get("paket") == ANKER_FLUR_ROT_SEQ7,
           "flur.rot trifft den Festwert-Anker Byte fuer Byte",
           antwort.get("paket", ""))
    pruefe(len(schreiber.gesendet) == 1
           and schreiber.gesendet[0][0].hex() == ANKER_FLUR_ROT_SEQ7,
           "genau dieses Paket wurde dem Funker uebergeben")
    pruefe(schreiber.gesendet[0][1] == bw.STANDARD_SENDE_MS,
           "ohne Angabe gilt die Standard-Sendedauer")

    bruecke, schreiber = neue_bruecke(start_sequenz=8)   # naechste ist 9
    status, antwort = post(bruecke, "/licht",
                           {"raum": "flur", "befehl": "disko"})
    pruefe(status == 200 and antwort.get("art") == "disko",
           "disko wird als Effekt erkannt")
    pruefe(antwort.get("paket") == ANKER_FLUR_DISKO_SEQ9,
           "flur.disko trifft den Effekt-Anker (Raum in der ADRESSE)",
           antwort.get("paket", ""))

    bruecke, schreiber = neue_bruecke(start_sequenz=199)  # naechste ist 200
    status, antwort = post(bruecke, "/licht",
                           {"argument": "kueche.aus"})
    pruefe(status == 200 and antwort.get("raum") == "kueche",
           "die argument-Schreibweise der Zentrale wird verstanden")
    pruefe(antwort.get("paket") == ANKER_KUECHE_AUS_SEQ200,
           "kueche.aus trifft den dritten Anker", antwort.get("paket", ""))

    # --- Die teuren Fallen, am fertigen Paket gegengerechnet ---
    bruecke, schreiber = neue_bruecke(start_sequenz=41)
    status, antwort = post(bruecke, "/licht",
                           {"raum": "flur", "befehl": "hell.40"})
    erwartet = fastcon.baue_paket(
        bytes.fromhex(MESH_KEY), lb.GRUPPE,
        lb.fuer_raum(3, lb.helligkeit(max(1, lb.prozent(40)))),
        42, art=3)
    pruefe(status == 200 and antwort.get("paket") == erwartet.hex(),
           "hell.40 wird OHNE An-Bit gebaut (sonst wirft die Lampe den Wert weg)",
           antwort.get("paket", ""))
    status, antwort = post(bruecke, "/licht",
                           {"raum": "flur", "befehl": "255.255.255"})
    pruefe(status == 200 and antwort.get("art") == "weiss",
           "255.255.255 nimmt den Weisskanal, nicht RGB")
    status, antwort = post(bruecke, "/licht",
                           {"raum": "flur", "befehl": "abendlicht"})
    pruefe(status == 200 and antwort.get("art") == "farbe",
           "eigene Farben aus der Konfiguration werden gefunden")

    # --- Raum- und Befehlsgrenzen ---
    bruecke, schreiber = neue_bruecke()
    status, antwort = post(bruecke, "/licht",
                           {"raum": "3", "befehl": "an"})
    pruefe(status == 200 and antwort.get("raum") == "flur",
           "eine angelernte Raumnummer wird auf den Namen aufgeloest")

    # Ab hier nur noch Abweisungen - mit frischer Bruecke, damit die
    # Gegenprobe "nichts gefunkt" wirklich nichts heisst.
    bruecke, schreiber = neue_bruecke()
    status, _ = post(bruecke, "/licht", {"raum": "9", "befehl": "an"})
    pruefe(status == 400, "eine nicht angelernte Nummer wird abgewiesen")
    status, _ = post(bruecke, "/licht", {"raum": "keller", "befehl": "an"})
    pruefe(status == 400, "ein unbekannter Raum wird abgewiesen")
    status, _ = post(bruecke, "/licht", {"raum": "flur", "befehl": "quatsch"})
    pruefe(status == 400, "ein unbekannter Befehl wird abgewiesen")
    status, _ = post(bruecke, "/licht", {"raum": "flur",
                                         "befehl": "a" * 100})
    pruefe(status == 400, "ein ueberlanger Befehl wird abgewiesen")
    status, _ = post(bruecke, "/licht", {"raum": "flur"})
    pruefe(status == 400, "ohne Befehl gibt es einen Fehler, keinen Absturz")
    status, _ = bw.bearbeite_anfrage(bruecke, "POST", "/licht",
                                     {"x-token": "prueftoken"}, b"kein json")
    pruefe(status == 400, "ein Rumpf ohne JSON wird abgewiesen")
    pruefe(schreiber.gesendet == [],
           "bei alledem wurde kein einziges Paket gefunkt")

    # --- Sendedauer ---
    status, _ = post(bruecke, "/licht",
                     {"raum": "flur", "befehl": "an", "ms": 50})
    pruefe(status == 400, "eine zu kurze Sendedauer wird abgewiesen")
    status, _ = post(bruecke, "/licht",
                     {"raum": "flur", "befehl": "an", "ms": 99999})
    pruefe(status == 400, "eine zu lange Sendedauer wird abgewiesen")
    status, antwort = post(bruecke, "/licht",
                           {"raum": "flur", "befehl": "an", "ms": 1000})
    pruefe(status == 200 and schreiber.gesendet[-1][1] == 1000,
           "eine eigene Sendedauer kommt beim Funker an")

    # --- Sequenz: nie 0, Umbruch 255 -> 1 ---
    bruecke, schreiber = neue_bruecke(start_sequenz=255)
    status, antwort = post(bruecke, "/licht", {"raum": "flur", "befehl": "an"})
    pruefe(antwort.get("sequenz") == 1,
           "nach 255 kommt 1, nie 0 (0 hiesse: die Lampe raet)",
           str(antwort.get("sequenz")))
    folgen = []
    for _ in range(300):
        _, a = post(bruecke, "/licht", {"raum": "flur", "befehl": "an"})
        folgen.append(a.get("sequenz"))
    pruefe(0 not in folgen and min(folgen) >= 1 and max(folgen) <= 255,
           "300 Sendungen bleiben im Band 1..255")
    pruefe(all(a != b for a, b in zip(folgen, folgen[1:])),
           "keine zwei aufeinanderfolgenden Sendungen teilen die Sequenz")

    # --- /pruef baut, funkt aber nie ---
    bruecke, schreiber = neue_bruecke(start_sequenz=50)
    status, antwort = post(bruecke, "/pruef",
                           {"raum": "flur", "befehl": "rot", "sequenz": 7})
    pruefe(status == 200 and antwort.get("paket") == ANKER_FLUR_ROT_SEQ7,
           "/pruef mit fester Sequenz trifft den Anker",
           antwort.get("paket", ""))
    pruefe(antwort.get("gefunkt") is False and schreiber.gesendet == [],
           "/pruef funkt nicht - kein Paket beim Funker")
    pruefe(bruecke.sequenz == 50,
           "/pruef verstellt die laufende Sequenz nicht", str(bruecke.sequenz))
    status, _ = post(bruecke, "/pruef",
                     {"raum": "flur", "befehl": "rot", "sequenz": 0})
    pruefe(status == 400, "/pruef mit Sequenz 0 wird abgewiesen")

    # --- /stopp und /zustand ---
    bruecke, schreiber = neue_bruecke()
    status, _ = post(bruecke, "/stopp", {})
    pruefe(status == 200 and schreiber.gestoppt == 1,
           "/stopp erreicht den Funker")
    post(bruecke, "/licht", {"raum": "flur", "befehl": "rot"})
    post(bruecke, "/licht", {"raum": "kueche", "befehl": "aus"})
    status, antwort = bw.bearbeite_anfrage(bruecke, "GET", "/zustand", {}, b"")
    pruefe(antwort.get("flur", {}).get("befehl") == "rot"
           and antwort.get("kueche", {}).get("art") == "aus",
           "/zustand merkt sich den letzten Befehl je Raum")
    pruefe(isinstance(antwort.get("flur", {}).get("vor_s"), int),
           "das Alter des Eintrags steht in Sekunden dabei")

    # --- Lauschen: der Weg zum Anlernen ohne Kabel ---
    # Der Lauscher wird hier durch einen Zettelkasten ersetzt: Er gibt
    # zurueck, was ein echter Funkempfaenger gehoert haette. Damit ist
    # der ganze Weg pruefbar, ohne dass jemand in der App drueckt.
    import fastcon as _fc
    import lampen_befehle as _lb

    def funk(pakete):
        return lambda dauer_ms, deckel=40: list(pakete)[:deckel]

    def raumpaket(nummer, seq=99):
        return _fc.baue_paket(bytes.fromhex(MESH_KEY), _lb.GRUPPE,
                              _lb.fuer_raum(nummer, _lb.schalten(True, 0)),
                              seq, art=3)

    schreiber = Schreiber()
    # Ein bekannter Raum (flur=3) und ein noch unbekannter (11).
    bruecke = bw.Bruecke(KONFIG, schreiber, schreiber.stopp,
                         lauscher=funk([raumpaket(3), raumpaket(11, 100)]))
    status, antwort = post(bruecke, "/lauschen", {"ms": 3000})
    pruefe(status == 200 and antwort.get("ok"), "/lauschen antwortet")
    pruefe(antwort.get("raeume") == [3, 11],
           "beide Raumnummern werden aus dem Funk gelesen",
           str(antwort.get("raeume")))
    pruefe(antwort.get("bekannt") == {"3": "flur"},
           "der schon benannte Raum wird als bekannt gemeldet",
           str(antwort.get("bekannt")))
    pruefe("mesh_key" not in antwort,
           "bei passendem Schluessel wird keiner gemeldet")
    pruefe(schreiber.gesendet == [], "/lauschen funkt nichts")

    # Einzelne Lampen (ohne Raumkopf) gehoeren nicht in die Raumliste -
    # wer sie dort einsortiert, lernt eine Farbe als Zimmer an.
    einzeln = _fc.baue_paket(bytes.fromhex(MESH_KEY), 7,
                             _lb.farbe(255, 0, 0), 42)
    bruecke = bw.Bruecke(KONFIG, Schreiber(), lambda: None,
                         lauscher=funk([einzeln]))
    status, antwort = post(bruecke, "/lauschen", {"ms": 3000})
    pruefe(antwort.get("raeume") == [] and antwort.get("lampen") == [7],
           "eine Einzellampe landet bei den Lampen, nicht bei den Raeumen",
           str(antwort))

    # Der Zeitstempel-Rundruf der App geht an Adresse 0 und ist KEINE
    # Lampe. Am 23.08.2026 beim ersten echten Lauschversuch aufgetaucht.
    zeitstempel = _fc.baue_paket(bytes.fromhex(MESH_KEY), 0,
                                 bytes([0x1A, 0x08, 0x16, 0x06]), 12)
    bruecke = bw.Bruecke(KONFIG, Schreiber(), lambda: None,
                         lauscher=funk([zeitstempel]))
    status, antwort = post(bruecke, "/lauschen", {"ms": 3000})
    pruefe(antwort.get("lampen") == [] and antwort.get("raeume") == [],
           "der Zeitstempel-Rundruf an Adresse 0 wird nicht als Lampe angeboten",
           str(antwort))

    # Der Kniff fuer die Ersteinrichtung: Passt der eigene Schluessel
    # nicht, wird der richtige aus dem Funk zurueckgerechnet.
    # Ein anderer Schluessel als der der Bruecke - er darf zu den
    # gehoerten Paketen NICHT passen.
    fremd = dict(KONFIG, mesh_key="11223344")
    bruecke = bw.Bruecke(fremd, Schreiber(), lambda: None,
                         lauscher=funk([raumpaket(3)]))
    status, antwort = post(bruecke, "/lauschen", {"ms": 3000})
    pruefe(antwort.get("gedeutet") == 0,
           "mit falschem Schluessel wird nichts gedeutet")
    pruefe(antwort.get("mesh_key") == MESH_KEY,
           "und der richtige Schluessel wird aus dem Funk zurueckgerechnet",
           str(antwort.get("mesh_key")))
    pruefe(antwort.get("raeume") == [],
           "dabei wird KEINE Raumnummer erfunden")

    # Fremder Funk darf nichts erfinden.
    apple = bytes.fromhex("02011a0dff4c001608002941ed036d6f30")
    bruecke = bw.Bruecke(KONFIG, Schreiber(), lambda: None,
                         lauscher=funk([apple]))
    status, antwort = post(bruecke, "/lauschen", {"ms": 3000})
    pruefe(antwort.get("raeume") == [] and "mesh_key" not in antwort,
           "aus fremdem Funk wird weder Raum noch Schluessel behauptet",
           str(antwort))

    # Nichts gehoert ist kein Fehler, sondern eine Auskunft.
    bruecke = bw.Bruecke(KONFIG, Schreiber(), lambda: None, lauscher=funk([]))
    status, antwort = post(bruecke, "/lauschen", {"ms": 3000})
    pruefe(status == 200 and antwort.get("pakete") == 0,
           "eine leere Runde ist kein Fehler")

    # Grenzen und Token
    bruecke = bw.Bruecke(KONFIG, Schreiber(), lambda: None,
                         lauscher=funk([raumpaket(3)]))
    for dauer in (100, 999999):
        status, _ = post(bruecke, "/lauschen", {"ms": dauer})
        pruefe(status == 400, "unsinnige Lauschdauer %s wird abgewiesen" % dauer)
    status, _ = post(bruecke, "/lauschen", {"ms": 3000}, token=None)
    pruefe(status == 401, "/lauschen ohne Token wird abgewiesen")

    # Eine Bruecke ohne Empfaenger sagt das ehrlich, statt abzustuerzen.
    bruecke = bw.Bruecke(KONFIG, Schreiber(), lambda: None)
    status, antwort = post(bruecke, "/lauschen", {"ms": 3000})
    pruefe(status == 400 and "nicht zuhoeren" in str(antwort),
           "ohne Empfaenger antwortet /lauschen ehrlich", str(antwort))

    # --- Raeume merken: der Schritt nach dem Lauschen ---
    # Geschrieben wird in eine Wegwerfdatei, nie in die echte
    # Konfiguration - ein Selbsttest, der Nutzdaten anfasst, ist
    # schlimmer als keiner.
    import os as _os
    import tempfile as _tf

    def bruecke_mit_datei():
        ordner = _tf.mkdtemp()
        pfad = _os.path.join(ordner, "bruecke_konfig.json")
        with open(pfad, "w") as f:
            json.dump(dict(KONFIG), f)
        alt_datei = bw.KONFIG_DATEI
        bw.KONFIG_DATEI = pfad
        b = bw.Bruecke(KONFIG, Schreiber(), lambda: None)
        return b, pfad, alt_datei

    bruecke, pfad, alt_datei = bruecke_mit_datei()
    try:
        status, antwort = post(bruecke, "/raum",
                               {"name": "waschkueche", "nummer": 11})
        pruefe(status == 200 and antwort.get("gemerkt") == "waschkueche",
               "ein neuer Raum wird gemerkt", str(antwort)[:90])
        pruefe(bruecke.raeume.get("waschkueche") == 11,
               "und steht sofort in der Raumliste")

        # Wirklich auf Platte? Sonst ist er nach dem Stromausfall weg.
        with open(pfad) as f:
            gespeichert = json.load(f)
        pruefe(gespeichert["raeume"].get("waschkueche") == 11,
               "und wurde in die Konfigurationsdatei geschrieben",
               str(gespeichert["raeume"])[:80])
        pruefe(gespeichert.get("token") == KONFIG["token"],
               "der Rest der Konfiguration bleibt unangetastet")

        # Der frisch gemerkte Raum muss auch schaltbar sein.
        status, antwort = post(bruecke, "/licht",
                               {"raum": "waschkueche", "befehl": "an"})
        pruefe(status == 200, "der neue Raum laesst sich sofort schalten")

        # Namensregeln - der Name muss die Argumentpruefung ueberleben.
        for schlecht, warum in ((". ", "Punkt und Leerzeichen"),
                                ("mit punkt.drin", "Punkt trennt Raum und Befehl"),
                                ("Übermut", "Umlaut"),
                                ("a" * 40, "zu lang"),
                                ("", "leer")):
            status, _ = post(bruecke, "/raum", {"name": schlecht, "nummer": 12})
            pruefe(status == 400, "abgewiesen: %s" % warum)

        # Nummern
        for schlecht in (0, 256, "abc", None):
            status, _ = post(bruecke, "/raum",
                             {"name": "keller", "nummer": schlecht})
            pruefe(status == 400, "unsinnige Nummer %r wird abgewiesen" % schlecht)

        # Eine belegte Nummer zweimal zu vergeben waere eine Falle:
        # Zwei Namen zeigten auf dasselbe Zimmer.
        status, antwort = post(bruecke, "/raum",
                               {"name": "zweitname", "nummer": 11})
        pruefe(status == 400 and "waschkueche" in str(antwort),
               "eine schon vergebene Nummer wird abgewiesen", str(antwort)[:90])

        # Denselben Raum umnummerieren darf man aber.
        status, _ = post(bruecke, "/raum", {"name": "waschkueche", "nummer": 12})
        pruefe(status == 200 and bruecke.raeume["waschkueche"] == 12,
               "denselben Raum umnummerieren geht")

        # Vergessen
        status, antwort = post(bruecke, "/raum",
                               {"name": "waschkueche", "entfernen": True})
        pruefe(status == 200 and "waschkueche" not in bruecke.raeume,
               "ein Raum laesst sich wieder vergessen")
        with open(pfad) as f:
            pruefe("waschkueche" not in json.load(f)["raeume"],
                   "und ist auch aus der Datei verschwunden")
        status, _ = post(bruecke, "/raum",
                         {"name": "gibtsnicht", "entfernen": True})
        pruefe(status == 400, "einen unbekannten Raum vergessen ergibt einen Fehler")

        status, _ = post(bruecke, "/raum", {"name": "keller", "nummer": 9},
                         token=None)
        pruefe(status == 401, "/raum ohne Token wird abgewiesen")
    finally:
        bw.KONFIG_DATEI = alt_datei

    # --- Konfiguration ohne Token oder Raeume startet nicht ---
    for kaputt, name in ((dict(KONFIG, token=""), "Token"),
                         (dict(KONFIG, raeume={}), "Raeume")):
        try:
            bw.Bruecke(kaputt, Schreiber(), lambda: None)
            pruefe(False, "Konfiguration ohne %s wird abgelehnt" % name)
        except ValueError:
            pruefe(True, "Konfiguration ohne %s wird abgelehnt" % name)

    # --- Teil 2: die echte Bruecke im WLAN ---
    #
    # `--nur-logik` ueberspringt diesen Teil. Das ist kein Schlupfloch,
    # sondern noetig: Das Ausrollwerkzeug prueft VOR dem Aufspielen, und
    # dort laeuft naturgemaess noch die alte Fassung. Ohne diesen Schalter
    # verhinderte die Versionspruefung genau das Update, das sie
    # einfordert - eine Falle, die am 23.08.2026 zugeschlagen hat. Nach
    # dem Aufspielen laeuft der volle Test.
    if "--nur-logik" in sys.argv[1:]:
        print("  (--nur-logik: echte Bruecke bewusst nicht geprueft)")
        if fehler:
            print("\n%d Fehler." % fehler)
        return fehler

    einrichtung = HIER.parent / "bruecke_zugang.json"
    if not einrichtung.is_file():
        print("  LUECKE  bruecke_zugang.json fehlt - echte Bruecke ungeprueft "
              "(nur Logik)")
    else:
        import urllib.request
        try:
            ziel = json.loads(einrichtung.read_text(encoding="utf-8"))
            adresse = ziel["adresse"].rstrip("/")
            with urllib.request.urlopen(adresse + "/status",
                                        timeout=4) as antwort_roh:
                status_echt = json.loads(antwort_roh.read().decode("utf-8"))
            pruefe(status_echt.get("ok") is True,
                   "die echte Bruecke antwortet auf /status")
            pruefe(status_echt.get("version") == bw.VERSION,
                   "die Bruecke faehrt dieselbe Version wie dieser Ordner",
                   str(status_echt.get("version")))

            # Der Kern: MicroPython gegen Python, Byte fuer Byte.
            anfrage = urllib.request.Request(
                adresse + "/pruef",
                data=json.dumps({"raum": "flur", "befehl": "rot",
                                 "sequenz": 7}).encode("utf-8"),
                headers={"Content-Type": "application/json",
                         "X-Token": ziel["token"]},
                method="POST")
            with urllib.request.urlopen(anfrage, timeout=4) as antwort_roh:
                gebaut = json.loads(antwort_roh.read().decode("utf-8"))
            pruefe(gebaut.get("paket") == ANKER_FLUR_ROT_SEQ7,
                   "der Pico baut EXAKT dieselben Bytes wie der Mac",
                   gebaut.get("paket", ""))
            pruefe(gebaut.get("gefunkt") is False,
                   "/pruef auf der echten Bruecke funkt nicht")
        except Exception as netzfehler:
            print("  LUECKE  echte Bruecke nicht erreichbar: %s" % netzfehler)

    if fehler:
        print("\n%d Fehler." % fehler)
    return fehler


if __name__ == "__main__":
    sys.exit(main())
