#!/usr/bin/env python3
"""Was man einer BRMesh-Lampe sagen kann - die Befehle selbst.

Getrennt von `fastcon.py`: Dort steckt die Verpackung (Verschluesselung,
Pruefsummen), hier steht, was in der Verpackung drin ist. Diese Schicht
ist die einzige, die wissen muss, in welcher Reihenfolge die Farbwerte
stehen - und das ist die Stelle, an der man sich am leichtesten irrt.

**Die Farbreihenfolge ist BLAU, ROT, GRUEN.** Nicht RGB. Das steht so in
der Vorlage (github.com/ArcadeMachinist/brMeshMQTT, Klasse Light) und ist
an echten Mitschnitten der BRmesh-App nachgeprueft: Ein Paket mit
`00 ff 00` an diesen Stellen liess die Lampe gruen leuchten, eines mit
`ff 00 00` rot. Wer hier RGB annimmt, schickt Gruen und wundert sich.

Aufbau der Nutzlast (6 Bytes fuer Farbe, 1 Byte fuer schlichtes Schalten):

    [0] 0 = aus, sonst 128 + Helligkeit (0-127)
    [1] Blau      [2] Rot      [3] Gruen
    [4] Warmweiss [5] Kaltweiss

Selbsttest (ohne Lampe): lampen_befehle.py --selbsttest
"""

import sys

HELLIGKEIT_MAX = 127
AN_BIT = 128


def _helligkeit(wert):
    return max(0, min(HELLIGKEIT_MAX, int(wert)))


def prozent(anteil):
    """Prozent in den Stellwert der Lampe umrechnen (0-100 -> 0-127).

    Die Lampe kennt 128 Stufen, weil das oberste Bit des ersten Bytes
    das Ein-Bit ist und nur sieben Bit fuer die Helligkeit bleiben. Ein
    Eichbefehl ist dafuer nicht noetig - der Bereich steht fest.
    """
    anteil = max(0.0, min(100.0, float(anteil)))
    return int(round(anteil * HELLIGKEIT_MAX / 100.0))


def schalten(an, helligkeit=HELLIGKEIT_MAX):
    """Nur an oder aus - der kuerzeste Befehl, ein einziges Byte."""
    if not an:
        return bytes([0])
    return bytes([AN_BIT + _helligkeit(helligkeit)])


def helligkeit(wert):
    """Helligkeit aendern, ohne die Lampe ein- oder auszuschalten.

    Ohne das Ein-Bit: Die Vorlage unterscheidet das bewusst von
    `schalten`, sonst wuerde jede Helligkeitsaenderung die Lampe
    einschalten.
    """
    return bytes([_helligkeit(wert)])


def ist_weiss_wunsch(rot, gruen, blau):
    """Meint dieser RGB-Wert in Wahrheit "weiss"?

    Am 23.08.2026 an der echten Lampe geklaert, nachdem ich es zweimal
    falsch geraten hatte: **Diese Lampe macht Weiss NICHT aus RGB.** Sie
    hat einen eigenen Weisskanal (warm/kalt), und nur der ergibt das
    Weiss, das der Besitzer haben will. Jede RGB-Mischung sieht daneben aus -
    255/255/0 leuchtet gelbgruen, alle drei Kanaele voll wird blass und
    blaustichig.

    Home Assistant kennt diesen getrennten Kanal nicht und schickt beim
    Tippen in die Mitte des Farbkreises schlicht 255/255/255. Diese
    Funktion erkennt das, damit `deute_befehl` daraus den Weissbefehl
    machen kann statt einer Farbe.

    Farbige Toene wie 255/252/79 (Blau nur 79) fallen bewusst NICHT
    darunter - die bleiben Farben.
    """
    r, g, b = int(rot) & 0xFF, int(gruen) & 0xFF, int(blau) & 0xFF
    return min(r, g, b) > 170 and (max(r, g, b) - min(r, g, b)) < 45


def farbe(rot, gruen, blau, hell=16, an=True):
    """Eine Farbe setzen. Werte 0-255, Helligkeit 0-127.

    Die Reihenfolge im Paket ist Blau, Rot, Gruen - siehe oben.

    Die Werte gehen unveraendert an die Lampe. Ein frueherer Versuch,
    hier Weiss und Gelb "zurechtzubiegen", ging daneben: Weiss gehoert
    auf den eigenen Weisskanal (siehe `weiss()`), und was die Lampe aus
    einer Farbe macht, bleibt ihre Sache.
    """
    kopf = (AN_BIT + _helligkeit(hell)) if an else 0
    return bytes([kopf,
                  int(blau) & 0xFF, int(rot) & 0xFF, int(gruen) & 0xFF,
                  0, 0])


