"""WLAN-Funkbruecke auf dem Raspberry Pi Pico W - die eigenstaendige Bruecke.

Der Umbau vom 23.08.2026: Vorher hing der Pico am USB des Mac, und wer
eine Lampe schalten wollte, brauchte den Mac als Zwischenstation - auch
Home Assistant. Jetzt haengt der Pico an einem beliebigen USB-Netzteil,
verbindet sich selbst mit dem Haus-WLAN und nimmt Befehle als HTTP an.
Home Assistant und Tim sind damit gleichrangige Anrufer; keiner braucht
den anderen. Faellt einer aus, schaltet der andere weiter.

Das Lampenprotokoll traegt die Bruecke selbst - mit DENSELBEN Dateien
wie auf dem Mac, nicht mit einer portierten Kopie:

    fastcon.py         die Verpackung (Verschluesselung, Whitening, CRC)
    lampen_befehle.py  die Nutzlasten (BRG-Reihenfolge, An-Bit, 0-127)
    lampen_deutung.py  Worte -> Nutzlast ("rot", "hell.40", "disko")

Schnittstelle (JSON rein, JSON raus; Token im Kopf X-Token):

    GET  /            wer bin ich (ohne Token)
    GET  /status      Version, WLAN, Sequenz, Speicher (ohne Token)
    GET  /zustand     zuletzt gesendeter Befehl je Raum (ohne Token)
    GET  /raeume      Raumname -> Nummer, vollstaendig (ohne Token).
                      Die Bruecke ist die Heimat dieser Liste: Wer sie
                      ausrollt, muss sie vorher HIER holen, sonst gehen
                      ueber Home Assistant angelernte Raeume verloren.
    POST /licht       {"raum": "flur", "befehl": "rot"}          [Token]
                      auch: {"argument": "flur.rot"} , "ms": 2500
    POST /stopp       Rundruf sofort beenden                     [Token]
    POST /pruef       wie /licht, aber NUR bauen, nicht funken -
                      mit fester "sequenz" fuer den Bytevergleich [Token]
    POST /lauschen    hoert dem Funk zu und meldet, welche RAEUME und
                      Lampen angesprochen wurden - zum Anlernen ohne
                      USB-Kabel. Ohne bekannten Mesh-Schluessel meldet
                      sie stattdessen den gefundenen Schluessel.  [Token]
    POST /raum        einen gehoerten Raum benennen und dauerhaft
                      merken: {"name": "waschkueche", "nummer": 11}.
                      Mit {"entfernen": true} wieder vergessen. [Token]

Zwei Grenzen, mit Absicht:

  - **Rohes Hex nimmt die Bruecke nicht an.** Gefunkt wird nur, was
    lampen_deutung aus benannten Raeumen und Befehlen baut - dieselbe
    Linie wie in der Zentrale auf dem Mac. /pruef baut zwar Pakete,
    funkt aber nie.
  - **Nur angelernte Raeume.** Auch eine Raumnummer muss in der
    Raumliste der Konfiguration stehen, sonst wird abgelehnt.

Die Sequenznummer verwaltet die Bruecke selbst (1-255, nie 0, nie
zweimal hintereinander gleich - die Lampen haben Wiederholungsschutz).
Damit koennen Mac und Home Assistant durcheinander senden, ohne sich
die Nummern zu zerschiessen.

Der Kern (Bruecke, zerlege_anfrage, bearbeite_anfrage) ist reine
Rechnung und laeuft auch unter normalem Python - so prueft ihn
bruecke_wlan_test.py auf dem Mac, bevor irgendetwas gefunkt wird.
Nur start() braucht den Pico.
"""

import binascii
import json
import sys
import time

import fastcon
import lampen_befehle as lb
import lampen_deutung
import lampen_lesen

VERSION = "2.6"
STANDARD_PORT = 8760
STANDARD_SENDE_MS = 2500
SENDE_GRENZE_MS = 30000      # laenger als 30 s wird nicht gefunkt
MAX_ANFRAGE_BYTES = 4096     # HTTP-Anfragen sind hier winzig; Deckel gegen Unsinn
MAX_BEFEHL_ZEICHEN = 64
LAUSCH_GRENZE_MS = 25000     # laenger haelt kein Mensch den Knopf gedrueckt
MAX_FUNDE = 40               # Deckel gegen volle Wohnungen und wenig RAM
MAX_RAEUME = 32              # mehr Zimmer hat kein Haus, das so funkt

