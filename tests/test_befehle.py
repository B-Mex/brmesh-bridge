#!/usr/bin/env python3
"""Prueft die Umrechnung zwischen Home Assistant und der Bruecke.

Laeuft OHNE Home Assistant - genau dafuer ist `befehle.py` frei von
HA-Importen. Hier stehen die Fallen, die beim Bauen Zeit gekostet
haben, als Pruefungen: Wer eine davon zurueckdreht, sieht es sofort.

    python3 tests/test_befehle.py
"""

import importlib.util
import sys
import types
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
KOMPONENTE = WURZEL / "custom_components" / "brmesh_bridge"


def _laden():
    """befehle.py laden, ohne das Paket (und damit Home Assistant) zu ziehen.

    `__init__.py` importiert Home Assistant - das ist auf einem
    Entwicklungsrechner meist nicht installiert. Deshalb wird hier ein
    leeres Ersatzpaket gebaut, in das nur const und befehle geladen
    werden; deren `from .const import ...` findet dann seinen Weg.
    """
    paket = types.ModuleType("bb")
    paket.__path__ = [str(KOMPONENTE)]
    sys.modules["bb"] = paket
    for name in ("const", "befehle"):
        spec = importlib.util.spec_from_file_location(
            "bb.%s" % name, KOMPONENTE / ("%s.py" % name))
        modul = importlib.util.module_from_spec(spec)
        sys.modules["bb.%s" % name] = modul
        spec.loader.exec_module(modul)
    return sys.modules["bb.befehle"], sys.modules["bb.const"]


