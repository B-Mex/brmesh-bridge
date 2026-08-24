"""Umrechnung zwischen Home Assistant und der Bruecke - reine Rechnung.

Bewusst OHNE Home-Assistant-Importe: So laesst sich genau der Teil, in
dem die teuren Fallen stecken, ohne laufendes Home Assistant pruefen
(`tests/test_befehle.py`). Alles, was hier falsch ist, leuchtet spaeter
in der falschen Farbe oder gar nicht.

Die Bruecke nimmt benannte Befehle entgegen, nie rohe Pakete. Ein
Befehl ist eine Kette aus Punkten:

    an              einschalten, volle Helligkeit
    aus             ausschalten
    hell.40         auf 40 Prozent dimmen, OHNE ein-/auszuschalten
    255.128.0       eine Farbe (Rot, Gruen, Blau)
    255.128.0.40    dieselbe Farbe mit 40 Prozent Helligkeit
    weiss           der eigene Weisskanal der Lampe
    disko           der Effekt, den die Lampe selbst weiterfuehrt

Die vier Fallen, die diese Datei abfaengt:

1. **Skalen.** Home Assistant rechnet 0-255, die Lampe 0-127, das
   Argument dazwischen laeuft in Prozent.
2. **Helligkeit ohne Ein-Bit.** Ein Helligkeitsbefehl darf die Lampe
   nicht mit-einschalten - das erledigt die Bruecke, indem "hell.X"
   ein anderes Byte baut als "an". Hier heisst das: Helligkeit und
   Farbe getrennt halten und die Helligkeit IMMER mitschicken, wenn
   eine Farbe gesetzt wird (sonst greift der Festwert der Bruecke).
3. **Untergrenze 1.** Prozent 0 waere an der Lampe der Aus-Befehl.
   Wer ausschalten will, sagt "aus".
4. **Weiss kommt nicht aus RGB.** Die Lampe hat einen eigenen
   Weisskanal (warm/kalt). 255/255/255 als Farbe zu schicken ergibt ein
   blasses Lila, kein Weiss. Deshalb hat die Integration einen eigenen
   Weissmodus (ColorMode.WHITE) und schickt "weiss".
"""

from __future__ import annotations

from .const import EFFECT_DISCO, HA_MAX, LAMP_MAX

# Wortmarken, wie die Bruecke sie versteht.
BEFEHL_AN = "an"
BEFEHL_AUS = "aus"
BEFEHL_WEISS = "weiss"
BEFEHL_DISKO = "disko"
BEFEHL_HELL = "hell"


def ha_zu_prozent(helligkeit: int | None) -> int:
    """Home-Assistant-Helligkeit (0-255) in Prozent (1-100).

    Die Untergrenze ist 1, nicht 0: Eine 0 ist an der Lampe der
    Aus-Befehl, und wer ausschalten will, sagt das ausdruecklich. Ohne
    diese Klammer wuerde der Regler ganz unten die Lampe ausknipsen und
    danach eine Zahl anzeigen, waehrend die Lampe dunkel ist.
    """
    if helligkeit is None:
        return 100
    prozent = round(int(helligkeit) / (HA_MAX / 100))
    return max(1, min(100, prozent))


def prozent_zu_ha(prozent: float) -> int:
    """Prozent zurueck in die Skala von Home Assistant (0-255)."""
    return max(0, min(HA_MAX, round(float(prozent) * (HA_MAX / 100))))


def stellwert_zu_ha(stellwert: int) -> int:
    """Lampen-Stellwert (0-127) in die Skala von Home Assistant."""
    return max(0, min(HA_MAX, round(int(stellwert) * (HA_MAX / LAMP_MAX))))


def lausch_zeitgrenze(ms: int) -> float:
    """Wie lange auf eine Lauschantwort gewartet werden darf.

    **Muss laenger sein als die Lauschdauer selbst.** Die Bruecke
    antwortet erst, wenn sie fertig zugehoert hat - sie haelt die
    Verbindung so lange offen. Eine feste Zeitgrenze von 8 Sekunden
    liess deshalb jeden Lauschauftrag ueber 8 Sekunden scheitern
    ("Bruecke antwortet nicht"), obwohl die Bruecke einwandfrei
    arbeitete. Am 23.08.2026 beim ersten echten Aufruf aus Home
    Assistant passiert; die Selbsttests hatten es nicht gefunden, weil
    der Test-Lauscher sofort zurueckkommt.

    Der Zuschlag deckt Funkstart, Auswertung und Netzweg ab.
    """
    return max(1, int(ms)) / 1000 + 10


def befehl_einschalten(helligkeit: int | None = None) -> str:
    """Einschalten - mit Helligkeit, wenn eine gewuenscht ist."""
    if helligkeit is None:
        return BEFEHL_AN
    return "%s.%d" % (BEFEHL_AN, ha_zu_prozent(helligkeit))


def befehl_ausschalten() -> str:
    return BEFEHL_AUS


def befehl_helligkeit(helligkeit: int) -> str:
    """Nur dimmen, ohne ein- oder auszuschalten."""
    return "%s.%d" % (BEFEHL_HELL, ha_zu_prozent(helligkeit))


