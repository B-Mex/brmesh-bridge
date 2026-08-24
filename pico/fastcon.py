#!/usr/bin/env python3
"""Broadlink-Fastcon-Pakete fuer BRMesh-Lampen bauen und wieder zerlegen.

Die Lampen hoeren nicht auf ein sauberes Protokoll, sondern auf ein
verwuerfeltes BLE-Advertisement: der Nutzinhalt wird gepolstert, mit zwei
Schluesseln XOR-verknuepft, bit-gespiegelt, mit einer CRC versehen und zum
Schluss durch ein Whitening geschickt. Genau diese Kette bauen wir hier
nach - und, wichtiger, wir kehren sie um.

Der eigentliche Zweck des Moduls ist das Umkehren: aus einem einzigen
mitgehoerten Paket den geheimen Mesh-Schluessel zurueckrechnen. Das gelingt,
weil die Polster-Nullen der Nutzlast mit dem Mesh-Schluessel XOR-verknuepft
werden - und 0 XOR k ergibt k. In den Fuellbytes steht der Schluessel also
im Klartext.

Der ganze Baustein laeuft und testet sich ohne Hardware. Erst wenn der
Selbsttest gruen ist, hat der Pico ueberhaupt etwas Verlaessliches zu senden.

Quellen fuer die Paketkodierung (Algorithmen nachgebaut, kein Code kopiert):
  - https://github.com/ArcadeMachinist/brMeshMQTT
  - https://github.com/dennispg/esphome-fastcon  (MIT)

Wichtig: die CRC dieser Vorlagen ist NACHWEISLICH FALSCH - sie speist die
Adresse rueckwaerts und ungespiegelt ein und trifft damit kein einziges
echtes Paket. Unsere Fassung ist stattdessen aus zwei Mitschnitten der
BRmesh-iPhone-App zurueckgerechnet (siehe crc16 und MITSCHNITTE) und baut
beide Pakete bitgenau nach.

Selbsttest (braucht keine Hardware):

    fastcon.py --selbsttest
"""

import sys


# ----------------------------------------------------------------------
# Konstanten
# ----------------------------------------------------------------------

# Feste Funk-Adresse, unter der alle Fastcon-Lampen lauschen. Sie steht im
# Paket rueckwaerts und bit-gespiegelt - deshalb faellt sie beim Mitlesen
# nicht als Adresse auf.
ADRESSE = bytes([0xC1, 0xC2, 0xC3])

# Mit diesem festen, oeffentlichen Schluessel werden die ersten vier
# Koerperbytes (der Kopf) verwuerfelt. Er ist in jeder Lampe gleich - nur
# die Nutzlast haengt am geheimen Mesh-Schluessel. Genau das macht den
# Kopf lesbar, ohne den Mesh-Schluessel zu kennen.
STANDARD_SCHLUESSEL = bytes([0x5E, 0x36, 0x7B, 0xC4])

# Hersteller-Kennung, unter der BRMesh/Broadlink funkt. Liegt im
# Advertisement mit niedrigem Byte zuerst auf der Leitung: F0 FF.
KENNUNG = 0xFFF0

# Befehlsart "single control" - ein einzelnes Geraet direkt ansprechen.
# Sie sitzt in drei Bit von Koerperbyte 0.
BEFEHL_SINGLE = 5

# Die Befehlsart des Selbstlauf-Effekts ("Disko"). Steht hier als Zahl,
# damit fastcon ohne lampen_befehle auskommt - die Abhaengigkeit laeuft
# bewusst nur in die andere Richtung.
EFFEKT_ART_ROH = 12

# Zwei echte Mitschnitte der BRmesh-iPhone-App vom 22.08.2026, aus der Luft
# gegriffen. Sie sind der Anker, an dem die ganze Kodierung haengt - vor
# allem die CRC, die wir nur an ihnen ueberhaupt festmachen konnten.
#
# Je Eintrag: (Name, vollstaendiges Advertisement, Mesh-Schluessel, Sequenz,
# Lampe, Nutzdaten, erwarteter Koerper, erwartete CRC).
#
# Achtung beim Vergleichen: das erste AD-Feld der Mitschnitte lautet
# 02 08 1a, wir senden 02 01 1a (Typ 0x01 = Flags). Nur dieses eine Byte
# unterscheidet sich; die 24 Nutzlastbytes des Herstellerfelds - alles, was
# die Lampe auswertet - stimmen bitgenau. Deshalb vergleicht der Selbsttest
# gezielt ab Byte 7.
# Echte Mitschnitte der Hersteller-App - der wertvollste Test dieser
# Datei. Ohne sie faellt ein durchgaengig falsch gerechnetes Verfahren
# nicht auf: Wer mit demselben Fehler baut und zerlegt, bekommt einen
# stimmigen Rundlauf und merkt nichts. Genau so sah die falsche CRC der
# fremden Vorlagen jahrelang richtig aus.
#
# Sie stehen NICHT hier im Code, sondern in `mitschnitte.json` daneben -
# denn ein mitgeschnittenes Paket enthaelt den Mesh-Schluessel im
# Klartext (siehe mesh_key_aus_paket). Der gehoert niemandem ausser dem
# Besitzer der Lampen und darf nicht mitveroeffentlicht werden.
#
# Fehlt die Datei, meldet der Selbsttest eine LUECKE und sagt, wie man
# sich eigene Anker macht - er behauptet nicht, geprueft zu haben.


