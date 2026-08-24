"""Mitgehoerte Funksprueche deuten - Mesh-Schluessel und Raumnummern.

Gemeinsame Datei wie `lampen_deutung.py`: Sie laeuft UNVERAENDERT auf
dem Mac und auf dem Pico. Deshalb bewusst MicroPython-tauglich (kein
pathlib, kein typing, keine f-Strings) und ohne Abhaengigkeit ausser
`fastcon`.

Zwei Kunststuecke stecken hier drin, und beide sind gegen echte
Mitschnitte geprueft:

**Den Mesh-Schluessel zurueckrechnen.** Die Nutzlast wird mit Nullen auf
zwoelf Byte aufgefuellt, und diese Fuellbytes werden mit dem Schluessel
XOR-verknuepft. Weil `0 XOR k == k` ist, steht der Schluessel im
Klartext im Paket. Damit daraus keine Raterei wird, baut
`fastcon.mesh_key_aus_paket` das Paket mit dem Fund komplett neu und
vergleicht Byte fuer Byte - nur bei exakter Uebereinstimmung gilt er.

**Die Raumnummer lesen.** Sie steht hinter dem Kopfbyte 0xA8 in der
Nutzlast, NICHT in der Adresse (die ist bei Raumbefehlen immer die
Mesh-Gruppe 42). Wer die Adresse fuer den Raum haelt, lernt bei jedem
Zimmer dieselbe Nummer an. Die Pruefsumme im entschluesselten Koerper
sichert ab, dass mit falschem Schluessel keine Nummer erfunden wird.
"""

import fastcon


def angleichen(advertisement):
    """Das erste AD-Feld auf den Flags-Typ normieren.

    Die Hersteller-App funkt dort einen Kurznamen (0x08), wir Flags
    (0x01). Fuer die Auswertung egal - aber ohne Angleichen erkennt die
    Zerlegung das Paket nicht wieder.
    """
    roh = bytearray(advertisement)
    if len(roh) > 1 and roh[1] == 0x08:
        roh[1] = 0x01
    return bytes(roh)


def mesh_key_finden(pakete):
    """Aus mitgehoerten Paketen den Schluessel zurueckrechnen.

    Rueckgabe: bytes der Laenge 4, oder None.
    """
    for paket in pakete:
        schluessel = fastcon.mesh_key_aus_paket(angleichen(bytes(paket)))
        if schluessel:
            return schluessel
    return None


def lies_befehl(advertisement, mesh_key):
    """Wer wurde angesprochen? dict oder None.

    Enthaelt "raum" (None bei Einzellampen), "lampe", "art", "daten".
    """
    zerlegt = fastcon.zerlege_paket(angleichen(bytes(advertisement)))
    if not zerlegt:
        return None

    koerper = bytearray(zerlegt["koerper_roh"])
    for j in range(4):
        koerper[j] ^= fastcon.STANDARD_SCHLUESSEL[j & 3]
    for j in range(12):
        koerper[4 + j] ^= mesh_key[j & 3]

    # Die Pruefsumme sagt, ob der Schluessel ueberhaupt passt.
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

    raum = None
    if len(daten) >= 2 and daten[0] == 0xA8:
        raum = daten[1]

    return {
        "raum": raum,
        "lampe": koerper[5],
        "art": koerper[4] & 0x0F,
        "daten": daten,
    }