# Wie lange ein Rundruf MINDESTENS in der Luft sein muss, bevor der
# naechste ihn ersetzen darf. Der Funkchip kann nur EINEN Rundruf
# gleichzeitig senden - ein neuer loescht den alten sofort.
#
# Ohne diese Sperre gehen Sammelbefehle verloren: Schaltet jemand acht
# Raeume "auf einmal" (Home Assistant ruft die Lampen gleichzeitig auf),
# ueberholen sich die Pakete, und nur die letzten kommen an. Die alten
# Skripte hatten deshalb 250 ms Pause zwischen den Raeumen fest
# eingebaut - besser, die Bruecke sorgt selbst dafuer, dann muss es
# kein Aufrufer wissen.
MINDEST_SENDEZEIT_MS = 220
KONFIG_DATEI = "bruecke_konfig.json"

# Was als Raumname durchgeht. Bewusst eng: Der Name laeuft als Text
# ueber die Leitung, und manche Absender lassen dort nur
# [A-Za-z0-9_.-] durch. Ein Punkt ist hier zusaetzlich verboten - der
# trennt Raum und Befehl ("flur.rot"), ein Raum mit Punkt im Namen
# waere nie ansprechbar.
ERLAUBTE_NAMENSZEICHEN = "abcdefghijklmnopqrstuvwxyz0123456789_-"
MAX_NAMENSLAENGE = 32

# Nur start() braucht diese Module. Auf dem Mac fehlen sie - dann ist
# eben nur der reine Kern nutzbar, und genau der wird dort getestet.
try:
    import bluetooth
    import machine
    import network
    AUF_PICO = True
except ImportError:
    AUF_PICO = False


# ----------------------------------------------------------------------
# Reiner Kern - laeuft auf Pico UND Mac
# ----------------------------------------------------------------------