def mitschnitte_laden():
    """Echte Mitschnitte aus `mitschnitte.json` neben dieser Datei.

    Rueckgabe: Liste von Tupeln wie frueher die Konstante, oder [].
    """
    try:
        import json
        import os
        pfad = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "mitschnitte.json")
        with open(pfad) as datei:
            roh = json.load(datei)
    except Exception:
        return []
    liste = []
    for m in roh.get("mitschnitte", []):
        liste.append((m["name"], m["advertisement"], m["mesh_key"],
                      int(m["sequenz"]), int(m["lampe"]), m["daten"],
                      m["koerper"], int(m["crc"])))
    return liste


# ----------------------------------------------------------------------
# Bausteine: Bit-Spiegelung
# ----------------------------------------------------------------------

def bit_umkehr_8(wert):
    """Die acht Bit eines Bytes spiegeln: 0b0000_0001 wird zu 0b1000_0000.

    Der Funkchip legt Bits in umgekehrter Reihenfolge zur ueblichen
    Schreibweise ab. Die Spiegelung ist ihre eigene Umkehrung - zweimal
    angewandt steht wieder das Original.
    """
    ergebnis = 0
    for stelle in range(8):
        ergebnis |= ((wert >> stelle) & 1) << (7 - stelle)
    return ergebnis & 0xFF


def bit_umkehr_16(wert):
    """Wie bit_umkehr_8, aber ueber 16 Bit.

    Wird gebraucht, um die CRC in ihrer nicht-gespiegelten Schreibweise
    nachzurechnen (siehe crc16); der Selbsttest nutzt sie als Gegenprobe
    zur schnellen, gespiegelten Fassung.
    """
    ergebnis = 0
    for stelle in range(16):
        ergebnis |= ((wert >> stelle) & 1) << (15 - stelle)
    return ergebnis & 0xFFFF


# ----------------------------------------------------------------------
# Bausteine: Pruefsumme (CRC-16)
# ----------------------------------------------------------------------

def crc16(adresse, daten):
    """Pruefsumme ueber Adresse und Koerper - so, wie die Lampe sie erwartet.

    Es ist schlicht die genormte CRC-16/X-25 (auch IBM-SDLC oder ISO-HDLC
    genannt) ueber die Bytefolge `Adresse || Koerper`, wobei die Adresse
    VORWAERTS laeuft: C1, C2, C3. Kenndaten: Polynom 0x1021, Startwert
    0xFFFF, Ein- und Ausgabe bit-gespiegelt, Ergebnis am Ende mit 0xFFFF
    XOR-verknuepft. Die Normprobe ueber "123456789" ergibt 0x906E; der
    Selbsttest weist das nach.

    WARUM das hier eigens dasteht: die frei verfuegbaren Nachbauten
    (brMeshMQTT und alles, was davon abstammt) rechnen an dieser Stelle
    zwei Dinge anders - sie speisen die Adresse RUECKWAERTS ein (C3, C2,
    C1) und lassen sie als einzige Bytes UNGESPIEGELT durch, waehrend die
    Koerperbytes gespiegelt werden. Das ergibt eine Pruefsumme, die keine
    echte Lampe je gesendet hat. Nachgemessen an zwei Mitschnitten der
    BRmesh-iPhone-App vom 22.08.2026 (siehe MITSCHNITTE weiter unten):
    die fremde Fassung lag bei beiden Paketen um konstant 0x79EF daneben,
    diese hier trifft beide auf Anhieb.

    Gerechnet wird in der gespiegelten Form - niedriges Bit fuehrt, mit
    dem gespiegelten Polynom 0x8408. Das ist rechnerisch dasselbe wie
    "jedes Byte spiegeln, oben einschieben, Ergebnis wieder spiegeln",
    nur ohne die vielen Einzelspiegelungen. Der Selbsttest rechnet beide
    Wege gegeneinander.
    """
    register = 0xFFFF
    for byte in bytes(adresse) + bytes(daten):
        register ^= byte
        for _ in range(8):
            if register & 1:
                register = (register >> 1) ^ 0x8408
            else:
                register >>= 1
    return register ^ 0xFFFF


# ----------------------------------------------------------------------
# Bausteine: Whitening (LFSR-Schluesselstrom + XOR)
# ----------------------------------------------------------------------

def _lfsr_start(startwert):
    """Anfangszustand des Whitening-LFSR aus dem Startwert (hier 0x25).

    Sieben Bit, so wie der Chip sie beim Ruecksetzen laedt: Bit 0 ist fest
    1, die uebrigen sechs stammen aus dem Startwert.
    """
    return [
        1,
        (startwert >> 5) & 1,
        (startwert >> 4) & 1,
        (startwert >> 3) & 1,
        (startwert >> 2) & 1,
        (startwert >> 1) & 1,
        startwert & 1,
    ]