def befehl_farbe(rgb: tuple[int, int, int], helligkeit: int | None) -> str:
    """Eine Farbe setzen - immer MIT Helligkeit.

    Ohne das vierte Feld faellt die Bruecke auf ihren Festwert zurueck
    (60 von 127, also knapp die Haelfte). Der Regler in Home Assistant
    zeigt dann etwas anderes an, als die Lampe tut - genau dieser Fehler
    ist der Grund, warum die Helligkeit hier nie weggelassen wird.

    Reihenfolge ist Rot, Gruen, Blau - die Umsortierung auf die
    Reihenfolge der Lampe (Blau, Rot, Gruen) macht die Bruecke.
    """
    rot, gruen, blau = (max(0, min(255, int(w))) for w in rgb)
    return "%d.%d.%d.%d" % (rot, gruen, blau, ha_zu_prozent(helligkeit))


def befehl_weiss(helligkeit: int | None = None) -> str:
    """Der eigene Weisskanal der Lampe.

    Ohne Helligkeitsangabe nimmt die Bruecke das Standardweiss der
    Hersteller-App (warm 127, kalt 127).
    """
    if helligkeit is None:
        return BEFEHL_WEISS
    return "%s.%d" % (BEFEHL_WEISS, ha_zu_prozent(helligkeit))


# Das Tempo des Effekts, wie die Lampe es versteht: 1 bis 255, und
# **kleiner ist schneller**. Nachgemessen am 23.08.2026: 2 gab sieben
# Farbwechsel in zwoelf Sekunden, 88 drei, 200 zwei.
TEMPO_SCHNELLSTE = 2
TEMPO_LANGSAMSTE = 200


def tempo_aus_prozent(prozent: float) -> int:
    """Reglerstellung (0-100) in den Tempowert der Lampe.

    **Der Regler laeuft herum**: 100 % heisst "schnell", die Lampe will
    dafuer aber die KLEINE Zahl. Wer das vergisst, baut einen Regler,
    bei dem rechts langsam bedeutet - und sucht den Fehler dann in der
    Lampe.
    """
    anteil = max(0.0, min(100.0, float(prozent))) / 100.0
    spanne = TEMPO_LANGSAMSTE - TEMPO_SCHNELLSTE
    return int(round(TEMPO_LANGSAMSTE - anteil * spanne))


def prozent_aus_tempo(tempo: int) -> int:
    """Zurueck vom Tempowert auf die Reglerstellung."""
    wert = max(TEMPO_SCHNELLSTE, min(TEMPO_LANGSAMSTE, int(tempo)))
    spanne = TEMPO_LANGSAMSTE - TEMPO_SCHNELLSTE
    return int(round((TEMPO_LANGSAMSTE - wert) / spanne * 100))


def befehl_effekt(effekt: str, tempo_prozent: float | None = None) -> str | None:
    """Effektname aus Home Assistant in den Befehl der Bruecke.

    Mit `tempo_prozent` wird die Geschwindigkeit mitgeschickt
    ("disko.30"). Ohne Angabe bleibt es beim Tempo aus dem Mitschnitt
    der Hersteller-App.
    """
    if effekt != EFFECT_DISCO:
        return None
    if tempo_prozent is None:
        return BEFEHL_DISKO
    return "%s.%d" % (BEFEHL_DISKO, tempo_aus_prozent(tempo_prozent))


def zustand_aus_befehl(befehl: str) -> dict | None:
    """Einen Befehl der Bruecke zurueck in einen Anzeigezustand lesen.

    Damit bekommt Home Assistant mit, was ein ANDERER Absender im Netz
    geschaltet hat (die Bruecke merkt sich den letzten Befehl je Raum).
    Das ist Zustandsaustausch, keine Abhaengigkeit: Faellt die Abfrage
    aus, bleibt der zuletzt selbst gesetzte Zustand stehen.

    Rueckgabe: dict mit "an" und je nachdem "helligkeit", "rgb",
    "weiss", "effekt" - oder None, wenn der Befehl nichts ueber den
    Zustand aussagt.
    """
    if not befehl:
        return None
    teile = [t for t in str(befehl).strip().lower().split(".") if t]
    if not teile:
        return None

    kopf = teile[0]

    if kopf == BEFEHL_AUS:
        return {"an": False}

    if kopf in (BEFEHL_AN, "ein"):
        zustand: dict = {"an": True}
        if len(teile) > 1 and teile[1].isdigit():
            zustand["helligkeit"] = prozent_zu_ha(int(teile[1]))
        return zustand

    if kopf in (BEFEHL_HELL, "helligkeit"):
        # "hell" schaltet nicht ein - aber es ergibt nur an einer
        # leuchtenden Lampe Sinn, und die Bruecke hat es gerade
        # gesendet. Deshalb gilt sie als an.
        zustand = {"an": True}
        if len(teile) > 1 and teile[1].isdigit():
            zustand["helligkeit"] = prozent_zu_ha(int(teile[1]))
        return zustand

    if kopf in (BEFEHL_WEISS, "weiß"):
        zustand = {"an": True, "weiss": True}
        if len(teile) > 1 and teile[1].isdigit():
            zustand["helligkeit"] = prozent_zu_ha(int(teile[1]))
        return zustand

    if kopf in (BEFEHL_DISKO, "effekt", "party"):
        return {"an": True, "effekt": EFFECT_DISCO}

    if len(teile) >= 3 and all(t.isdigit() for t in teile[:3]):
        rot, gruen, blau = (min(255, int(t)) for t in teile[:3])
        zustand = {"an": True, "rgb": (rot, gruen, blau)}
        if len(teile) > 3 and teile[3].isdigit():
            zustand["helligkeit"] = prozent_zu_ha(int(teile[3]))
        return zustand

    # Ein Farbname (die Bruecke kennt eigene aus ihrer Konfiguration).
    # Welche Farbe es war, wissen wir hier nicht - dass die Lampe an
    # ist, aber schon.
    return {"an": True}