class Bruecke:
    """Zustand und Regeln der Bruecke, ohne Funk und ohne Netz.

    funker(paket, ms) und stopper() kommen von aussen: auf dem Pico
    funken sie wirklich, im Test schreiben sie nur mit.
    """

    def __init__(self, konfig, funker, stopper, start_sequenz=1,
                 lauscher=None):
        self.token = konfig.get("token") or ""
        self.mesh_key = bytes.fromhex(konfig["mesh_key"])
        self.raeume = {}
        for name, nummer in konfig.get("raeume", {}).items():
            self.raeume[name.lower()] = int(nummer)
        self.farben = konfig.get("farben", {})
        self.funker = funker
        self.stopper = stopper
        # Zuhoeren ist optional: Im Test gibt es keinen Funk, dann
        # bleibt lauscher None und /lauschen antwortet ehrlich.
        self.lauscher = lauscher
        self.sequenz = max(1, min(255, int(start_sequenz)))
        self.zustand = {}            # raumname -> {"befehl", "art", "zeit"}
        self.gesendet = 0
        self.start_zeit = time.time()
        if not self.token:
            raise ValueError("Konfiguration ohne Token - so startet die Bruecke nicht")
        if not self.raeume:
            raise ValueError("Konfiguration ohne Raeume - nichts anzusprechen")

    def naechste_sequenz(self):
        """1..255, nie 0 - und nie zweimal hintereinander dieselbe.

        Ein Zaehler statt Zufall: Bei Zufall traefe jede 255. Sendung
        die Nummer der vorigen, und die Lampe wuerfe sie stumm weg
        (Wiederholungsschutz). Der Zaehler kann das nicht.
        """
        self.sequenz = self.sequenz % 255 + 1
        return self.sequenz

    def raum_aufloesen(self, wert):
        """Name oder Nummer -> (nummer, name), oder None.

        Auch Nummern muessen zu einem angelernten Raum gehoeren - die
        Bruecke funkt nur an Raeume, die der Besitzer selbst angelernt hat.
        """
        text = str(wert).strip().lower()
        if text in self.raeume:
            return self.raeume[text], text
        try:
            nummer = int(text)
        except ValueError:
            return None
        for name, bekannt in self.raeume.items():
            if bekannt == nummer:
                return nummer, name
        return None

    def paket_bauen(self, raum_nummer, art, daten, sequenz):
        """Genau die zwei Bauweisen, die auch lampen_steuern.senden kennt.

        - Raumbefehle (Art 3): Adresse ist die Mesh-Gruppe 42, der Raum
          steckt im Raumkopf der Nutzlast.
        - Effekte (Art 12): der Raum IST die Adresse, kein Raumkopf.
        """
        if art == "disko":
            return fastcon.baue_paket(self.mesh_key, raum_nummer, daten,
                                      sequenz, art=lb.EFFEKT_ART)
        return fastcon.baue_paket(self.mesh_key, lb.GRUPPE,
                                  lb.fuer_raum(raum_nummer, daten),
                                  sequenz, art=3)

    def raum_merken(self, name, nummer, entfernen=False):
        """Einen Raum benennen und dauerhaft speichern - oder vergessen.

        Rueckgabe: (True, dict) oder (False, fehlertext).

        Geschrieben wird in die Konfigurationsdatei auf dem Pico, damit
        es einen Neustart ueberlebt. Erst daneben, dann umbenennen: Geht
        waehrenddessen der Strom aus, bleibt die alte Datei heil. Eine
        halb geschriebene Konfiguration waere schlimmer als eine alte -
        die Bruecke startet damit gar nicht mehr.
        """
        name = str(name).strip().lower()
        if not name or len(name) > MAX_NAMENSLAENGE:
            return False, "Name fehlt oder ist laenger als %d Zeichen" % MAX_NAMENSLAENGE
        for zeichen in name:
            if zeichen not in ERLAUBTE_NAMENSZEICHEN:
                return False, ("Name darf nur a-z, 0-9, _ und - enthalten "
                               "(nicht: %r)" % zeichen)

        if entfernen:
            if name not in self.raeume:
                return False, "Raum \"%s\" ist nicht bekannt" % name
            gemerkt = dict(self.raeume)
            del gemerkt[name]
        else:
            try:
                nummer = int(nummer)
            except (TypeError, ValueError):
                return False, "nummer muss eine Zahl sein"
            if not 1 <= nummer <= 255:
                return False, "nummer muss zwischen 1 und 255 liegen"
            if name not in self.raeume and len(self.raeume) >= MAX_RAEUME:
                return False, "Es sind schon %d Raeume angelernt" % MAX_RAEUME
            # Eine Nummer, die schon einen anderen Namen traegt, waere
            # eine Falle: Beide Namen zeigten auf dasselbe Zimmer, und
            # eines der beiden liesse sich nie wieder gezielt schalten.
            for vorhanden, hat_nummer in self.raeume.items():
                if hat_nummer == nummer and vorhanden != name:
                    return False, ("Nummer %d gehoert schon zu \"%s\" - "
                                   "erst dort entfernen" % (nummer, vorhanden))
            gemerkt = dict(self.raeume)
            gemerkt[name] = nummer

        if not self._konfig_schreiben(gemerkt):
            return False, "Konnte die Konfiguration nicht schreiben"

        self.raeume = gemerkt
        if entfernen:
            self.zustand.pop(name, None)
        return True, {"ok": True, "raeume": self.raeume,
                      "gemerkt": None if entfernen else name,
                      "vergessen": name if entfernen else None}

    def _konfig_schreiben(self, raeume):
        """Die Raumliste in die Konfigurationsdatei uebernehmen."""
        try:
            with open(KONFIG_DATEI) as datei:
                konfig = json.load(datei)
            konfig["raeume"] = raeume
            with open(KONFIG_DATEI + ".neu", "w") as datei:
                json.dump(konfig, datei)
            try:
                import os
                os.remove(KONFIG_DATEI)
            except Exception:
                pass
            import os
            os.rename(KONFIG_DATEI + ".neu", KONFIG_DATEI)
            return True
        except Exception as fehler:
            print("FEHLER Konfiguration schreiben: %s" % fehler)
            return False

    def lauschen(self, dauer_ms):
        """Zuhoeren und melden, wer angesprochen wurde.

        Rueckgabe-dict:
            raeume        gefundene Raumnummern (die zum Anlernen)
            lampen        Nummern einzeln angesprochener Lampen
            bekannt       Raumnummern, die schon einen Namen haben
            pakete        wie viele Lampenpakete ueberhaupt gehoert wurden
            mesh_key      NUR wenn der eigene Schluessel nicht passt:
                          der aus dem Funk zurueckgerechnete

        Der letzte Punkt ist der Kniff fuer die Ersteinrichtung: Wer die
        Bruecke ohne Schluessel startet, bekommt ihn hier geliefert -
        ohne Android, ohne adb, ohne Kabel.
        """
        pakete = self.lauscher(dauer_ms, MAX_FUNDE)

        raeume = []
        lampen = []
        gedeutet = 0
        for paket in pakete:
            befehl = lampen_lesen.lies_befehl(paket, self.mesh_key)
            if befehl is None:
                continue
            gedeutet += 1
            if befehl["raum"] is not None:
                if befehl["raum"] not in raeume:
                    raeume.append(befehl["raum"])
            elif befehl["lampe"] == 0:
                # Adresse 0 ist keine Lampe: Dort funkt die
                # Hersteller-App regelmaessig die Uhrzeit an alle. Am
                # 23.08.2026 beim ersten Lauschversuch aufgetaucht -
                # wer das anbietet, laesst Leute eine "Lampe 0"
                # anlernen, die es nicht gibt.
                pass
            elif befehl["lampe"] not in lampen:
                lampen.append(befehl["lampe"])

        antwort = {
            "ok": True,
            "pakete": len(pakete),
            "gedeutet": gedeutet,
            "raeume": sorted(raeume),
            "lampen": sorted(lampen),
            "bekannt": {str(n): name for name, n in self.raeume.items()
                        if n in raeume},
        }

        # Kein einziges Paket liess sich deuten, obwohl welche kamen?
        # Dann passt der Schluessel nicht - und genau den koennen wir
        # aus dem Funk zurueckrechnen.
        if pakete and gedeutet == 0:
            fremder = lampen_lesen.mesh_key_finden(pakete)
            if fremder:
                antwort["mesh_key"] = binascii.hexlify(fremder).decode()
                antwort["hinweis"] = ("Der Mesh-Schluessel dieser Bruecke "
                                      "passt nicht zu den gehoerten Lampen.")
        return antwort

    def ausfuehren(self, raum_wert, befehl_text, ms, nur_bauen=False,
                   sequenz=None):
        """Einen benannten Befehl deuten, bauen und (ausser bei /pruef) funken.

        Rueckgabe: (True, ergebnis_dict) oder (False, fehlertext).
        """
        aufgeloest = self.raum_aufloesen(raum_wert)
        if aufgeloest is None:
            return False, "Raum \"%s\" ist nicht angelernt" % raum_wert
        raum_nummer, raum_name = aufgeloest

        befehl_text = str(befehl_text).strip()
        if not befehl_text or len(befehl_text) > MAX_BEFEHL_ZEICHEN:
            return False, "Befehl fehlt oder ist zu lang"
        worte = [w for w in befehl_text.split(".") if w]

        art, daten = lampen_deutung.deute_befehl(worte, self.farben)
        if art is None:
            return False, daten

        if sequenz is None:
            folge = self.naechste_sequenz()
        else:
            folge = int(sequenz)
            if not 1 <= folge <= 255:
                return False, "Sequenz muss zwischen 1 und 255 liegen"

        paket = self.paket_bauen(raum_nummer, art, daten, folge)

        if not nur_bauen:
            self.funker(paket, ms)
            self.gesendet += 1
            self.zustand[raum_name] = {
                "befehl": befehl_text,
                "art": art,
                "zeit": time.time(),
            }

        return True, {
            "ok": True,
            "raum": raum_name,
            "raum_nummer": raum_nummer,
            "art": art,
            "sequenz": folge,
            "ms": ms,
            "gefunkt": not nur_bauen,
            "paket": binascii.hexlify(paket).decode(),
        }