def _lfsr_byte(z):
    """Ein Schluesselbyte erzeugen und den Zustand z weiterschalten.

    z ist eine Liste aus sieben Bit und wird an Ort und Stelle veraendert.
    Alle neuen Bit werden aus dem alten Zustand berechnet, bevor etwas
    ueberschrieben wird - deshalb die Zwischenwerte a..d.
    """
    a = z[5] ^ z[2]
    b = z[4] ^ z[1]
    c = z[6] ^ z[3]
    d = c ^ z[0]
    byte = (((a ^ z[6]) << 7) | (d << 6) | (b << 5) | (a << 4)
            | (c << 3) | (z[4] << 2) | (z[5] << 1) | z[6])
    z[0], z[1], z[2], z[3], z[4], z[5], z[6] = (
        a ^ z[6], d, b, a, a ^ z[3], d ^ z[4], b ^ z[5])
    return byte


def whitening_strom(laenge, startwert=0x25):
    """Der reine Schluesselstrom des Whitening-LFSR als bytes.

    Der Strom haengt nur an Laenge und Startwert, nie am Inhalt. Weil das
    so ist, koennen wir ihn getrennt erzeugen (indem wir das Verfahren auf
    lauter Nullen anwenden) und danach schlicht per XOR aufbringen.
    """
    z = _lfsr_start(startwert)
    return bytes(_lfsr_byte(z) for _ in range(laenge))


def whitening(daten, startwert=0x25):
    """Daten mit dem Schluesselstrom XOR-verknuepfen.

    Weil es ein reines XOR mit einem datenunabhaengigen Strom ist, ist das
    Verfahren selbst-invers: dieselbe Funktion verschluesselt und
    entschluesselt. Der Selbsttest weist das nach.
    """
    strom = whitening_strom(len(daten), startwert)
    return bytes(d ^ s for d, s in zip(daten, strom))


# ----------------------------------------------------------------------
# Paket bauen
# ----------------------------------------------------------------------

def baue_koerper(mesh_key, geraet, nutzlast, sequenz, weiterleiten=True, gruppe=0):
    """Den 16-Byte-Koerper eines Fastcon-Pakets zusammensetzen.

    Aufbau: vier Kopfbytes (Typ/Gruppe, Sequenz, Schluesselprobe,
    Pruefsumme), danach die Nutzlast, mit Nullen auf zwoelf Byte
    aufgefuellt. Kopf und Nutzlast werden mit verschiedenen Schluesseln
    verwuerfelt: der Kopf mit dem oeffentlichen Standardschluessel, die
    zwoelf Nutzlastbytes mit dem geheimen Mesh-Schluessel.

    geraet steckt bereits in der Nutzlast (baue_paket setzt es dort ein);
    es steht in der Signatur nur, damit die Aufrufstelle wie baue_paket
    liest, und wird hier nicht noch einmal verbaut.
    """
    koerper = bytearray(16)
    koerper[0] = ((gruppe & 0b1111)
                  | ((BEFEHL_SINGLE & 0b111) << 4)
                  | ((weiterleiten & 0xFF) << 7))
    koerper[1] = sequenz & 0xFF

    # Koerperbyte 2 traegt normalerweise das letzte Mesh-Key-Byte. Ist
    # aber irgendein Key-Byte 0, wird stattdessen 0xFF gesetzt - eine Null
    # koennte die Lampe als "kein Schluessel" missdeuten.
    if 0 in mesh_key:
        koerper[2] = 0xFF
    else:
        koerper[2] = mesh_key[3]

    # Pruefsumme ueber Kopf (ohne sich selbst) und Nutzlast - im Klartext,
    # also bevor aufgefuellt und verwuerfelt wird.
    koerper[3] = (koerper[0] + koerper[1] + koerper[2] + sum(nutzlast)) & 0xFF

    # Nutzlast ab Byte 4 einsetzen; der Rest bleibt 0 (die Auffuellung).
    for i, wert in enumerate(nutzlast):
        koerper[4 + i] = wert & 0xFF

    # Kopf mit dem oeffentlichen Schluessel verwuerfeln ...
    for j in range(4):
        koerper[j] ^= STANDARD_SCHLUESSEL[j & 3]
    # ... und die zwoelf Nutzlastbytes mit dem geheimen Mesh-Schluessel.
    for j in range(12):
        koerper[4 + j] ^= mesh_key[j & 3]

    return bytes(koerper)


