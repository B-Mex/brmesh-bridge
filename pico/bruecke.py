"""Funkbruecke auf dem Raspberry Pi Pico W.

Der Mac darf keine eigenen Bluetooth-Rundrufe senden (macOS erlaubt
Programmen keine eigenen Herstellerdaten). Dieses Programm macht genau
das fuer ihn: Es nimmt ueber die USB-Verbindung Befehle entgegen und
funkt sie als Rundruf hinaus. Damit lassen sich BRMesh-Lampen und
aehnliche Rundruf-Geraete vom Mac aus schalten.

Bewusst DUMM gehalten: Diese Schicht kennt kein Lampenprotokoll, sie
sendet nur, was ihr gesagt wird. Das Zusammenbauen der Pakete passiert
auf dem Mac - dort laesst es sich testen, versionieren und aendern,
ohne den Pico neu zu bespielen.

Befehle (eine Zeile, mit Zeilenumbruch abschliessen):

    PING                  -> PONG <version>
    SENDE <hex> [<ms>]    -> OK gesendet <n> Bytes fuer <ms> ms
    STOPP                 -> OK gestoppt
    SCAN [<ms>]           -> je Fund eine GERAET-Zeile, dann OK
    LED AN | LED AUS      -> OK (zum Sehen, ob die Bruecke lebt)

Antwort ist immer eine Zeile, die mit OK oder FEHLER beginnt. Einzige
Ausnahme ist SCAN: davor stehen die GERAET-Zeilen, abgeschlossen wird
trotzdem mit OK.
"""

import binascii
import bluetooth
import machine
import sys
import time

VERSION = "1.1"
MAX_ADV_BYTES = 31          # Grenze eines BLE-Rundrufs
SENDE_GRENZE_MS = 30000     # laenger als 30s wird nicht gefunkt
SCAN_GRENZE_MS = 30000      # dasselbe Mass beim Zuhoeren
MAX_FUNDE = 60              # Deckel gegen volle Wohnungen und wenig RAM

led = machine.Pin("LED", machine.Pin.OUT)
ble = bluetooth.BLE()
ble.active(True)

_sendet_bis = 0             # Zeitpunkt, zu dem der Rundruf endet (ms)
_funde = {}                 # (Adresse, Nutzlast) -> (Adresstyp, RSSI)
_scan_laeuft = False


def antwort(text):
    sys.stdout.write(text + "\n")


def sende(hexdaten, dauer_ms):
    global _sendet_bis
    try:
        roh = binascii.unhexlify(hexdaten)
    except Exception:
        return "FEHLER hex nicht lesbar"
    if not roh:
        return "FEHLER leere Daten"
    if len(roh) > MAX_ADV_BYTES:
        return "FEHLER zu lang: %d Bytes, hoechstens %d" % (len(roh), MAX_ADV_BYTES)
    if dauer_ms <= 0 or dauer_ms > SENDE_GRENZE_MS:
        return "FEHLER Dauer muss zwischen 1 und %d ms liegen" % SENDE_GRENZE_MS

    # 20 ms Intervall: dieselbe Groessenordnung, die die Handy-Apps
    # nutzen. Ein Rundruf-Empfaenger hoert nicht durchgehend zu, deshalb
    # wird eine Weile lang wiederholt gesendet.
    ble.gap_advertise(20000, adv_data=roh, connectable=False)
    _sendet_bis = time.ticks_add(time.ticks_ms(), dauer_ms)
    return "OK gesendet %d Bytes fuer %d ms" % (len(roh), dauer_ms)


def _scan_irq(ereignis, daten):
    global _scan_laeuft
    if ereignis == 5:                     # _IRQ_SCAN_RESULT
        adr_typ, adr, _art, rssi, nutzlast = daten
        # adr und nutzlast sind nur waehrend dieses Aufrufs gueltig -
        # ohne bytes() haetten wir hinterher Datenmuell in der Liste.
        schluessel = (bytes(adr), bytes(nutzlast))
        if schluessel in _funde or len(_funde) < MAX_FUNDE:
            _funde[schluessel] = (adr_typ, rssi)
    elif ereignis == 6:                   # _IRQ_SCAN_DONE
        _scan_laeuft = False