def zerlege_anfrage(roh):
    """Rohe HTTP-Bytes -> (methode, pfad, kopf, rumpf), oder None.

    Bewusst klein: erste Zeile, Kopfzeilen (Namen kleingeschrieben),
    Rumpf. Mehr HTTP braucht die Bruecke nicht.
    """
    getrennt = roh.split(b"\r\n\r\n", 1)
    kopfteil = getrennt[0]
    rumpf = getrennt[1] if len(getrennt) > 1 else b""

    zeilen = kopfteil.split(b"\r\n")
    erste = zeilen[0].split()
    if len(erste) < 2:
        return None
    try:
        methode = erste[0].decode("ascii").upper()
        pfad = erste[1].decode("ascii").split("?")[0]
    except Exception:
        return None

    kopf = {}
    for zeile in zeilen[1:]:
        stelle = zeile.find(b":")
        if stelle <= 0:
            continue
        try:
            name = zeile[:stelle].decode("ascii").strip().lower()
            wert = zeile[stelle + 1:].decode("utf-8").strip()
        except Exception:
            continue
        kopf[name] = wert
    return methode, pfad, kopf, rumpf


def _rumpf_json(rumpf):
    try:
        daten = json.loads(rumpf.decode("utf-8"))
    except Exception:
        return None
    return daten if isinstance(daten, dict) else None