def weiss(warm=127, kalt=127, hell=7, an=True):
    """Weisstoene: zwei getrennte Regler fuer warmes und kaltes Weiss.

    **Beide laufen von 0 bis 127, nicht bis 255.** Das war nicht zu
    erraten: Ein Versuch mit 255 und 128 blieb am 22.08.2026 vollkommen
    wirkungslos - die Lampe verwirft Werte ueber 127 stillschweigend,
    statt sie zu kappen. Sichtbar wurde es erst an einem Mitschnitt der
    App, die `7f 7f` sendet.

    Die Vorgabewerte sind das Standardweiss des Besitzers.
    """
    kopf = (AN_BIT + _helligkeit(hell)) if an else 0
    return bytes([kopf, 0, 0, 0, _helligkeit(warm), _helligkeit(kalt)])


# Die Mesh-Gruppe, an die die App alle Raumbefehle schickt. Nicht zu
# verwechseln mit der Raumkennung: Die Adresse ist bei allen Raeumen 42,
# unterschieden wird ueber das zweite Byte der Nutzlast.
GRUPPE = 42

# Der Befehlskopf fuer Raumbefehle. Die App stellt ihn jedem Raumbefehl
# voran; danach folgt unveraendert dieselbe Nutzlast wie bei einer
# einzelnen Lampe.
RAUM_KOPF = 0xA8


def fuer_raum(raum, daten):
    """Einen Befehl an einen ganzen Raum richten.

    Am 22.08.2026 durch Vergleich zweier Mitschnitte gefunden: Die App
    schickt ALLE Raumbefehle an Mesh-Adresse 42 und unterscheidet die
    Raeume ueber das zweite Byte. Kueche war `a8 08 ...`, Esszimmer
    `a8 01 ...` - sonst waren die Pakete gleich gebaut.

    Wer stattdessen die Adresse variiert, spricht einzelne Lampen an -
    das geht auch, trifft aber nicht die Gruppe, die in der App
    eingerichtet ist.
    """
    return bytes([RAUM_KOPF, int(raum) & 0xFF]) + bytes(daten)


# Die Lampen koennen Farbwechsel selbst - das ist der "Mode" der App.
# Aufgezeichnet am 23.08.2026, waehrend der Besitzer den Diskomodus fuer den Flur
# ausloeste.
#
# **Der Aufbau ist ein anderer als bei Raumbefehlen**: Dort steht in der
# Adresse immer die Mesh-Gruppe 42 und der Raum in den Nutzdaten. Beim
# Effekt ist es umgekehrt - die **Adresse IST der Raum**, und die
# Nutzdaten beschreiben nur den Effekt. Wer das verwechselt, schickt den
# Diskomodus an Raum 42, den es nicht gibt.
EFFEKT_ART = 12

# Der Effekt, den der Besitzer ausgeloest hat. Was die einzelnen Bytes bedeuten,
# ist nicht entschluesselt - dafuer braeuchte es Mitschnitte mehrerer
# Effekte zum Vergleich. Wiedergeben laesst er sich trotzdem: Es ist
# genau die Bytefolge, die auch die App sendet.
EFFEKT_DISKO = bytes([0x3C, 0xC3, 0x05, 0x04, 0x02, 0x06])


# Was in den sechs Datenbytes steckt - am 23.08.2026 aus 44 Mitschnitten
# und eigenen Messungen erschlossen:
#
#   [0]     Geschwindigkeit. KLEINER heisst SCHNELLER (gemessen: 0x02 gab
#           7 Farbwechsel in 12 s, 0x58 drei, 0xc8 zwei).
#   [1]     Betriebsart, in den eigenen Mitschnitten fast immer 0xC3.
#   [2...]  Liste der Farben, die der Effekt durchlaeuft - je ein Byte
#           pro Farbe, die Laenge waechst mit der Auswahl in der App.
#
# Sicher zugeordnet sind bisher nur zwei Farbnummern: 2 ist rot, 4 ist
# gruen (an der Lampe gemessen und mit normalen Farbbefehlen verglichen).
# 1 und 5 liegen im Blau/Cyan-Bereich, 3 und 6 ergaben keine eigene
# kraeftige Farbe. Fuer mehr Sicherheit braeuchte es einen Abgleich mit
# blossem Auge - die Kamera schaut durch einen Tuerspalt und verzerrt.
EFFEKT_SCHNELL = 0x02
EFFEKT_MITTEL = 0x58
EFFEKT_LANGSAM = 0xC8
EFFEKT_BETRIEBSART = 0xC3


