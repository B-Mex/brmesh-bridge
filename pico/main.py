"""Startet die WLAN-Funkbruecke beim Einschalten des Pico W.

Diese Datei gehoert AUF DEN PICO (als main.py). Sie liegt hier im
Ordner, damit sie versioniert und beim Bespielen mit ausgerollt wird.
Auf dem Mac tut sie nichts (kein MicroPython -> bruecke_wlan.start()
wird nie erreicht, weil schon der Fehlerpfad greift).

Rueckweg, falls etwas klemmt: Strg-C ueber USB haelt die Schleife an,
Strg-D (weicher Neustart) bringt sie wieder hoch. Die alte USB-Bruecke
(bruecke.py) liegt weiterhin auf dem Pico; bruecke_cli.py startet sie
bei Bedarf selbst und loest am Ende den weichen Neustart aus.
"""
import time

try:
    import bruecke_wlan
    bruecke_wlan.start()
except KeyboardInterrupt:
    raise
except Exception as fehler:
    # Nicht liegenbleiben: kurz warten (Strg-C bleibt moeglich), dann
    # neu starten. Ein Pico am Netzteil hat niemanden, der ihn rettet.
    print("FEHLER main: %s" % fehler)
    time.sleep(10)
    import machine
    machine.reset()