def _ms_lesen(daten):
    """Sendedauer aus der Anfrage, begrenzt - oder None bei Unsinn."""
    wert = daten.get("ms", STANDARD_SENDE_MS)
    try:
        wert = int(wert)
    except (TypeError, ValueError):
        return None
    if wert < 100 or wert > SENDE_GRENZE_MS:
        return None
    return wert


def _raum_und_befehl(daten):
    """Aus der Anfrage (raum, befehl) lesen - auch als "argument".

    "argument" ist die Schreibweise der Zentrale: "flur.rot",
    "kueche.hell.40". Der erste Punkt trennt den Raum ab.
    """
    if "argument" in daten:
        teile = str(daten["argument"]).split(".", 1)
        if len(teile) != 2:
            return None, None
        return teile[0], teile[1]
    return daten.get("raum"), daten.get("befehl")


def bearbeite_anfrage(bruecke, methode, pfad, kopf, rumpf, geraet="pico-w",
                      netz_info=None):
    """Eine Anfrage beantworten. Rueckgabe: (status, antwort_dict).

    Reine Rechnung - was tatsaechlich gefunkt wird, entscheidet der
    funker der Bruecke.
    """
    if methode == "GET":
        if pfad == "/":
            return 200, {"geraet": "tim-funkbruecke", "version": VERSION,
                         "hinweis": "POST /licht mit X-Token schaltet; "
                                    "GET /status, GET /zustand"}
        if pfad == "/status":
            antwort = {
                "ok": True,
                "version": VERSION,
                "geraet": geraet,
                "sequenz": bruecke.sequenz,
                "gesendet": bruecke.gesendet,
                "laeuft_s": int(time.time() - bruecke.start_zeit),
                "raeume": sorted(bruecke.raeume),
            }
            if netz_info:
                antwort.update(netz_info)
            return 200, antwort
        if pfad == "/raeume":
            # Die vollstaendige Zuordnung Name -> Nummer. /status nennt
            # nur die Namen; zum Sichern und Ausrollen braucht es die
            # Nummern dazu.
            return 200, {"raeume": bruecke.raeume}
        if pfad == "/zustand":
            antwort = {}
            for name, eintrag in bruecke.zustand.items():
                antwort[name] = {
                    "befehl": eintrag["befehl"],
                    "art": eintrag["art"],
                    "vor_s": int(time.time() - eintrag["zeit"]),
                }
            return 200, antwort
        return 404, {"fehler": "unbekannter Pfad: %s" % pfad}

    if methode != "POST":
        return 405, {"fehler": "nur GET und POST"}

    # Ab hier wird gehandelt - nur mit Token.
    if kopf.get("x-token") != bruecke.token:
        return 401, {"fehler": "Token fehlt oder stimmt nicht"}

    if pfad == "/stopp":
        bruecke.stopper()
        return 200, {"ok": True, "hinweis": "Rundruf gestoppt"}

    if pfad == "/lauschen":
        # Anlernen ohne Kabel: Die Bruecke hoert zu, waehrend jemand in
        # der Hersteller-App einen Raum schaltet, und meldet die
        # Raumnummer aus dem Funkspruch. Gefunkt wird dabei nichts.
        daten = _rumpf_json(rumpf) or {}
        try:
            dauer = int(daten.get("ms", 8000))
        except (TypeError, ValueError):
            return 400, {"fehler": "ms muss eine Zahl sein"}
        if dauer < 1000 or dauer > LAUSCH_GRENZE_MS:
            return 400, {"fehler": "ms muss zwischen 1000 und %d liegen"
                                   % LAUSCH_GRENZE_MS}
        if bruecke.lauscher is None:
            return 400, {"fehler": "Diese Bruecke kann nicht zuhoeren"}
        return 200, bruecke.lauschen(dauer)

    if pfad == "/raum":
        daten = _rumpf_json(rumpf)
        if daten is None:
            return 400, {"fehler": "Rumpf ist kein JSON-Objekt"}
        ok, ergebnis = bruecke.raum_merken(daten.get("name", ""),
                                           daten.get("nummer"),
                                           bool(daten.get("entfernen")))
        if not ok:
            return 400, {"fehler": ergebnis}
        return 200, ergebnis

    if pfad in ("/licht", "/pruef"):
        daten = _rumpf_json(rumpf)
        if daten is None:
            return 400, {"fehler": "Rumpf ist kein JSON-Objekt"}
        raum, befehl = _raum_und_befehl(daten)
        if raum is None or befehl is None:
            return 400, {"fehler": "raum und befehl (oder argument) noetig"}
        ms = _ms_lesen(daten)
        if ms is None:
            return 400, {"fehler": "ms muss zwischen 100 und %d liegen"
                                   % SENDE_GRENZE_MS}
        ok, ergebnis = bruecke.ausfuehren(
            raum, befehl, ms,
            nur_bauen=(pfad == "/pruef"),
            sequenz=daten.get("sequenz") if pfad == "/pruef" else None)
        if not ok:
            return 400, {"fehler": ergebnis}
        return 200, ergebnis

    return 404, {"fehler": "unbekannter Pfad: %s" % pfad}