def scannen(dauer_ms):
    global _scan_laeuft
    if dauer_ms <= 0 or dauer_ms > SCAN_GRENZE_MS:
        return "FEHLER Dauer muss zwischen 1 und %d ms liegen" % SCAN_GRENZE_MS

    _funde.clear()
    _scan_laeuft = True
    ble.irq(_scan_irq)
    # Fenster genauso gross wie das Intervall: durchgehend zuhoeren.
    # Mit Luecken dazwischen entgehen uns kurze Rundrufe - und genau
    # die senden die Lampen.
    ble.gap_scan(dauer_ms, 30000, 30000, False)

    # Nicht auf das Ende-Signal allein verlassen: bliebe es aus,
    # haenge die Bruecke fuer immer.
    ende = time.ticks_add(time.ticks_ms(), dauer_ms + 2000)
    while _scan_laeuft and time.ticks_diff(ende, time.ticks_ms()) > 0:
        time.sleep_ms(50)
    try:
        ble.gap_scan(None)
    except Exception:
        pass
    _scan_laeuft = False

    # Erst hier ausgeben, nie im IRQ: dort ist fuer Textausgabe kein
    # Platz. Die Bruecke deutet nichts - was die Bytes bedeuten,
    # entscheidet der Mac.
    for (adr, nutzlast), (adr_typ, rssi) in _funde.items():
        antwort("GERAET %s %d %d %s" % (
            binascii.hexlify(adr).decode(), adr_typ, rssi,
            binascii.hexlify(nutzlast).decode()))
    anzahl = len(_funde)
    _funde.clear()
    return "OK scan fertig %d Funde" % anzahl


def stoppen():
    global _sendet_bis
    ble.gap_advertise(None)
    _sendet_bis = 0
    return "OK gestoppt"


def bearbeite(zeile):
    teile = zeile.strip().split()
    if not teile:
        return None
    befehl = teile[0].upper()

    if befehl == "PING":
        return "OK PONG %s" % VERSION
    if befehl == "SENDE":
        if len(teile) < 2:
            return "FEHLER Aufruf: SENDE <hex> [<ms>]"
        dauer = 1000
        if len(teile) > 2:
            try:
                dauer = int(teile[2])
            except ValueError:
                return "FEHLER Dauer ist keine Zahl"
        return sende(teile[1], dauer)
    if befehl == "SCAN":
        dauer = 4000
        if len(teile) > 1:
            try:
                dauer = int(teile[1])
            except ValueError:
                return "FEHLER Dauer ist keine Zahl"
        return scannen(dauer)
    if befehl == "STOPP":
        return stoppen()
    if befehl == "LED":
        if len(teile) > 1 and teile[1].upper() == "AN":
            led.on()
            return "OK LED an"
        led.off()
        return "OK LED aus"
    return "FEHLER unbekannter Befehl: %s" % befehl


antwort("BEREIT Bruecke %s" % VERSION)

while True:
    try:
        zeile = sys.stdin.readline()
        if not zeile:
            time.sleep_ms(20)
        else:
            ergebnis = bearbeite(zeile)
            if ergebnis:
                antwort(ergebnis)
        # Rundruf von selbst beenden, wenn die Zeit um ist. Ohne das
        # wuerde die Bruecke ewig weiterfunken, falls der Mac sich
        # zwischendurch verabschiedet.
        if _sendet_bis and time.ticks_diff(_sendet_bis, time.ticks_ms()) <= 0:
            stoppen()
    except KeyboardInterrupt:
        stoppen()
        raise
    except Exception as fehler:
        antwort("FEHLER %s" % fehler)