def _baue_rahmen(koerper):
    """Den 39-Byte-Rohrahmen um den Koerper legen (noch vor dem Whitening).

    Nur die Indizes ab 0x0F tragen Inhalt; davor stehen Fuellnullen, die
    spaeter abgeschnitten werden. Marker und Adresse werden bit-gespiegelt,
    weil der Funkchip sie so erwartet. Die CRC bekommt die Adresse in ihrer
    logischen Schreibweise C1C2C3 - sie spiegelt intern ohnehin jedes Byte,
    also auch die Adressbytes.
    """
    rahmen = bytearray(39)
    rahmen[0x0F] = 0x71
    rahmen[0x10] = 0x0F
    rahmen[0x11] = 0x55

    # Adresse rueckwaerts ablegen: letztes Adressbyte zuerst.
    rahmen[0x12] = ADRESSE[2]
    rahmen[0x13] = ADRESSE[1]
    rahmen[0x14] = ADRESSE[0]

    # Der Koerper folgt ab 0x15.
    rahmen[0x15:0x15 + len(koerper)] = koerper

    # Marker und Adresse (0x0F bis einschliesslich 0x14, also sechs Byte)
    # bit-spiegeln.
    for i in range(0x0F, 0x15):
        rahmen[i] = bit_umkehr_8(rahmen[i])

    # CRC ueber Adresse (vorwaerts) und Koerper, im Paket niedriges Byte
    # zuerst.
    pruef = crc16(ADRESSE, koerper)
    rahmen[0x25] = pruef & 0xFF
    rahmen[0x26] = (pruef >> 8) & 0xFF
    return bytes(rahmen)


def baue_paket(mesh_key, geraet, daten, sequenz, weiterleiten=True, gruppe=0,
               art=2):
    """Ein sendefertiges 31-Byte-Advertisement bauen.

    Der Weg: innere Nutzlast (Typ/Laenge, Geraet, Daten) -> Koerper -> in
    den 39-Byte-Rahmen mit Markern, rueckwaertiger Adresse und CRC setzen
    -> Rahmen whitenen -> den vorderen Fuellteil abschneiden -> den festen
    BLE-Kopf davorsetzen.

    weiterleiten und gruppe haben Vorgabewerte; die Pflichtsignatur der
    Aufgabe (mesh_key, geraet, daten, sequenz) bleibt damit gueltig.
    """
    # Innere Nutzlast: ein Typ-/Laengenbyte, die Geraetenummer, dann die
    # Daten. Das obere Nibble des ersten Bytes traegt (Laenge + 1).
    # Die unteren vier Bit sagen, WEN der Befehl meint. Die fremde Vorlage
    # setzt dort fest eine 2 - das spricht eine einzelne Lampe an. Die
    # BRmesh-App sendet bei Raumbefehlen eine 3, und nur darauf reagiert
    # ein ganzer Raum. Am 22.08.2026 durch Vergleich mit echten
    # Mitschnitten gefunden: Bis auf dieses eine Halbbyte waren meine
    # Pakete identisch mit denen der App - und blieben trotzdem wirkungslos.
    nutzlast = (bytes([(art & 0x0F) | (((len(daten) + 1) << 4) & 0xFF),
                       geraet & 0xFF])
                + bytes(daten))
    koerper = baue_koerper(mesh_key, geraet, nutzlast, sequenz,
                           weiterleiten, gruppe)

    rahmen = _baue_rahmen(koerper)
    verwuerfelt = whitening(rahmen, 0x25)
    kern = verwuerfelt[0x0F:]           # die vorderen 15 Fuellbytes fallen weg

    # BLE-Rahmen: Flags-Feld (02 01 1A), dann das Herstellerdatenfeld mit
    # Laenge 0x1B, Typ 0xFF und der Kennung 0xFFF0 (als F0 FF).
    kopf = bytes([0x02, 0x01, 0x1A, 0x1B, 0xFF, 0xF0, 0xFF])
    return kopf + kern


# ----------------------------------------------------------------------
# Paket zerlegen
# ----------------------------------------------------------------------

def _herstellerdaten(advertisement, kennung):
    """Die Nutzbytes des Herstellerdatenfelds mit der gesuchten Kennung.

    Ein Advertisement ist eine Kette aus (Laenge, Typ, Daten). Die Laenge
    zaehlt den Typ mit. Gesucht ist Typ 0xFF, dessen erste zwei Datenbytes
    die Kennung ergeben (niedriges Byte zuerst). Rueckgabe: die Bytes nach
    der Kennung, oder None.
    """
    i = 0
    n = len(advertisement)
    while i < n:
        laenge = advertisement[i]
        if laenge == 0:
            break                       # Auffuellnullen am Ende
        if i + 1 + laenge > n:
            break                       # abgeschnitten: Rest unbrauchbar
        typ = advertisement[i + 1]
        daten = advertisement[i + 2:i + 1 + laenge]
        if typ == 0xFF and len(daten) >= 2:
            if (daten[0] | (daten[1] << 8)) == kennung:
                return bytes(daten[2:])
        i += 1 + laenge
    return None