# ----------------------------------------------------------------------
# Hardware-Schale - nur auf dem Pico
# ----------------------------------------------------------------------

STATUSTEXT = {200: "OK", 400: "Bad Request", 401: "Unauthorized",
              404: "Not Found", 405: "Method Not Allowed"}


class PicoFunker:
    """Funkt Rundrufe und beendet sie von selbst wieder.

    Wie in der alten bruecke.py: 20-ms-Intervall (die Groessenordnung
    der Handy-Apps), und ein Ablaufzeitpunkt, damit die Bruecke nicht
    ewig weiterfunkt, falls niemand stoppt.
    """

    def __init__(self):
        self.ble = bluetooth.BLE()
        self.ble.active(True)
        self.sendet_bis = 0
        self.begonnen = None      # wann der laufende Rundruf begann

    def __call__(self, paket, ms):
        # Dem vorigen Rundruf seine Mindestzeit lassen, bevor er
        # ersetzt wird - sonst gehen Sammelbefehle verloren.
        if self.begonnen is not None:
            offen = MINDEST_SENDEZEIT_MS - time.ticks_diff(
                time.ticks_ms(), self.begonnen)
            if offen > 0:
                time.sleep_ms(min(offen, MINDEST_SENDEZEIT_MS))

        self.ble.gap_advertise(20000, adv_data=paket, connectable=False)
        self.begonnen = time.ticks_ms()
        self.sendet_bis = time.ticks_add(time.ticks_ms(), ms)

    def stopp(self):
        self.ble.gap_advertise(None)
        self.sendet_bis = 0
        self.begonnen = None

    def pflege(self):
        if self.sendet_bis and time.ticks_diff(self.sendet_bis,
                                               time.ticks_ms()) <= 0:
            self.stopp()


