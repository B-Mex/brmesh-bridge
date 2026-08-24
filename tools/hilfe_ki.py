#!/usr/bin/env python3
"""Optionale Hilfe von einer KI auf dem eigenen Rechner.

Der Gedanke: Wenn beim Einrichten etwas klemmt, steht da sonst eine
technische Meldung und der Mensch davor. Laeuft auf demselben Rechner
ein Ollama (oder etwas anderes mit derselben Schnittstelle), kann es
die Meldung in ruhiges Deutsch uebersetzen und einen naechsten Schritt
vorschlagen.

**Alles daran ist freiwillig.** Ohne Ollama laeuft die Einrichtung
genauso - sie sagt dann nur nichts Zusaetzliches. Nichts verlaesst den
Rechner: Es wird ausschliesslich `localhost` angesprochen, nie ein
Dienst im Netz.

Selbsttest (ohne Ollama, prueft die Rechnung):

    python3 tools/hilfe_ki.py --selbsttest
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

ADRESSE = "http://127.0.0.1:11434"
ZEITGRENZE = 60

# Ein knapper Auftrag: Die KI soll erklaeren, nicht dichten. Vor allem
# soll sie nichts erfinden - lieber "weiss ich nicht" als ein erfundener
# Dateiname, dem jemand hinterherlaeuft.
AUFTRAG = """Du hilfst beim Einrichten einer kleinen Funkbruecke
(Raspberry Pi Pico W) fuer Lampen. Erklaere die folgende Fehlermeldung
in hoechstens vier Saetzen, auf Deutsch, ohne Fachjargon, und nenne den
naechsten Schritt. Wenn du die Ursache nicht sicher weisst, sage das
offen, statt etwas zu erfinden. Erfinde keine Dateinamen und keine
Befehle, die nicht in der Meldung stehen."""


def erreichbar() -> bool:
    """Laeuft lokal ein Ollama?"""
    try:
        with urllib.request.urlopen(ADRESSE + "/api/tags", timeout=2):
            return True
    except Exception:
        return False


def modelle() -> list[str]:
    """Welche Modelle liegen bereit?"""
    try:
        with urllib.request.urlopen(ADRESSE + "/api/tags", timeout=3) as antwort:
            daten = json.loads(antwort.read().decode("utf-8"))
    except Exception:
        return []
    return [m.get("name", "") for m in daten.get("models", []) if m.get("name")]


def modell_waehlen(vorhandene: list[str] | None = None) -> str | None:
    """Ein brauchbares Modell aussuchen.

    Kleine Modelle zuerst: Die Antwort soll schnell kommen, und fuer
    "erklaer mir diese Meldung" reicht ein kleines Modell voellig.
    """
    vorhandene = vorhandene if vorhandene is not None else modelle()
    if not vorhandene:
        return None
    for wunsch in ("qwen", "llama", "mistral", "gemma", "phi"):
        for name in vorhandene:
            if wunsch in name.lower():
                return name
    return vorhandene[0]


def erklaeren(meldung: str, zusatz: str = "") -> str | None:
    """Eine Fehlermeldung erklaeren lassen. None, wenn keine KI da ist."""
    modell = modell_waehlen()
    if not modell:
        return None

    frage = AUFTRAG + "\n\nMeldung:\n" + meldung
    if zusatz:
        frage += "\n\nWas gerade versucht wurde:\n" + zusatz

    anfrage = urllib.request.Request(
        ADRESSE + "/api/generate",
        data=json.dumps({"model": modell, "prompt": frage,
                         "stream": False}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(anfrage, timeout=ZEITGRENZE) as antwort:
            daten = json.loads(antwort.read().decode("utf-8"))
    except Exception:
        return None
    text = (daten.get("response") or "").strip()
    return text or None


def vielleicht_erklaeren(meldung: str, zusatz: str = "") -> None:
    """Erklaeren, wenn moeglich - und sonst still bleiben.

    Bewusst ohne Fehlermeldung: Wer keine lokale KI hat, soll beim
    Einrichten nicht auch noch lesen muessen, dass er keine hat.
    """
    if not erreichbar():
        return
    print("\n  (frage die KI auf diesem Rechner ...)")
    text = erklaeren(meldung, zusatz)
    if text:
        print("\n  Erklaerung:")
        for zeile in text.splitlines():
            print("    %s" % zeile)


def selbsttest() -> int:
    fehler = 0

    def pruefe(bedingung, text, zusatz=""):
        nonlocal fehler
        if bedingung:
            print("  ok      %s" % text)
        else:
            print("  FEHLER  %s%s" % (text, "  [%s]" % zusatz if zusatz else ""))
            fehler += 1

    print("hilfe_ki Selbsttest:")

    # Die Auswahl muss ohne Netz pruefbar sein.
    pruefe(modell_waehlen([]) is None, "ohne Modelle kommt None")
    pruefe(modell_waehlen(["llama3:8b"]) == "llama3:8b",
           "ein einzelnes Modell wird genommen")
    pruefe(modell_waehlen(["riesig:70b", "qwen3:4b"]) == "qwen3:4b",
           "ein kleines bekanntes Modell wird bevorzugt",
           str(modell_waehlen(["riesig:70b", "qwen3:4b"])))
    pruefe(modell_waehlen(["etwas-eigenes:1b"]) == "etwas-eigenes:1b",
           "sonst nimmt es einfach das erste")

    # Nur localhost - nichts verlaesst den Rechner.
    pruefe(ADRESSE.startswith("http://127.0.0.1"),
           "es wird ausschliesslich der eigene Rechner angesprochen", ADRESSE)

    # Der Auftrag muss die Erfindungssperre enthalten.
    pruefe("erfinde" in AUFTRAG.lower() or "erfinden" in AUFTRAG.lower(),
           "der Auftrag verbietet ausdruecklich das Erfinden")

    # Und der ganze Weg muss ohne KI durchlaufen, ohne zu stoeren.
    try:
        vielleicht_erklaeren("Testmeldung")
        pruefe(True, "ohne laufende KI passiert einfach nichts")
    except Exception as ausnahme:
        pruefe(False, "ohne laufende KI passiert einfach nichts", str(ausnahme))

    lauft = erreichbar()
    print("\n  (Ollama auf diesem Rechner: %s)"
          % ("erreichbar - Modelle: %s" % ", ".join(modelle()[:4])
             if lauft else "nicht erreichbar, das ist in Ordnung"))

    if fehler:
        print("\n%d Fehler." % fehler)
    else:
        print("\nAlles gruen.")
    return 1 if fehler else 0


if __name__ == "__main__":
    if "--selbsttest" in sys.argv[1:]:
        sys.exit(selbsttest())
    if len(sys.argv) > 1:
        print(erklaeren(" ".join(sys.argv[1:])) or
              "Keine lokale KI erreichbar (das ist kein Fehler).")
    else:
        print(__doc__)