def zerlege_paket(advertisement):
    """Ein Advertisement in seine Fastcon-Felder zerlegen.

    Kehrt baue_paket um, soweit das ohne Mesh-Schluessel geht. Gibt None
    zurueck, wenn es gar kein Fastcon-Paket ist: fehlende Kennung, falsche
    Laenge, falsche Marker oder falsche Adresse. Ein strukturell gueltiges
    Paket mit kaputter CRC liefert dagegen ein dict mit crc_stimmt ==
    False - Uebertragungsfehler zu erkennen ist ja gerade der Zweck der
    CRC, kein Grund, das Paket zu verwerfen.

    Rueckgabe (dict) u.a.:
      koerper_roh   die 16 Koerperbytes, noch XOR-verwuerfelt
      crc_stimmt    ob die mitgesendete CRC zur Rechnung passt
      sequenz       die Sequenznummer (aus dem Kopf, ohne Mesh-Schluessel)
      pruefsumme    die Kopf-Pruefsumme (ebenso)
    """
    kern = _herstellerdaten(bytes(advertisement), KENNUNG)
    if kern is None or len(kern) != 24:
        return None

    # Denselben 39-Byte-Rahmen nachbilden, damit der Schluesselstrom an
    # genau derselben Stelle steht wie beim Bauen. Die vorderen 15 Byte
    # waren beim Senden abgeschnitten; hier stehen sie wieder als Nullen.
    rahmen = bytearray(39)
    rahmen[0x0F:0x0F + 24] = kern
    entwuerfelt = bytearray(whitening(bytes(rahmen), 0x25))

    # Marker und Adresse zuruecksplegeln (bit_umkehr_8 ist selbst-invers).
    for i in range(0x0F, 0x15):
        entwuerfelt[i] = bit_umkehr_8(entwuerfelt[i])

    if (entwuerfelt[0x0F] != 0x71
            or entwuerfelt[0x10] != 0x0F
            or entwuerfelt[0x11] != 0x55):
        return None
    if bytes([entwuerfelt[0x14], entwuerfelt[0x13], entwuerfelt[0x12]]) != ADRESSE:
        return None

    koerper_roh = bytes(entwuerfelt[0x15:0x25])
    crc_gelesen = entwuerfelt[0x25] | (entwuerfelt[0x26] << 8)
    crc_berechnet = crc16(ADRESSE, koerper_roh)

    # Die Kopfbytes haengen nur am oeffentlichen Standardschluessel und
    # lassen sich daher ohne Mesh-Schluessel lesen.
    kopf0 = koerper_roh[0] ^ STANDARD_SCHLUESSEL[0]
    sequenz = koerper_roh[1] ^ STANDARD_SCHLUESSEL[1]
    pruefsumme = koerper_roh[3] ^ STANDARD_SCHLUESSEL[3]

    return {
        "koerper_roh": koerper_roh,
        "crc_stimmt": crc_gelesen == crc_berechnet,
        "crc_gelesen": crc_gelesen,
        "crc_berechnet": crc_berechnet,
        "sequenz": sequenz,
        "pruefsumme": pruefsumme,
        "gruppe": kopf0 & 0b1111,
        "befehl": (kopf0 >> 4) & 0b111,
        "weiterleiten": (kopf0 >> 7) & 1,
    }


def mesh_key_aus_paket(advertisement):
    """Den vierbyte Mesh-Schluessel aus einem einzigen Paket zurueckrechnen.

    Der Trick: die Nutzlast wird mit Nullen auf zwoelf Byte aufgefuellt,
    und diese Fuellnullen werden mit mesh_key[j & 3] XOR-verknuepft. Weil
    0 XOR k == k ist, steht der Schluessel in den Fuellbytes im Klartext.

    Wir lesen einen Kandidaten aus den hinteren Koerperbytes, bauen damit
    das Paket komplett neu und vergleichen es Byte fuer Byte mit dem
    Original. Nur bei exakter Uebereinstimmung gilt der Schluessel als
    bewiesen. Bleiben zu wenige Fuellbytes (weil die Nutzlast zu lang ist),
    geben wir ehrlich None zurueck, statt zu raten.

    Rueckgabe: bytes der Laenge 4, oder None.
    """
    info = zerlege_paket(advertisement)
    if info is None:
        return None
    koerper_roh = info["koerper_roh"]

    # mesh_key[3] steckt sicher im Kopf (Koerperbyte 2). Die uebrigen drei
    # lesen wir aus den Fuellbytes an den Nutzlast-Stellen 8, 9, 10 - das
    # sind die Koerperbytes 12, 13, 14.
    k3 = koerper_roh[2] ^ STANDARD_SCHLUESSEL[2]
    kandidat = bytes([koerper_roh[12], koerper_roh[13], koerper_roh[14], k3])

    # Mit dem Kandidaten die zwoelf Nutzlastbytes entschluesseln und aus
    # dem ersten Byte Typ und Datenlaenge ablesen.
    klar = bytes(koerper_roh[4 + j] ^ kandidat[j & 3] for j in range(12))
    art = klar[0] & 0x0F

    # Alle Befehlsarten zulassen, die diese Lampen kennen - NICHT nur 2.
    # Am 23.08.2026 gefunden: Hier stand fest eine 2 (Einzellampe). Wer
    # aber in der Hersteller-App einen RAUM drueckt - der Normalfall -
    # sendet Art 3, und die Rueckrechnung gab dann None. Beim ersten Mal
    # fiel das nur deshalb nicht auf, weil die Mitschnitte zufaellig
    # Einzellampen-Befehle waren. Fuer jeden, der neu einrichtet, waere
    # es die erste Huerde gewesen.
    if art not in (2, 3, EFFEKT_ART_ROH):
        return None
    laenge = ((klar[0] >> 4) & 0x0F) - 1
    if laenge < 0:
        return None

    # Nur wenn die Stellen 8, 9, 10 wirklich Auffuellung sind, waren die
    # gelesenen Bytes echte Schluesselbytes. Das ist der Fall, solange die
    # innere Nutzlast hoechstens bis Stelle 7 reicht.
    if 2 + laenge > 8:
        return None

    geraet = klar[1]
    daten = klar[2:2 + laenge]

    # Harte Probe: mit dem Kandidaten neu bauen und byteweise vergleichen.
    # Gruppe und Weiterleiten kommen aus dem Kopf, damit auch untypische
    # Pakete exakt getroffen werden - und die ART muss mitgegeben werden,
    # sonst baut die Probe ein Einzellampen-Paket nach und vergleicht es
    # mit einem Raumbefehl. Das schlaegt immer fehl.
    neu = baue_paket(kandidat, geraet, daten, info["sequenz"],
                     bool(info["weiterleiten"]), info["gruppe"], art=art)
    if neu == bytes(advertisement):
        return kandidat
    return None


