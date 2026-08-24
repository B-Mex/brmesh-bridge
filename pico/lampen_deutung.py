"""Worte in Lampen-Nutzlasten uebersetzen - die gemeinsame Deutungsschicht.

Diese Datei laeuft an ZWEI Orten, unveraendert: auf dem Mac (fuer
lampen_steuern.py und die Selbsttests) und auf dem Pico W (fuer die
WLAN-Funkbruecke, bruecke_wlan.py). Deshalb bleibt sie bewusst im
MicroPython-tauglichen Teil der Sprache: keine pathlib, kein typing,
keine f-Strings, nur lampen_befehle als Import.

Wer hier etwas aendert, aendert beide Seiten zugleich - genau das ist
der Zweck. Eine zweite, "portierte" Fassung gaebe nur eine Stelle mehr,
an der die teuer bezahlten Fallen (BRG-Farbreihenfolge, An-Bit,
0-127-Kappung, eigener Weisskanal) unbemerkt zurueckkommen koennten.

Geprueft wird die Logik vom Selbsttest in lampen_steuern.py (der hierher
delegiert) und von bruecke_wlan_test.py.
"""

import lampen_befehle as lb

# Farbnamen, die immer gehen - eigene (z.B. aus farben.json auf dem Mac)
# kommen ueber den Parameter bekannte_farben dazu.
GRUNDFARBEN = {
    "rot": (255, 0, 0), "gruen": (0, 255, 0), "grün": (0, 255, 0),
    "blau": (0, 0, 255), "gelb": (255, 255, 0), "cyan": (0, 255, 255),
    "magenta": (255, 0, 255), "orange": (255, 90, 0),
    "violett": (140, 0, 255), "rosa": (255, 80, 140),
    "tuerkis": (0, 255, 160), "türkis": (0, 255, 160),
}


def _helligkeitsbefehl(text):
    """Prozentangabe -> Helligkeits-Nutzlast (ein Byte, OHNE An-Bit).

    Hier stecken zwei teuer bezahlte Erkenntnisse drin:

    **Kein An-Bit.** Ein Helligkeitsbyte mit gesetztem An-Bit (0x80)
    liest die Lampe als schlichtes "an" und wirft die Helligkeitsbits
    weg. Am 22.08.2026 mit der Kamera nachgemessen: 0x8a und 0xff
    ergaben beide 0.965 gemessene Helligkeit, 0x0a dagegen 0.802.
    Derselbe Wert wirkt also nur ohne An-Bit. Genau daran tat der
    Schieberegler in der Zentrale vorher nichts - er schickte
    lb.schalten() statt lb.helligkeit().

    **Untergrenze 1, nicht 0.** Eine Nutzlast aus einem einzelnen
    Nullbyte IST der Aus-Befehl. Bei 0 wuerde "hell 0" die Lampe
    ausschalten - eine Falle, denn danach steht der Regler auf einer
    Zahl, die Lampe aber im Aus. Wer ausschalten will, sagt "aus".
    """
    return lb.helligkeit(max(1, lb.prozent(float(text))))


def deute_befehl(worte, bekannte_farben=None):
    """Aus den Worten eines Befehls eine Nutzlast bauen.

    Reine Rechnung, damit sie ohne Funkbruecke pruefbar ist.
    Rueckgabe: (art, daten) oder (None, Fehlertext).
    """
    farben = dict(GRUNDFARBEN)
    for name, werte in (bekannte_farben or {}).items():
        farben[name.lower()] = (werte["rot"], werte["gruen"], werte["blau"])

    if not worte:
        return None, "kein Befehl angegeben"

    erstes = worte[0].lower()

    if erstes in ("an", "ein"):
        if len(worte) > 1:
            # Mit Prozentangabe ist das eine Helligkeitsangabe - und die
            # muss denselben Weg nehmen wie "hell", sonst verschluckt die
            # Lampe sie. Siehe _helligkeitsbefehl().
            try:
                return "an", _helligkeitsbefehl(worte[1])
            except ValueError:
                return None, "Helligkeit muss eine Zahl sein"
        return "an", lb.schalten(True, lb.HELLIGKEIT_MAX)
    if erstes == "aus":
        return "aus", lb.schalten(False)
    if erstes in ("hell", "helligkeit"):
        if len(worte) < 2:
            return None, "Aufruf: hell <prozent>"
        try:
            return "hell", _helligkeitsbefehl(worte[1])
        except ValueError:
            return None, "Helligkeit muss eine Zahl sein"
    if erstes in ("weiss", "weiß"):
        return "weiss", lb.weiss()
    if erstes in ("disko", "effekt", "party"):
        # Sonderfall: Der Effekt geht NICHT ueber fuer_raum(), weil der
        # Raum bei dieser Befehlsart in der Adresse steht. Der Absender
        # erkennt das an der Art "disko".
        #
        # Mit Zahl dahinter ("disko.30") ist das TEMPO gemeint. Achtung,
        # es laeuft verkehrt herum: **kleiner ist schneller**. Gemessen
        # am 23.08.2026: 0x02 gab 7 Farbwechsel in 12 s, 0x58 drei,
        # 0xC8 zwei. Wer die Zahl fuer "Prozent Geschwindigkeit" haelt,
        # baut sich einen Regler, der rueckwaerts laeuft.
        if len(worte) > 1:
            try:
                tempo = int(worte[1])
            except ValueError:
                return None, "Tempo muss eine Zahl sein (1-255, kleiner = schneller)"
            if not 1 <= tempo <= 255:
                return None, "Tempo muss zwischen 1 und 255 liegen"
            # Drittes Feld: die "Betriebsart" (zweites Datenbyte). Was
            # sie steuert, ist nicht entschluesselt - die App sendet
            # meist 0xC3. Sie ist hier ansprechbar, damit man es
            # ausmessen kann, statt zu raten.
            if len(worte) > 2:
                try:
                    art = int(worte[2])
                except ValueError:
                    return None, "Betriebsart muss eine Zahl sein (0-255)"
                if not 0 <= art <= 255:
                    return None, "Betriebsart muss zwischen 0 und 255 liegen"
                return "disko", lb.effekt(
                    lb.effekt_bauen(tempo=tempo, betriebsart=art))
            return "disko", lb.effekt(lb.effekt_bauen(tempo=tempo))
        return "disko", lb.effekt()

    # Drei Zahlen = eigene Farbe
    if len(worte) >= 3 and all(w.isdigit() for w in worte[:3]):
        r, g, b = (min(255, int(w)) for w in worte[:3])
        hell = lb.prozent(float(worte[3])) if len(worte) > 3 else 60
        # Weiss gehoert auf den eigenen Weisskanal, nicht auf RGB. Home
        # Assistant kennt diesen Kanal nicht und schickt beim Tippen in
        # die Mitte des Farbkreises 255/255/255 - daraus wird hier der
        # richtige Befehl. Ohne das leuchtet die Lampe gelbgruen, obwohl
        # in HA Weiss ausgewaehlt ist (am 23.08.2026 genau so passiert).
        if lb.ist_weiss_wunsch(r, g, b):
            return "weiss", lb.weiss(hell=hell)
        return "farbe", lb.farbe(r, g, b, hell=hell)

    if erstes in farben:
        r, g, b = farben[erstes]
        hell = lb.prozent(float(worte[1])) if len(worte) > 1 else 60
        if lb.ist_weiss_wunsch(r, g, b):
            return "weiss", lb.weiss(hell=hell)
        return "farbe", lb.farbe(r, g, b, hell=hell)

    return None, "unbekannt: %s" % worte[0]