class PicoLauscher:
    """Hoert dem BLE-Funk zu und sammelt die Lampenpakete.

    Nur Advertisements mit der BRMesh-Kennung 0xFFF0 werden behalten -
    in einer Wohnung funken sonst Dutzende Geraete, und der Speicher des
    Pico ist knapp.
    """

    KENNUNG = 0xFFF0

    def __init__(self, ble):
        self.ble = ble
        self._funde = []
        self._laeuft = False
        self._deckel = MAX_FUNDE

    def _hat_kennung(self, roh):
        i, n = 0, len(roh)
        while i < n:
            laenge = roh[i]
            if laenge == 0 or i + 1 + laenge > n:
                break
            if roh[i + 1] == 0xFF and laenge >= 3:
                daten = roh[i + 2:i + 1 + laenge]
                if len(daten) >= 2 and (daten[0] | (daten[1] << 8)) == self.KENNUNG:
                    return True
            i += 1 + laenge
        return False

    def _irq(self, ereignis, daten):
        if ereignis == 5:                       # _IRQ_SCAN_RESULT
            _, _, _, _, nutzlast = daten
            # bytes() ist Pflicht: Der Puffer gilt nur waehrend dieses
            # Aufrufs - ohne Kopie stuende hinterher Datenmuell im Fund.
            roh = bytes(nutzlast)
            if len(self._funde) < self._deckel and self._hat_kennung(roh):
                if roh not in self._funde:
                    self._funde.append(roh)
        elif ereignis == 6:                     # _IRQ_SCAN_DONE
            self._laeuft = False

    def __call__(self, dauer_ms, deckel=MAX_FUNDE):
        self._funde = []
        self._deckel = deckel
        self._laeuft = True

        # Ein laufender Rundruf wuerde den Empfaenger stoeren - und den
        # eigenen Funkspruch wieder einzufangen hilft niemandem.
        try:
            self.ble.gap_advertise(None)
        except Exception:
            pass

        self.ble.irq(self._irq)
        # Fenster so gross wie das Intervall: durchgehend zuhoeren. Mit
        # Luecken entgehen uns kurze Rundrufe - und genau die senden die
        # Lampen.
        self.ble.gap_scan(dauer_ms, 30000, 30000, False)

        # Nicht auf das Ende-Signal allein verlassen: bliebe es aus,
        # haenge die Bruecke fuer immer.
        ende = time.ticks_add(time.ticks_ms(), dauer_ms + 2000)
        while self._laeuft and time.ticks_diff(ende, time.ticks_ms()) > 0:
            time.sleep_ms(50)
        try:
            self.ble.gap_scan(None)
        except Exception:
            pass
        self._laeuft = False
        try:
            self.ble.irq(None)
        except Exception:
            pass
        return self._funde


def konfig_laden(pfad="bruecke_konfig.json"):
    with open(pfad) as datei:
        konfig = json.load(datei)
    for pflicht in ("wlan_ssid", "wlan_passwort", "token", "mesh_key", "raeume"):
        if not konfig.get(pflicht):
            raise ValueError("bruecke_konfig.json: \"%s\" fehlt" % pflicht)
    return konfig


def _startsequenz():
    """Zufaelliger Startwert 1..255.

    Nach einem Neustart darf die erste Sendung nicht zufaellig dieselbe
    Nummer tragen wie die letzte vor dem Neustart - sonst schluckt der
    Wiederholungsschutz der Lampe genau den ersten Befehl. Ein
    Zufallsstart macht das unwahrscheinlich (1/255 statt sicher).
    """
    try:
        import os
        return os.urandom(1)[0] % 255 + 1
    except Exception:
        return time.ticks_us() % 255 + 1


def wlan_verbinden(konfig, led, geduld_s=30):
    """Ins Haus-WLAN gehen. Blinkende LED = verbindet gerade."""
    try:
        network.hostname(konfig.get("hostname", "tim-funkbruecke"))
    except Exception:
        pass                     # aeltere Firmware kennt das nicht - egal
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        wlan.connect(konfig["wlan_ssid"], konfig["wlan_passwort"])
        ende = time.ticks_add(time.ticks_ms(), geduld_s * 1000)
        while (not wlan.isconnected()
               and time.ticks_diff(ende, time.ticks_ms()) > 0):
            led.toggle()
            time.sleep_ms(250)
    led.value(1 if wlan.isconnected() else 0)
    return wlan


def _klient_bedienen(klient, bruecke, netz_info):
    """Eine Verbindung: Anfrage einsammeln, beantworten, schliessen."""
    klient.settimeout(3)
    roh = b""
    try:
        while len(roh) < MAX_ANFRAGE_BYTES:
            block = klient.recv(512)
            if not block:
                break
            roh += block
            if b"\r\n\r\n" not in roh:
                continue
            # Kopf ist da - fehlt noch Rumpf laut Content-Length?
            kopfteil, _, rumpf = roh.partition(b"\r\n\r\n")
            laenge = 0
            for zeile in kopfteil.split(b"\r\n"):
                if zeile.lower().startswith(b"content-length:"):
                    try:
                        # erst decode: int() auf Bytes ist in MicroPython
                        # nicht verlaesslich dasselbe wie auf str
                        laenge = int(zeile.split(b":")[1].decode())
                    except ValueError:
                        laenge = 0
            if len(rumpf) >= laenge:
                break

        anfrage = zerlege_anfrage(roh) if roh else None
        if anfrage is None:
            status, antwort = 400, {"fehler": "Anfrage nicht lesbar"}
        else:
            methode, pfad, kopf, rumpf = anfrage
            status, antwort = bearbeite_anfrage(bruecke, methode, pfad,
                                                kopf, rumpf,
                                                netz_info=netz_info)
        rumpf_raus = json.dumps(antwort).encode("utf-8")
        raus = ("HTTP/1.1 %d %s\r\n"
                "Content-Type: application/json\r\n"
                "Content-Length: %d\r\n"
                "Connection: close\r\n\r\n"
                % (status, STATUSTEXT.get(status, "OK"),
                   len(rumpf_raus))).encode("ascii") + rumpf_raus
        # send() darf Teilstuecke senden - deshalb die Schleife, sonst
        # kaeme bei Lastspitzen eine abgeschnittene Antwort heraus.
        while raus:
            geschafft = klient.send(raus)
            if not geschafft:
                break
            raus = raus[geschafft:]
    finally:
        try:
            klient.close()
        except Exception:
            pass