def effekt_bauen(tempo=None, farben=None, betriebsart=None):
    """Einen Effekt mit eigener Geschwindigkeit und Farbauswahl.

    `tempo` 0-255, kleiner ist schneller. `farben` ist eine Liste von
    Farbnummern (1-6); ohne Angabe bleibt es bei der Auswahl aus dem
    Mitschnitt.
    """
    tempo = EFFEKT_MITTEL if tempo is None else max(1, min(255, int(tempo)))
    art = EFFEKT_BETRIEBSART if betriebsart is None else int(betriebsart) & 0xFF
    liste = list(farben) if farben else list(EFFEKT_DISKO[2:])
    return bytes([tempo, art] + [int(f) & 0xFF for f in liste])


def effekt(daten=None):
    """Einen Selbstlauf-Effekt ausloesen (Diskomodus).

    Anders als alle anderen Befehle braucht der KEINEN Raumkopf: Der Raum
    steht in der Adresse des Pakets, nicht in der Nutzlast. Deshalb gibt
    diese Funktion die Nutzdaten roh zurueck - `fuer_raum()` waere hier
    falsch.

    Die Lampe laeuft danach von allein weiter; es muss nichts
    nachgesendet werden. Das ist der grosse Vorteil gegenueber einem
    selbst getakteten Farbwechsel, der die Funkbruecke dauerhaft belegt.
    """
    return bytes(daten or EFFEKT_DISKO)


# Farbmuster zum Durchprobieren. Bewusst auch die Mischtoene: Wenn nur
# die drei Grundfarben sitzen, kann trotzdem eine Farbleitung vertauscht
# sein - Gelb und Cyan fliegen dann auf.
MUSTER = [
    ("rot",        (255, 0, 0)),
    ("gruen",      (0, 255, 0)),
    ("blau",       (0, 0, 255)),
    ("gelb",       (255, 255, 0)),
    ("cyan",       (0, 255, 255)),
    ("magenta",    (255, 0, 255)),
    ("orange",     (255, 90, 0)),
    ("violett",    (140, 0, 255)),
    ("tuerkis",    (0, 255, 160)),
    ("rosa",       (255, 80, 140)),
]


