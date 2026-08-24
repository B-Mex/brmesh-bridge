"""Feste Werte der BRMesh-Bridge-Integration.

Hier stehen auch die beiden Zahlen, an denen sich am leichtesten
vertut, wer diese Lampen anspricht - deshalb einmal an einer Stelle,
mit Begruendung:

**Home Assistant rechnet Helligkeit 0-255, die Lampe 0-127.** Die
Lampe hat nur sieben Bit fuer die Helligkeit, weil das oberste Bit des
ersten Nutzlastbytes das Ein-Bit ist. Zwischen beiden Welten liegt das
Argument der Bruecke, und das laeuft in PROZENT. Zwei Skalen, die sich
fast um den Faktor zwei unterscheiden, laden zum Verwechseln ein - wer
hier 255 durchreicht, bekommt eine Lampe, die die Angabe stillschweigend
verwirft.
"""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "brmesh_bridge"
PLATFORMS = ["light"]

DEFAULT_PORT = 8760
DEFAULT_NAME = "BRMesh Bridge"

# Wie lange auf EINE Antwort gewartet wird. Bewusst kurz: Ein
# Lichtschalter, der zehn Sekunden haengt, ist kaputt - auch wenn er
# spaeter noch schaltet.
#
# Der Wert deckt NICHT die Gesamtdauer von "alle Raeume" ab. Die
# Anfragen stehen zwar in einer Reihe (der Funkchip kann nur einen
# Rundruf gleichzeitig), aber die Wartezeit in der Reihe zaehlt hier
# nicht mit - die Uhr laeuft erst, wenn die Anfrage tatsaechlich
# rausgeht. Das war am 24.08.2026 verwechselt: 20 Sekunden Zeitgrenze
# liessen die Oberflaeche haengen, sobald der Pico kurz weg war.
REQUEST_TIMEOUT = 6

# Nach einem Fehlschlag wird so lange gar nicht erst versucht. Ohne
# diese Sperrfrist wartet jede weitere Anfrage nochmal ihre volle
# Zeitgrenze ab - bei acht Raeumen in Reihe wird daraus eine Minute
# Warteschleife, obwohl schon nach der ersten klar war, dass die
# Bruecke gerade neu startet.
SPERRFRIST = 5

# Wie oft der Zustand der Bruecke abgefragt wird. Der Wert ist bewusst
# gemuetlich: Die Lampen melden nichts von sich aus, die Abfrage dient
# nur dazu mitzubekommen, wenn ein ANDERER Absender (z.B. ein Sprach-
# assistent im selben Netz) etwas geschaltet hat.
UPDATE_INTERVAL = timedelta(seconds=30)

# Die Skalen, siehe Modulkopf.
LAMP_MAX = 127          # was die Lampe kennt
HA_MAX = 255            # was Home Assistant rechnet

# Der Effekt, den die Lampe selbst faehrt (der "Mode" der Hersteller-App).
EFFECT_DISCO = "Disko"
EFFECTS = [EFFECT_DISCO]

# Reglerstellung fuer das Disko-Tempo in Prozent (100 = schnell).
# Die Vorgabe entspricht ungefaehr dem Tempo, das die
# Hersteller-App im Mitschnitt verwendet hat.
TEMPO_VORGABE = 55

ATTR_LAST_COMMAND = "letzter_befehl"
ATTR_LAST_SENDER_AGE = "zuletzt_gesendet_vor_s"