def start():
    """Die Bruecke hochfahren und fuer immer bedienen. Nur auf dem Pico."""
    import gc
    import socket

    led = machine.Pin("LED", machine.Pin.OUT)
    konfig = konfig_laden()
    wlan = wlan_verbinden(konfig, led)
    while not wlan.isconnected():
        # Ohne WLAN gibt es nichts zu tun - aber Aufgeben gibt es auch
        # nicht: Nach einem Stromausfall braucht der Router laenger als
        # der Pico, und die Bruecke muss ihn schlicht ueberdauern.
        print("FEHLER WLAN nicht erreichbar - neuer Versuch")
        time.sleep(10)
        wlan = wlan_verbinden(konfig, led)

    funker = PicoFunker()
    bruecke = Bruecke(konfig, funker, funker.stopp,
                      start_sequenz=_startsequenz(),
                      lauscher=PicoLauscher(funker.ble))
    port = int(konfig.get("port", STANDARD_PORT))

    # Die MAC des WLAN-Chips ist die einzige Kennung, die diese Bruecke
    # ueber Neustarts und IP-Wechsel hinweg behaelt. Home Assistant
    # erkennt sie daran wieder, auch wenn der Router eine neue Adresse
    # vergibt - ohne sie waere jede neue IP ein neues Geraet.
    try:
        kennung = binascii.hexlify(wlan.config("mac")).decode()
    except Exception:
        kennung = None

    kellner = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    kellner.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    kellner.bind(("0.0.0.0", port))
    # Warteschlange gross genug fuer einen Sammelbefehl: Home Assistant
    # ruft bei "alle Raeume" ALLE Lampen gleichzeitig auf, also kommen
    # so viele Verbindungen auf einmal, wie es Raeume gibt. Mit einer
    # kurzen Warteschlange (vorher 2) fielen die uebrigen heraus und
    # meldeten "Bad Request" - am 24.08.2026 beim Umbau der
    # Sammelknoepfe aufgefallen.
    kellner.listen(MAX_RAEUME // 2)
    kellner.settimeout(0.2)

    print("BEREIT WLAN-Bruecke %s auf %s:%d"
          % (VERSION, wlan.ifconfig()[0], port))

    naechste_wlan_pruefung = time.ticks_add(time.ticks_ms(), 10000)
    while True:
        try:
            try:
                klient, _ = kellner.accept()
            except OSError:
                klient = None            # nur der Timeout - alles gut

            if klient:
                netz_info = {"ip": wlan.ifconfig()[0],
                             "rssi": wlan.status("rssi")}
                if kennung:
                    netz_info["id"] = kennung
                try:
                    _klient_bedienen(klient, bruecke, netz_info)
                except Exception as fehler:
                    print("FEHLER Klient: %s" % fehler)
                gc.collect()

            funker.pflege()

            if time.ticks_diff(naechste_wlan_pruefung, time.ticks_ms()) <= 0:
                naechste_wlan_pruefung = time.ticks_add(time.ticks_ms(), 10000)
                if not wlan.isconnected():
                    print("WLAN weg - verbinde neu")
                    wlan = wlan_verbinden(konfig, led)
        except KeyboardInterrupt:
            # USB-Wartung (mpremote, bruecke_cli) muss die Schleife
            # unterbrechen koennen - danach bringt Strg-D (weicher
            # Neustart) die Bruecke wieder hoch.
            funker.stopp()
            raise
        except Exception as fehler:
            print("FEHLER Schleife: %s" % fehler)
            time.sleep(1)


if __name__ == "__main__" and AUF_PICO:
    start()
