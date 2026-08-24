#!/usr/bin/env python3
"""Mitgehoerte Funksprueche auswerten - Mesh-Schluessel und Raumnummern.

Das ist der Teil der Einrichtung, der ohne fremde Hilfe sonst kaum zu
schaffen ist: Der **Mesh-Schluessel** der Lampen steht in keiner App
sichtbar herum. Die gaengigen Anleitungen verlangen ein Android-Geraet
und `adb logcat`.

Es geht auch ohne, und zwar aus jedem einzelnen mitgehoerten Paket: Die
Nutzlast wird mit Nullen auf zwoelf Byte aufgefuellt, und diese
Fuellbytes werden mit dem Schluessel XOR-verknuepft. Weil `0 XOR k == k`
ist, **steht der Schluessel im Klartext in den Fuellbytes**. Zur
Sicherheit wird das Paket mit dem gefundenen Schluessel komplett neu
gebaut und Byte fuer Byte verglichen - nur bei exakter Uebereinstimmung
gilt er als bewiesen.

Ebenso die **Raumnummer**: Sie steht im Funkspruch selbst, hinter dem
Kopfbyte 0xA8. Man muss die Lampe also nicht sehen, um sie anzulernen.

Reine Rechnung, ohne Hardware pruefbar:

    python3 tools/funk_lesen.py --selbsttest
"""

from __future__ import annotations

import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "pico"))

import fastcon  # noqa: E402  (Pfad muss vorher stehen)

# Unter dieser Hersteller-Kennung funken die Lampen.
KENNUNG_BRMESH = 0xFFF0


def lies_geraet_zeile(zeile: str) -> dict | None:
    """Eine `GERAET`-Zeile der Bruecke zerlegen.

    Format: `GERAET <adresse> <adresstyp> <rssi> <nutzlast-hex>`
    """
    teile = zeile.strip().split()
    if len(teile) < 5 or teile[0] != "GERAET":
        return None
    try:
        roh = bytes.fromhex(teile[4])
    except ValueError:
        return None
    return {
        "adresse": teile[1],
        "rssi": int(teile[3]),
        "roh": roh,
        "ist_lampe": _hat_kennung(roh, KENNUNG_BRMESH),
    }


def _hat_kennung(advertisement: bytes, kennung: int) -> bool:
    """Traegt das Advertisement die gesuchte Hersteller-Kennung?"""
    i, n = 0, len(advertisement)
    while i < n:
        laenge = advertisement[i]
        if laenge == 0 or i + 1 + laenge > n:
            break
        if advertisement[i + 1] == 0xFF and laenge >= 3:
            daten = advertisement[i + 2:i + 1 + laenge]
            if len(daten) >= 2 and (daten[0] | (daten[1] << 8)) == kennung:
                return True
        i += 1 + laenge
    return False


def _angleichen(advertisement: bytes) -> bytes:
    """Das erste AD-Feld auf unseren Flags-Typ normieren.

    Die Hersteller-App funkt dort einen Kurznamen (0x08), wir Flags
    (0x01). Fuer die Auswertung ist das gleichgueltig - aber ohne
    Angleichen erkennt die Zerlegung das eigene Paket nicht wieder.
    """
    roh = bytearray(advertisement)
    if len(roh) > 1 and roh[1] == 0x08:
        roh[1] = 0x01
    return bytes(roh)


def mesh_key_finden(pakete) -> str | None:
    """Aus mitgehoerten Paketen den Mesh-Schluessel zurueckrechnen.

    Rueckgabe: acht Hexziffern, oder None. Ein Schluessel gilt nur, wenn
    dasselbe Paket mit ihm bitgenau nachgebaut werden kann.
    """
    for paket in pakete:
        schluessel = fastcon.mesh_key_aus_paket(_angleichen(bytes(paket)))
        if schluessel:
            return schluessel.hex()
    return None


def lies_befehl(advertisement: bytes, mesh_key: bytes) -> dict | None:
    """Wer wurde angesprochen? Rueckgabe: dict oder None.

    Die Pruefsumme im entschluesselten Koerper sagt, ob der Schluessel
    ueberhaupt passt. Ohne diese Probe wuerde JEDES fremde Paket eine
    erfundene Raumnummer liefern - und man lernte Zimmer an, die es
    nicht gibt.
    """
    zerlegt = fastcon.zerlege_paket(_angleichen(bytes(advertisement)))
    if not zerlegt:
        return None

    koerper = bytearray(zerlegt["koerper_roh"])
    for j in range(4):
        koerper[j] ^= fastcon.STANDARD_SCHLUESSEL[j & 3]
    for j in range(12):
        koerper[4 + j] ^= mesh_key[j & 3]

    pruefsumme = 0
    for j in range(16):
        if j != 3:
            pruefsumme = (pruefsumme + koerper[j]) & 0xFF
    if pruefsumme != koerper[3]:
        return None

    laenge = ((koerper[4] >> 4) & 0x0F) - 1
    if laenge < 1 or laenge > 10:
        return None
    daten = bytes(koerper[6:6 + laenge])

    # Raumbefehle tragen das Kopfbyte 0xA8, die Raumnummer steht direkt
    # dahinter. Die Adresse im Paket ist dabei IMMER die Mesh-Gruppe 42 -
    # wer sie fuer die Raumnummer haelt, lernt bei jedem Zimmer dieselbe
    # Zahl an.
    raum = daten[1] if len(daten) >= 2 and daten[0] == 0xA8 else None

    return {
        "raum": raum,
        "lampe": koerper[5],
        "art": koerper[4] & 0x0F,
        "daten": daten.hex(),
    }