# ----------------------------------------------------------------------
# Selbsttest (braucht keine Hardware)
# ----------------------------------------------------------------------

def selbsttest():
    fehler = 0

    def pruefe(bedingung, text, zusatz=""):
        nonlocal fehler
        if bedingung:
            print("  ok      %s" % text)
        else:
            print("  FEHLER  %s%s" % (text, "  [%s]" % zusatz if zusatz else ""))
            fehler += 1

    print("fastcon Selbsttest:")

    # --- Bit-Umkehr ---
    pruefe(bit_umkehr_8(0x01) == 0x80, "bit_umkehr_8(0x01) == 0x80",
           hex(bit_umkehr_8(0x01)))
    pruefe(bit_umkehr_8(0xF0) == 0x0F, "bit_umkehr_8(0xF0) == 0x0F",
           hex(bit_umkehr_8(0xF0)))
    pruefe(bit_umkehr_8(bit_umkehr_8(0x9C)) == 0x9C,
           "bit_umkehr_8 zweimal ergibt das Original")
    pruefe(bit_umkehr_16(0x0001) == 0x8000, "bit_umkehr_16(0x0001) == 0x8000",
           hex(bit_umkehr_16(0x0001)))

    # --- Whitening ist selbst-invers ---
    probe = bytes(range(39))
    einmal = whitening(probe, 0x25)
    zweimal = whitening(einmal, 0x25)
    pruefe(zweimal == probe, "Whitening zweimal angewandt ergibt das Original")
    pruefe(einmal != probe, "Whitening veraendert die Daten ueberhaupt")
    pruefe(whitening_strom(6, 0x25) == whitening(bytes(6), 0x25),
           "Schluesselstrom entspricht Whitening auf Nullbytes")

    # --- Anker aus echten Mitschnitten ---
    # Das ist der wichtigste Block der Datei. Ohne ihn faellt ein
    # durchgaengig falsch gerechnetes Verfahren nicht auf: baut und
    # zerlegt man mit demselben Fehler, stimmt der Rundlauf trotzdem -
    # genau so hat die falsche CRC aus der fremden Vorlage monatelang
    # gruen ausgesehen. Erst zwei aus der Luft gegriffene Pakete der
    # echten iPhone-App haben sie ueberfuehrt. Diese Pakete stehen jetzt
    # als Festwerte in MITSCHNITTE und werden hier bitgenau nachgebaut.
    # Verrutscht die CRC-Formel je wieder, bricht es sofort hier.
    echte = mitschnitte_laden()
    if not echte:
        print("  LUECKE  keine echten Mitschnitte hinterlegt "
              "(mitschnitte.json fehlt)")
        print("          Damit ist NICHT geprueft, ob die Kodierung zu "
              "echten Geraeten passt.")
        print("          Eigene Anker anlegen: tools/anker_erzeugen.py")
    for name, adv_hex, key_hex, seq, lampe, daten_hex, koerper_hex, crc_soll \
            in echte:
        pruefe(crc16(ADRESSE, bytes.fromhex(koerper_hex)) == crc_soll,
               "Mitschnitt %s: CRC ueber den echten Koerper ist 0x%04X"
               % (name, crc_soll),
               "0x%04X" % crc16(ADRESSE, bytes.fromhex(koerper_hex)))

        # Das ganze Paket aus den Klartextangaben neu bauen und die 24
        # Nutzlastbytes des Herstellerfelds Byte fuer Byte vergleichen.
        gebaut = baue_paket(bytes.fromhex(key_hex), lampe,
                            bytes.fromhex(daten_hex), seq)
        soll = bytes.fromhex(adv_hex)[7:]
        pruefe(gebaut[7:] == soll,
               "Mitschnitt %s: 24 Nutzlastbytes bitgenau nachgebaut" % name,
               gebaut[7:].hex())

        # Und der Rueckweg: aus dem echten Paket muss der Mesh-Schluessel
        # wieder herausfallen. Das erste AD-Feld wird dafuer auf unseren
        # Flags-Typ 0x01 normiert (siehe Kommentar bei MITSCHNITTE), weil
        # mesh_key_aus_paket das komplette Advertisement gegenprueft.
        roh = bytes.fromhex(adv_hex)
        normiert = bytes([roh[0], 0x01]) + roh[2:]
        pruefe(mesh_key_aus_paket(normiert) == bytes.fromhex(key_hex),
               "Mitschnitt %s: Mesh-Schluessel %s zurueckgerechnet"
               % (name, key_hex),
               str(mesh_key_aus_paket(normiert)))

        info_m = zerlege_paket(normiert)
        pruefe(info_m is not None and info_m["crc_stimmt"],
               "Mitschnitt %s: CRC des echten Pakets wird als gueltig erkannt"
               % name)
        pruefe(info_m is not None and info_m["sequenz"] == seq,
               "Mitschnitt %s: Sequenz %d wird gelesen" % (name, seq),
               str(info_m["sequenz"]) if info_m else "None")

    # --- CRC gegen die Norm und gegen die zweite Rechenart ---
    # crc16 rechnet in der schnellen, gespiegelten Form. Hier steht die
    # Normprobe der CRC-16/X-25 und daneben dieselbe Rechnung in der
    # nicht-gespiegelten Schreibweise. Stimmen beide ueberein, ist die
    # Vereinfachung sauber - und nicht nur zufaellig an zwei Paketen richtig.
    def crc16_langform(adresse, daten):
        register = 0xFFFF
        for byte in bytes(adresse) + bytes(daten):
            register ^= (bit_umkehr_8(byte) << 8)
            for _ in range(8):
                if register & 0x8000:
                    register = ((register << 1) ^ 0x1021) & 0xFFFF
                else:
                    register = (register << 1) & 0xFFFF
        return (~bit_umkehr_16(register)) & 0xFFFF

    pruefe(crc16(b"", b"123456789") == 0x906E,
           "Normprobe CRC-16/X-25 ueber '123456789' ergibt 0x906E",
           "0x%04X" % crc16(b"", b"123456789"))
    langform_ok = all(
        crc16(ADRESSE, bytes(range(n))) == crc16_langform(ADRESSE, bytes(range(n)))
        for n in range(0, 40))
    pruefe(langform_ok,
           "gespiegelte und nicht-gespiegelte Rechenart liefern dasselbe")
    pruefe(crc16(ADRESSE, bytes(range(16))) == 0xB537,
           "CRC-Festwert ueber 00..0f stimmt",
           "0x%04X" % crc16(ADRESSE, bytes(range(16))))
    pruefe(crc16(ADRESSE, b"") == 0x9B07,
           "CRC-Festwert ueber leere Daten stimmt",
           "0x%04X" % crc16(ADRESSE, b""))

    # --- Feste Erwartungswerte fuer Whitening und die ganze Baukette ---
    pruefe(whitening_strom(24, 0x25).hex()
           == "8dd257a13da766b0753111489677f8e346e9abd09e5333d8",
           "Whitening-Strom (24 Byte) entspricht der Referenz",
           whitening_strom(24, 0x25).hex())
    festpaket = baue_paket(bytes.fromhex("aabbccdd"), 1, bytes([0xC0]), 7)
    pruefe(festpaket.hex()
           == "02011a1bfff0ff6db64368931ddd027ee910b228169147bd7e5eeea412c325",
           "Komplettes Festpaket entspricht dem Erwartungswert Byte fuer Byte",
           festpaket.hex())

    # --- Ein gebautes Paket: Laenge und fester Kopf ---
    key0 = bytes.fromhex("aabbccdd")
    paket0 = baue_paket(key0, 1, bytes([0x80 | 64]), 7)
    pruefe(len(paket0) == 31, "Paket ist genau 31 Byte lang", str(len(paket0)))
    pruefe(paket0[:7].hex() == "02011a1bfff0ff",
           "Paket beginnt mit 02011a1bfff0ff", paket0[:7].hex())

    # --- Ein durchgerechneter Rundlauf im Detail ---
    info0 = zerlege_paket(paket0)
    pruefe(info0 is not None, "gebautes Paket laesst sich zerlegen")
    pruefe(info0 is not None and info0["crc_stimmt"],
           "CRC des gebauten Pakets stimmt")
    pruefe(info0 is not None and info0["sequenz"] == 7,
           "Sequenznummer wird richtig gelesen",
           str(info0["sequenz"]) if info0 else "None")
    pruefe(info0 is not None and len(info0["koerper_roh"]) == 16,
           "koerper_roh ist 16 Byte lang")
    pruefe(mesh_key_aus_paket(paket0) == key0,
           "Mesh-Schluessel wird aus dem Paket zurueckgerechnet",
           mesh_key_aus_paket(paket0).hex() if mesh_key_aus_paket(paket0) else "None")

    # --- Breiter Rundlauf: viele Schluessel, Geraete, Sequenzen, Nutzlasten ---
    # Aufgebaut -> zerlegt (CRC muss stimmen) -> Schluessel zurueckgerechnet.
    schluessel = [
        bytes.fromhex("b2fd16aa"),
        bytes.fromhex("aabbccdd"),
        bytes.fromhex("01ff8042"),
    ]
    geraete = [1, 7, 42, 200]
    sequenzen = [0, 17, 255]
    nutzlasten = [
        bytes([0x80 | 64]),                          # an, halbe Helligkeit
        bytes([0x00]),                               # aus
        bytes([0xC1, 0x10, 0x20, 0x30]),             # eine Farbe, 4 Byte
        bytes([0x80, 0x00, 0x00, 0x00, 0x40, 0x80]),  # 6 Byte (Grenzfall)
    ]

    for key in schluessel:
        rund_ok = 0
        rund_ges = 0
        crc_ok = True
        seq_ok = True
        for g in geraete:
            for seq in sequenzen:
                for last in nutzlasten:
                    rund_ges += 1
                    paket = baue_paket(key, g, last, seq)
                    info = zerlege_paket(paket)
                    if info is None or not info["crc_stimmt"]:
                        crc_ok = False
                        continue
                    if info["sequenz"] != seq:
                        seq_ok = False
                    if mesh_key_aus_paket(paket) == key:
                        rund_ok += 1
        pruefe(crc_ok, "CRC stimmt fuer alle Kombinationen mit Key %s" % key.hex())
        pruefe(seq_ok, "Sequenz stimmt fuer alle Kombinationen mit Key %s" % key.hex())
        pruefe(rund_ok == rund_ges,
               "Schluessel %s bei allen %d Kombinationen zurueckgerechnet"
               % (key.hex(), rund_ges),
               "%d/%d" % (rund_ok, rund_ges))

    # --- Ein gekipptes Byte muss die CRC brechen ---
    kaputt = bytearray(paket0)
    kaputt[20] ^= 0x01                  # ein Byte im Koerperbereich kippen
    info_kaputt = zerlege_paket(bytes(kaputt))
    pruefe(info_kaputt is not None and not info_kaputt["crc_stimmt"],
           "verfaelschtes Paket liefert crc_stimmt == False")
    pruefe(mesh_key_aus_paket(bytes(kaputt)) is None,
           "aus verfaelschtem Paket wird kein Schluessel behauptet")

    # --- Fremdpakete duerfen kein Fastcon-Paket sein ---
    # Echte Messwerte vom 22.08.2026 aus der Wohnung.
    apple = bytes.fromhex("02011a0dff4c001608002941ed036d6f30")
    pruefe(zerlege_paket(apple) is None,
           "Apple-Advertisement wird nicht als Fastcon-Paket gelesen")
    pruefe(mesh_key_aus_paket(apple) is None,
           "aus dem Apple-Advertisement wird kein Schluessel behauptet")
    # 0xFFF0 vorhanden, aber falsche Laenge -> ebenfalls None.
    zu_kurz = bytes([0x02, 0x01, 0x1A, 0x05, 0xFF, 0xF0, 0xFF, 0x00, 0x00])
    pruefe(zerlege_paket(zu_kurz) is None,
           "0xFFF0-Feld mit falscher Laenge wird abgewiesen")

    # --- Schluessel auch aus RAUM- und EFFEKT-Paketen zurueckrechnen ---
    # Der Normalfall beim Einrichten: Jemand drueckt in der App einen
    # RAUM, nicht eine einzelne Lampe. Bis zum 23.08.2026 gab die
    # Rueckrechnung dafuer None - hier steht die Gegenprobe.
    import sys as _sys
    _sys.path.insert(0, str(__file__.rsplit("/", 1)[0]))
    for art_name, art_wert, nutzlast in (
            ("Raumbefehl", 3, bytes([0xA8, 3, 0x80])),
            ("Effekt", EFFEKT_ART_ROH, bytes([0x3C, 0xC3, 0x05])),
            ("Einzellampe", 2, bytes([0xC0]))):
        for key_hex in ("13579bdf", "aabbccdd", "b2fd16aa"):
            key = bytes.fromhex(key_hex)
            paket = baue_paket(key, 42, nutzlast, 77, art=art_wert)
            pruefe(mesh_key_aus_paket(paket) == key,
                   "%s (Art %d): Schluessel %s zurueckgerechnet"
                   % (art_name, art_wert, key_hex),
                   str(mesh_key_aus_paket(paket)))

    # Und die Gegenprobe: ein FALSCHER Kandidat darf nie durchgehen.
    raumpaket = baue_paket(bytes.fromhex("13579bdf"), 42,
                           bytes([0xA8, 3, 0x80]), 77, art=3)
    verbogen = bytearray(raumpaket)
    verbogen[12] ^= 0x01
    pruefe(mesh_key_aus_paket(bytes(verbogen)) is None,
           "ein verfaelschtes Raumpaket liefert keinen Schluessel")

    # --- Ehrliche Grenze: zu lange Nutzlast -> None statt Raten ---
    lang = bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88])  # 8 Byte
    paket_lang = baue_paket(bytes.fromhex("b2fd16aa"), 5, lang, 3)
    pruefe(zerlege_paket(paket_lang) is not None,
           "langes Paket bleibt strukturell gueltig")
    pruefe(mesh_key_aus_paket(paket_lang) is None,
           "bei zu langer Nutzlast wird ehrlich None gemeldet")

    if fehler:
        print("\n%d Fehler." % fehler)
    else:
        print("\nAlles gruen.")
    return fehler


def main(argumente):
    if argumente and argumente[0] == "--selbsttest":
        return selbsttest()
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