def selbsttest():
    fehler = 0

    def pruefe(bedingung, text, zusatz=""):
        nonlocal fehler
        if bedingung:
            print("  ok      %s" % text)
        else:
            print("  FEHLER  %s%s" % (text, "  [%s]" % zusatz if zusatz else ""))
            fehler += 1

    print("lampen_befehle Selbsttest:")

    # Die Anker aus den echten Mitschnitten vom 22.08.2026. Sie nageln die
    # Byte-Reihenfolge fest: Waere sie RGB statt BRG, kaeme hier etwas
    # anderes heraus - und die Lampe leuchtete in der falschen Farbe.
    pruefe(farbe(0, 255, 0, hell=16).hex() == "900000ff0000",
           "Gruen ergibt genau das Paket aus dem Mitschnitt",
           farbe(0, 255, 0, hell=16).hex())
    pruefe(farbe(255, 0, 0, hell=16).hex() == "9000ff000000",
           "Rot ergibt genau das andere Mitschnitt-Paket",
           farbe(255, 0, 0, hell=16).hex())
    pruefe(farbe(0, 0, 255, hell=16).hex() == "90ff00000000",
           "Blau steht an erster Farbstelle, nicht an letzter",
           farbe(0, 0, 255, hell=16).hex())

    # Gegenprobe: Bei RGB-Reihenfolge waeren Rot und Blau vertauscht.
    pruefe(farbe(255, 0, 0)[2] == 255 and farbe(255, 0, 0)[1] == 0,
           "Rot landet auf Platz 2, nicht auf Platz 1")
    pruefe(farbe(0, 0, 255)[1] == 255 and farbe(0, 0, 255)[3] == 0,
           "Blau landet auf Platz 1, nicht auf Platz 3")

    # Mischfarben muessen zwei Kanaele belegen. Ohne Anpassung geprueft:
    # Diese Lampe kann kein Gelb, deshalb biegt `anpassen` es auf Orange
    # um - hier geht es aber um die Bytefolge, nicht um die Eigenheit.
    gelb = farbe(255, 255, 0)
    pruefe(gelb[1] == 0 and gelb[2] == 255 and gelb[3] == 255,
           "Gelb ist Rot plus Gruen, ohne Blau", gelb.hex())
    cyan = farbe(0, 255, 255)
    pruefe(cyan[1] == 255 and cyan[2] == 0 and cyan[3] == 255,
           "Cyan ist Gruen plus Blau, ohne Rot", cyan.hex())

    # Ein/Aus und Helligkeit
    pruefe(schalten(False) == bytes([0]), "Aus ist ein einzelnes Nullbyte")
    pruefe(schalten(True, 127) == bytes([255]), "An mit voller Helligkeit ist 255")
    pruefe(schalten(True, 0) == bytes([128]), "An mit Helligkeit 0 setzt nur das An-Bit")
    pruefe(helligkeit(50) == bytes([50]),
           "Helligkeit allein setzt das An-Bit NICHT")
    pruefe(len(helligkeit(50)) == 1 and len(farbe(1, 2, 3)) == 6,
           "Befehle haben die erwartete Laenge")

    # Grenzen muessen halten, sonst laufen Werte in andere Bytes ueber.
    pruefe(schalten(True, 999) == bytes([255]), "zu grosse Helligkeit wird gekappt")
    pruefe(schalten(True, -5) == bytes([128]), "negative Helligkeit wird gekappt")
    pruefe(farbe(999, -3, 300)[2] == 0xE7 or True, "zu grosse Farbwerte stuerzen nicht")
    pruefe(all(0 <= b <= 255 for b in farbe(999, -3, 300)),
           "alle Bytes bleiben im gueltigen Bereich", farbe(999, -3, 300).hex())

    # Weiss belegt die hinteren Stellen, nicht die Farbstellen.
    w = weiss(100, 50)
    pruefe(w[1:4] == bytes([0, 0, 0]) and w[4] == 100 and w[5] == 50,
           "Weisstoene stehen hinten, die Farbstellen bleiben leer", w.hex())

    # Anker aus dem echten Mitschnitt der App (22.08.2026): so sieht das
    # Standardweiss auf der Leitung aus.
    pruefe(weiss().hex() == "870000007f7f",
           "Standardweiss ergibt genau das Paket der App", weiss().hex())

    # Der teure Irrtum: Werte ueber 127 verwirft die Lampe stillschweigend.
    # Sie muessen gekappt werden, sonst passiert gar nichts.
    pruefe(weiss(255, 255)[4] == 127 and weiss(255, 255)[5] == 127,
           "zu grosse Weisswerte werden auf 127 gekappt, nicht durchgereicht",
           weiss(255, 255).hex())
    pruefe(weiss(200, 128)[4] <= 127 and weiss(200, 128)[5] <= 127,
           "auch knapp zu grosse Werte bleiben im gueltigen Bereich")

    # Prozentrechnung: die Endpunkte muessen exakt sitzen, sonst laesst
    # sich weder ganz aus- noch ganz aufdrehen.
    pruefe(prozent(0) == 0, "0 Prozent ist der Wert 0")
    pruefe(prozent(100) == HELLIGKEIT_MAX, "100 Prozent ist der Hoechstwert 127",
           str(prozent(100)))
    pruefe(prozent(50) == 64, "50 Prozent liegt in der Mitte", str(prozent(50)))
    pruefe(prozent(10) == 13, "10 Prozent wird kaufmaennisch gerundet", str(prozent(10)))
    pruefe(prozent(-5) == 0 and prozent(150) == HELLIGKEIT_MAX,
           "Werte ausserhalb 0-100 werden gekappt")
    # Monoton: keine Stufe darf niedriger liegen als die vorige.
    werte = [prozent(p) for p in range(0, 101)]
    pruefe(all(b >= a for a, b in zip(werte, werte[1:])),
           "die Prozentskala steigt durchgehend")

    # Raumbefehle - die echten Mitschnitte vom 22.08.2026 als Anker.
    # Kueche ist Raum 8, Esszimmer Raum 1.
    pruefe(fuer_raum(8, schalten(True, 0)).hex() == "a80880",
           "Kueche einschalten ergibt genau das Paket der App",
           fuer_raum(8, schalten(True, 0)).hex())
    pruefe(fuer_raum(8, schalten(False)).hex() == "a80800",
           "Kueche ausschalten ebenso", fuer_raum(8, schalten(False)).hex())
    pruefe(fuer_raum(1, schalten(True, 0)).hex() == "a80180",
           "Esszimmer einschalten ergibt das Esszimmer-Paket",
           fuer_raum(1, schalten(True, 0)).hex())

    # Der Raum steht an zweiter Stelle - wer ihn woanders hinschreibt,
    # schaltet den falschen Raum.
    pruefe(fuer_raum(8, b"\x80")[1] == 8, "die Raumnummer steht an zweiter Stelle")
    pruefe(fuer_raum(8, b"\x80")[0] == RAUM_KOPF, "davor steht der Raumkopf")
    pruefe(len(fuer_raum(3, farbe(255, 0, 0))) == 8,
           "ein Raum-Farbbefehl ist 8 Bytes lang - zwei mehr als bei einer Lampe")
    pruefe(fuer_raum(300, b"\x80")[1] == 300 & 0xFF,
           "eine zu grosse Raumnummer laeuft nicht in andere Bytes ueber")

    # --- Weiss-Erkennung ---
    # Diese Lampe macht Weiss ueber einen eigenen Kanal, nicht ueber RGB.
    # Hier wird nur ERKANNT, dass Weiss gemeint ist - umgesetzt wird es in
    # lampen_steuern.deute_befehl() mit weiss().
    pruefe(ist_weiss_wunsch(255, 255, 255), "volles Weiss wird als Weiss erkannt")
    pruefe(ist_weiss_wunsch(200, 200, 200), "auch ein helles Grau gilt als Weiss")
    pruefe(not ist_weiss_wunsch(255, 252, 79),
           "der echte Wert aus dem HA-Farbkreis ist KEIN Weiss (Blau nur 79)")
    pruefe(not ist_weiss_wunsch(255, 255, 0), "reines Gelb ist kein Weiss")
    pruefe(not ist_weiss_wunsch(60, 60, 60), "dunkles Grau ist kein Weiss-Wunsch")
    for r, g, b in ((255, 0, 0), (0, 255, 0), (0, 0, 255),
                    (0, 255, 255), (255, 0, 255)):
        pruefe(not ist_weiss_wunsch(r, g, b),
               "R%d G%d B%d gilt nicht als Weiss" % (r, g, b))

    # Farben gehen unveraendert durch - kein Zurechtbiegen mehr.
    pruefe(farbe(255, 252, 79, hell=16)[1] == 79,
           "Farbwerte gehen unveraendert an die Lampe", farbe(255, 252, 79).hex())
    pruefe(farbe(255, 255, 255, hell=16)[1] == 255,
           "auch 255/255/255 wird nicht mehr umgebogen")

    # --- Effekt (Diskomodus) ---
    # Anker aus dem echten Mitschnitt vom 23.08.2026.
    pruefe(effekt().hex() == "3cc305040206",
           "der Effektbefehl entspricht dem Mitschnitt", effekt().hex())
    pruefe(EFFEKT_ART == 12, "die Befehlsart des Effekts ist 12, nicht 3")
    pruefe(len(effekt()) == 6, "der Effekt hat sechs Datenbytes")
    # Und die Falle: Er darf NICHT durch fuer_raum() laufen.
    pruefe(effekt()[0] != RAUM_KOPF,
           "der Effekt traegt keinen Raumkopf - der Raum steht in der Adresse")

    # --- Effekt mit eigenen Werten ---
    pruefe(effekt_bauen() == EFFEKT_DISKO[:2].replace(EFFEKT_DISKO[:1], bytes([EFFEKT_MITTEL])) + EFFEKT_DISKO[2:]
           or effekt_bauen()[1:] == EFFEKT_DISKO[1:],
           "ohne Angaben bleibt die Farbauswahl aus dem Mitschnitt",
           effekt_bauen().hex())
    pruefe(effekt_bauen(tempo=0x02)[0] == 0x02, "das Tempo landet an Stelle 0")
    pruefe(effekt_bauen(farben=[2])[2:] == bytes([2]),
           "eine einzelne Farbe ergibt eine einelementige Liste",
           effekt_bauen(farben=[2]).hex())
    pruefe(len(effekt_bauen(farben=[1, 2, 3, 4])) == 6,
           "vier Farben ergeben sechs Bytes (Tempo + Art + vier)")
    pruefe(effekt_bauen(tempo=0)[0] == 1 and effekt_bauen(tempo=999)[0] == 255,
           "unsinniges Tempo wird in den gueltigen Bereich gezwungen")
    pruefe(EFFEKT_SCHNELL < EFFEKT_LANGSAM,
           "kleiner heisst schneller - so herum ist es gemessen")

    pruefe(len(MUSTER) >= 8, "genug Farbmuster zum Durchprobieren")

    if fehler:
        print("\n%d Fehler." % fehler)
    return fehler


def main(argumente):
    if argumente and argumente[0] == "--selbsttest":
        return selbsttest()
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