def main():
    b, const = _laden()
    fehler = 0

    def pruefe(bedingung, text, zusatz=""):
        nonlocal fehler
        if bedingung:
            print("  ok      %s" % text)
        else:
            print("  FEHLER  %s%s" % (text, "  [%s]" % zusatz if zusatz else ""))
            fehler += 1

    print("befehle Selbsttest (ohne Home Assistant):")

    # --- Die Skalenfalle: HA rechnet 0-255, die Lampe 0-127 ---
    pruefe(b.ha_zu_prozent(255) == 100, "voller Regler ist 100 Prozent",
           str(b.ha_zu_prozent(255)))
    pruefe(b.ha_zu_prozent(128) == 50, "halber Regler ist 50 Prozent",
           str(b.ha_zu_prozent(128)))
    pruefe(b.ha_zu_prozent(26) == 10, "26 von 255 sind 10 Prozent",
           str(b.ha_zu_prozent(26)))
    pruefe(b.ha_zu_prozent(None) == 100, "ohne Angabe gilt volle Helligkeit")

    # Die Untergrenze: 0 Prozent WAERE der Aus-Befehl an der Lampe.
    pruefe(b.ha_zu_prozent(0) == 1,
           "Regler ganz unten wird auf 1 Prozent angehoben, nicht auf 0",
           str(b.ha_zu_prozent(0)))
    pruefe(all(b.ha_zu_prozent(w) >= 1 for w in range(0, 256)),
           "kein einziger Reglerwert ergibt 0 Prozent")

    # Monoton: keine Stufe darf unter der vorigen liegen.
    stufen = [b.ha_zu_prozent(w) for w in range(0, 256)]
    pruefe(all(z >= v for v, z in zip(stufen, stufen[1:])),
           "die Prozentskala steigt durchgehend")

    # Rueckweg
    pruefe(b.prozent_zu_ha(100) == 255, "100 Prozent sind wieder 255",
           str(b.prozent_zu_ha(100)))
    pruefe(b.prozent_zu_ha(50) in (127, 128), "50 Prozent liegen in der Mitte",
           str(b.prozent_zu_ha(50)))
    pruefe(b.stellwert_zu_ha(const.LAMP_MAX) == 255,
           "der hoechste Stellwert der Lampe ist der volle HA-Regler")
    pruefe(b.stellwert_zu_ha(0) == 0, "Stellwert 0 ist auch in HA 0")

    # --- Farbe traegt IMMER die Helligkeit mit ---
    # Ohne das vierte Feld greift der Festwert der Bruecke (60 von 127)
    # und der Regler in HA zeigt etwas anderes an, als die Lampe tut.
    befehl = b.befehl_farbe((255, 128, 0), 255)
    pruefe(befehl == "255.128.0.100", "Farbe mit vollem Regler", befehl)
    pruefe(len(befehl.split(".")) == 4,
           "ein Farbbefehl hat VIER Felder, nie drei", befehl)
    for regler in (0, 1, 26, 128, 200, 255):
        teile = b.befehl_farbe((10, 20, 30), regler).split(".")
        pruefe(len(teile) == 4 and int(teile[3]) >= 1,
               "Farbe bei Regler %d traegt eine Helligkeit >= 1" % regler,
               ".".join(teile))
    pruefe(b.befehl_farbe((0, 0, 0), None) == "0.0.0.100",
           "ohne Reglerangabe wird volle Helligkeit mitgeschickt",
           b.befehl_farbe((0, 0, 0), None))

    # Reihenfolge: Rot, Gruen, Blau - die Umsortierung macht die Bruecke.
    pruefe(b.befehl_farbe((1, 2, 3), 255).startswith("1.2.3."),
           "die Reihenfolge nach aussen ist Rot, Gruen, Blau",
           b.befehl_farbe((1, 2, 3), 255))
    pruefe(b.befehl_farbe((999, -5, 300), 255) == "255.0.255.100",
           "unsinnige Farbwerte werden in den gueltigen Bereich gezwungen",
           b.befehl_farbe((999, -5, 300), 255))

    # --- Helligkeit allein ---
    pruefe(b.befehl_helligkeit(128) == "hell.50", "hell.50 bei halbem Regler",
           b.befehl_helligkeit(128))
    pruefe(b.befehl_helligkeit(0) == "hell.1",
           "hell.0 gibt es nicht - das waere der Aus-Befehl",
           b.befehl_helligkeit(0))
    pruefe(not any(b.befehl_helligkeit(w).endswith(".0") for w in range(0, 256)),
           "kein Reglerwert erzeugt hell.0")

    # --- Ein und Aus ---
    pruefe(b.befehl_einschalten() == "an", "einschalten ohne Angabe ist 'an'")
    pruefe(b.befehl_einschalten(128) == "an.50", "einschalten mit Helligkeit",
           b.befehl_einschalten(128))
    pruefe(b.befehl_ausschalten() == "aus", "ausschalten ist 'aus'")

    # --- Weiss ist ein eigener Kanal, keine Farbe ---
    pruefe(b.befehl_weiss() == "weiss", "Weiss ohne Angabe")
    pruefe(b.befehl_weiss(128) == "weiss.50", "Weiss mit Helligkeit",
           b.befehl_weiss(128))
    pruefe("255.255.255" not in b.befehl_weiss(255),
           "Weiss wird NIE als RGB geschickt (das gaebe blasses Lila)")

    # --- Zeitgrenze beim Lauschen ---
    # Die Bruecke antwortet erst NACH dem Zuhoeren. Eine Zeitgrenze,
    # die kuerzer ist als die Lauschdauer, laesst jeden laengeren
    # Auftrag scheitern - genau das ist am 23.08.2026 passiert.
    for sekunden in (1, 5, 10, 15, 25):
        grenze = b.lausch_zeitgrenze(sekunden * 1000)
        pruefe(grenze > sekunden,
               "Zeitgrenze bei %d s Lauschen ist groesser als die Dauer"
               % sekunden, "%.1f" % grenze)
    pruefe(b.lausch_zeitgrenze(25000) >= 35,
           "auch die laengste Lauschdauer hat Luft", 
           str(b.lausch_zeitgrenze(25000)))
    pruefe(b.lausch_zeitgrenze(0) > 0, "eine 0 stuerzt nicht ab")

    # --- Zeitgrenzen: der Schalter darf nicht haengen ---
    # Am 24.08.2026 stand REQUEST_TIMEOUT auf 20 s, weil "alle Raeume"
    # in einer Reihe laufen. Das war ein Denkfehler: Die Wartezeit IN
    # der Reihe zaehlt nicht mit, die Uhr laeuft erst, wenn die Anfrage
    # rausgeht. Ergebnis war eine Oberflaeche, die 20 s einfror, sobald
    # der Pico kurz weg war.
    pruefe(const.REQUEST_TIMEOUT <= 10,
           "eine einzelne Anfrage wartet hoechstens 10 s",
           str(const.REQUEST_TIMEOUT))
    pruefe(const.SPERRFRIST > 0,
           "nach einem Fehlschlag gibt es eine Sperrfrist")
    pruefe(const.SPERRFRIST < const.REQUEST_TIMEOUT * 2,
           "die Sperrfrist ist kurz genug, dass es gleich wieder geht",
           str(const.SPERRFRIST))
    # Lauschen darf laenger dauern - aber nur, weil es ausdruecklich
    # eine eigene Zeitgrenze mitbekommt.
    pruefe(b.lausch_zeitgrenze(10000) > const.REQUEST_TIMEOUT,
           "Lauschen bekommt eine eigene, laengere Zeitgrenze")

    # --- Effekt ---
    pruefe(b.befehl_effekt(const.EFFECT_DISCO) == "disko",
           "der Diskomodus wird uebersetzt")
    pruefe(b.befehl_effekt("gibtsnicht") is None,
           "ein unbekannter Effekt ergibt None statt eines geratenen Befehls")

    # --- Disko-Tempo: der Regler laeuft HERUM ---
    # 100 % heisst schnell, die Lampe will dafuer die KLEINE Zahl.
    pruefe(b.tempo_aus_prozent(100) == b.TEMPO_SCHNELLSTE,
           "voller Regler ergibt den schnellsten (kleinsten) Wert",
           str(b.tempo_aus_prozent(100)))
    pruefe(b.tempo_aus_prozent(0) == b.TEMPO_LANGSAMSTE,
           "Regler unten ergibt den langsamsten (groessten) Wert",
           str(b.tempo_aus_prozent(0)))
    pruefe(b.tempo_aus_prozent(100) < b.tempo_aus_prozent(0),
           "schnell ist zahlenmaessig KLEINER als langsam")

    # Durchgehend fallend - kein Knick, keine Umkehr in der Mitte.
    werte = [b.tempo_aus_prozent(p) for p in range(0, 101)]
    pruefe(all(z <= v for v, z in zip(werte, werte[1:])),
           "die Tempokurve faellt durchgehend")
    pruefe(all(b.TEMPO_SCHNELLSTE <= w <= b.TEMPO_LANGSAMSTE for w in werte),
           "kein Wert faellt aus dem gueltigen Bereich")
    pruefe(b.tempo_aus_prozent(-50) == b.TEMPO_LANGSAMSTE
           and b.tempo_aus_prozent(500) == b.TEMPO_SCHNELLSTE,
           "Werte ausserhalb 0-100 werden gekappt")

    # Rundlauf
    for p in (0, 25, 50, 75, 100):
        zurueck = b.prozent_aus_tempo(b.tempo_aus_prozent(p))
        pruefe(abs(zurueck - p) <= 1, "Rundlauf Tempo bei %d %%" % p,
               str(zurueck))

    # Und der fertige Befehl
    pruefe(b.befehl_effekt(const.EFFECT_DISCO) == "disko",
           "ohne Tempoangabe bleibt es beim schlichten disko")
    pruefe(b.befehl_effekt(const.EFFECT_DISCO, 100) == "disko.2",
           "voller Regler ergibt disko.2",
           str(b.befehl_effekt(const.EFFECT_DISCO, 100)))
    pruefe(b.befehl_effekt(const.EFFECT_DISCO, 0) == "disko.200",
           "Regler unten ergibt disko.200",
           str(b.befehl_effekt(const.EFFECT_DISCO, 0)))
    pruefe(b.befehl_effekt("gibtsnicht", 50) is None,
           "ein unbekannter Effekt bleibt None, auch mit Tempo")

    # --- Zustand zurueck lesen (was andere Absender geschickt haben) ---
    pruefe(b.zustand_aus_befehl("aus") == {"an": False}, "'aus' wird gelesen")
    pruefe(b.zustand_aus_befehl("an") == {"an": True}, "'an' wird gelesen")

    zustand = b.zustand_aus_befehl("an.50")
    pruefe(zustand["an"] and 125 <= zustand["helligkeit"] <= 130,
           "'an.50' ergibt halbe Helligkeit", str(zustand))

    zustand = b.zustand_aus_befehl("hell.40")
    pruefe(zustand["an"] and 100 <= zustand["helligkeit"] <= 104,
           "'hell.40' ergibt 40 Prozent des Reglers", str(zustand))

    zustand = b.zustand_aus_befehl("255.128.0.40")
    pruefe(zustand["rgb"] == (255, 128, 0),
           "eine Farbe wird zurueckgelesen", str(zustand))
    pruefe(100 <= zustand["helligkeit"] <= 104,
           "und ihre Helligkeit ebenso", str(zustand))

    zustand = b.zustand_aus_befehl("weiss")
    pruefe(zustand.get("weiss") is True and zustand["an"],
           "'weiss' schaltet in den Weissmodus", str(zustand))

    zustand = b.zustand_aus_befehl("disko")
    pruefe(zustand.get("effekt") == const.EFFECT_DISCO,
           "'disko' wird als Effekt erkannt", str(zustand))
    for wort in ("effekt", "party"):
        pruefe(b.zustand_aus_befehl(wort).get("effekt") == const.EFFECT_DISCO,
               "'%s' fuehrt zum selben Effekt" % wort)

    pruefe(b.zustand_aus_befehl("") is None, "ein leerer Befehl ergibt None")
    pruefe(b.zustand_aus_befehl(None) is None, "None ergibt None")
    pruefe(b.zustand_aus_befehl("abendlicht") == {"an": True},
           "ein unbekannter Farbname heisst zumindest: die Lampe ist an",
           str(b.zustand_aus_befehl("abendlicht")))

    # --- Rundlauf: was wir senden, muessen wir auch zurueck lesen koennen ---
    for regler in (1, 26, 128, 200, 255):
        hin = b.befehl_farbe((10, 200, 30), regler)
        zurueck = b.zustand_aus_befehl(hin)
        pruefe(zurueck["rgb"] == (10, 200, 30),
               "Rundlauf Farbe bei Regler %d" % regler, hin)
        # Durch Prozent geht etwas Genauigkeit verloren - aber nicht viel.
        pruefe(abs(zurueck["helligkeit"] - regler) <= 3,
               "Rundlauf Helligkeit bei Regler %d bleibt nah dran" % regler,
               "%s -> %s" % (regler, zurueck["helligkeit"]))

    if fehler:
        print("\n%d Fehler." % fehler)
    else:
        print("\nAlles gruen.")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