def selbsttest() -> int:
    fehler = 0

    def pruefe(bedingung, text, zusatz=""):
        nonlocal fehler
        if bedingung:
            print("  ok      %s" % text)
        else:
            print("  FEHLER  %s%s" % (text, "  [%s]" % zusatz if zusatz else ""))
            fehler += 1

    print("funk_lesen Selbsttest:")
    sys.path.insert(0, str(WURZEL / "pico"))
    import lampen_befehle as lb

    # Ein FREI ERFUNDENER Schluessel fuer die Rechnungen. Der echte
    # gehoert dem Besitzer der Lampen.
    schluessel_hex = "13579bdf"
    schluessel = bytes.fromhex(schluessel_hex)

    # Echte Mitschnitte sind der wertvollste Anker - aber ein
    # mitgeschnittenes Paket enthaelt den Mesh-Schluessel im Klartext.
    # Deshalb stehen sie nicht hier, sondern in `pico/mitschnitte.json`,
    # die nicht mitveroeffentlicht wird. Fehlt sie, wird das als LUECKE
    # gemeldet - nicht als bestanden.
    echt = [bytes.fromhex(m[1]) for m in fastcon.mitschnitte_laden()]
    if echt:
        erwartet = fastcon.mitschnitte_laden()[0][2]
        pruefe(mesh_key_finden(echt) == erwartet,
               "Mesh-Schluessel aus echten Mitschnitten zurueckgerechnet")
        pruefe(mesh_key_finden([echt[0]]) == erwartet,
               "ein einziges echtes Paket genuegt")
    else:
        print("  LUECKE  keine echten Mitschnitte hinterlegt "
              "(pico/mitschnitte.json) - eigene anlegen mit "
              "tools/anker_erzeugen.py")

    # Auch ohne echte Mitschnitte muss die Rueckrechnung an selbst
    # gebauten Paketen funktionieren.
    import lampen_befehle as _lb
    selbst = fastcon.baue_paket(schluessel, 1, _lb.farbe(255, 0, 0), 5)
    pruefe(mesh_key_finden([selbst]) == schluessel_hex,
           "Schluessel wird aus einem selbst gebauten Paket zurueckgerechnet",
           str(mesh_key_finden([selbst])))

    # Fremde Pakete duerfen keinen Schluessel behaupten.
    apple = bytes.fromhex("02011a0dff4c001608002941ed036d6f30")
    pruefe(mesh_key_finden([apple]) is None,
           "aus einem fremden Advertisement wird kein Schluessel behauptet")
    pruefe(mesh_key_finden([]) is None, "ohne Pakete kommt None")

    # Ein gekipptes Byte muss auffallen - der Nachbau stimmt dann nicht.
    kaputt = bytearray(selbst)
    kaputt[20] ^= 0x01
    pruefe(mesh_key_finden([bytes(kaputt)]) is None,
           "ein verfaelschtes Paket liefert keinen Schluessel")

    # Raumnummern lesen - der Kern des Anlernens.
    for raum in (1, 3, 8, 200):
        paket = fastcon.baue_paket(schluessel, lb.GRUPPE,
                                   lb.fuer_raum(raum, lb.schalten(True, 0)),
                                   77, art=3)
        gelesen = lies_befehl(paket, schluessel)
        pruefe(gelesen is not None and gelesen["raum"] == raum,
               "Raum %d wird aus dem Funkspruch gelesen" % raum, str(gelesen))
        pruefe(gelesen is not None and gelesen["art"] == 3,
               "  und die Befehlsart ist 3 (Raum), nicht 2 (Einzellampe)")
        pruefe(gelesen is not None and gelesen["lampe"] == lb.GRUPPE,
               "  die Adresse bleibt die Mesh-Gruppe %d" % lb.GRUPPE)

    # Ein Einzellampenbefehl hat KEINE Raumnummer.
    einzeln = fastcon.baue_paket(schluessel, 1, lb.farbe(255, 0, 0), 78)
    gelesen = lies_befehl(einzeln, schluessel)
    pruefe(gelesen is not None and gelesen["raum"] is None,
           "ein Befehl an eine einzelne Lampe traegt keine Raumnummer",
           str(gelesen))

    # Falscher Schluessel darf nichts erfinden.
    pruefe(lies_befehl(selbst, bytes.fromhex("aabbccdd")) is None,
           "mit falschem Schluessel wird keine Nummer behauptet")
    pruefe(lies_befehl(apple, schluessel) is None,
           "aus einem fremden Paket wird keine Lampe gelesen")

    # GERAET-Zeilen zerlegen
    zeile = "GERAET aabbccddeeff 0 -60 " + selbst.hex()
    gelesen = lies_geraet_zeile(zeile)
    pruefe(gelesen is not None and gelesen["rssi"] == -60,
           "eine GERAET-Zeile wird zerlegt", str(gelesen and gelesen["rssi"]))
    pruefe(gelesen is not None and gelesen["ist_lampe"],
           "und als Lampe erkannt (Kennung 0x%04X)" % KENNUNG_BRMESH)
    pruefe(lies_geraet_zeile("OK scan fertig 3 Funde") is None,
           "eine gewoehnliche Antwortzeile ist kein Geraet")
    pruefe(lies_geraet_zeile("GERAET zz 0 -60 nixhex") is None,
           "eine kaputte Zeile ergibt None statt eines halben Geraets")
    pruefe(lies_geraet_zeile("GERAET aabb 0 -60 " + apple.hex())["ist_lampe"]
           is False, "ein fremdes Geraet gilt nicht als Lampe")

    if fehler:
        print("\n%d Fehler." % fehler)
    else:
        print("\nAlles gruen.")
    return 1 if fehler else 0


if __name__ == "__main__":
    if "--selbsttest" in sys.argv[1:]:
        sys.exit(selbsttest())
    print(__doc__)
