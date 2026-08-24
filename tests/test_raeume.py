#!/usr/bin/env python3
"""Prueft die Raumtabelle (Anzeigename und Symbol)."""
import importlib.util
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
KOMPONENTE = WURZEL / "custom_components" / "brmesh_bridge"

spec = importlib.util.spec_from_file_location("raeume", KOMPONENTE / "raeume.py")
raeume = importlib.util.module_from_spec(spec)
spec.loader.exec_module(raeume)


def main():
    fehler = 0

    def pruefe(bedingung, text, zusatz=""):
        nonlocal fehler
        if bedingung:
            print("  ok      %s" % text)
        else:
            print("  FEHLER  %s%s" % (text, "  [%s]" % zusatz if zusatz else ""))
            fehler += 1

    print("raeume Selbsttest:")

    # Die Umlaute sind der eigentliche Zweck der Tabelle.
    pruefe(raeume.anzeige("buero")[0] == "Büro", "buero -> Büro",
           raeume.anzeige("buero")[0])
    pruefe(raeume.anzeige("kueche")[0] == "Küche", "kueche -> Küche",
           raeume.anzeige("kueche")[0])
    pruefe(raeume.anzeige("buro")[0] == "Büro",
           "auch die Schreibweise ohne e wird erkannt")
    pruefe(raeume.anzeige("kuche")[0] == "Küche",
           "auch kuche wird erkannt")

    # Symbole
    pruefe(raeume.anzeige("wohnzimmer")[1] == "mdi:sofa", "Wohnzimmer bekommt ein Sofa")
    pruefe(raeume.anzeige("kueche")[1] == "mdi:stove", "Kueche bekommt einen Herd")
    pruefe(raeume.anzeige("kinderzimmer")[1] == "mdi:teddy-bear",
           "Kinderzimmer bekommt einen Teddy")

    # Unbekanntes darf nie scheitern - lieber schlicht als falsch.
    name, symbol = raeume.anzeige("mein_zimmer")
    pruefe(name == "Mein Zimmer", "Unbekanntes wird lesbar gemacht", name)
    pruefe(symbol == raeume.STANDARD_SYMBOL, "und bekommt die Gluehbirne")
    pruefe(raeume.anzeige("")[1] == raeume.STANDARD_SYMBOL,
           "ein leerer Name stuerzt nicht ab")
    pruefe(raeume.anzeige("BUERO")[0] == "Büro", "Grossschreibung stoert nicht")
    pruefe(raeume.anzeige("  flur  ")[0] == "Flur", "Leerzeichen stoeren nicht")

    # Jeder Eintrag muss vollstaendig und plausibel sein.
    unvollstaendig = [k for k, v in raeume.RAEUME.items()
                      if not v[0] or not str(v[1]).startswith("mdi:")]
    pruefe(not unvollstaendig, "jeder Eintrag hat Namen und mdi-Symbol",
           str(unvollstaendig))
    pruefe(all(k == k.lower() for k in raeume.RAEUME),
           "alle Schluessel sind kleingeschrieben")

    if fehler:
        print("\n%d Fehler." % fehler)
    else:
        print("\nAlles gruen.")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
