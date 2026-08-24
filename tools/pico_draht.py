"""Die Leitung zum Pico W am USB.

Alles, was mit der seriellen Verbindung zu tun hat, steht hier - damit
der Einrichtungs-Assistent sich um Menschen kuemmern kann statt um
Zeilenenden.

Zwei Dinge sind hier teuer bezahlt worden und stehen deshalb fest:

**Nie blind schlafen, wo man auf eine Meldung warten kann.** Als die
Brueckensoftware wuchs, dauerte ihr Start laenger als die fest
eingebaute Wartezeit. Die Startmeldung landete dann in der NAECHSTEN
Antwort und verschob alle folgenden - ein Fehler, der mal auffiel und
mal nicht.

**Strg-C und Strg-D getrennt senden, mit Pause dazwischen.** In einem
Rutsch verschluckt das noch laufende `stdin.readline()` das Strg-D,
bevor der Abbruch greift. Der Pico bleibt dann an der Eingabezeile
haengen, und die WLAN-Bruecke faehrt nicht wieder hoch.
"""

from __future__ import annotations

import glob
import time

PORT_MUSTER = "/dev/cu.usbmodem*", "/dev/ttyACM*", "COM*"
GESCHWINDIGKEIT = 115200


class KeinPico(Exception):
    """Am USB haengt kein Pico (oder er wird nicht freigegeben)."""


def anschluss_finden() -> str | None:
    """Den ersten passenden Anschluss suchen (Mac, Linux, Windows)."""
    for muster in PORT_MUSTER:
        treffer = sorted(glob.glob(muster))
        if treffer:
            return treffer[0]
    return None


def _serial():
    try:
        import serial
    except ImportError as fehler:
        raise KeinPico(
            "pyserial fehlt. Installieren mit:  pip install pyserial") from fehler
    return serial


class Draht:
    """Eine offene Verbindung zum Pico.

    Als Kontext benutzen:

        with Draht() as draht:
            draht.programm_starten("bruecke.py")
            print(draht.frage("PING"))
    """

    def __init__(self, anschluss: str | None = None, geduld: float = 3.0):
        serial = _serial()
        self.anschluss = anschluss or anschluss_finden()
        if not self.anschluss:
            raise KeinPico(
                "Kein Pico am USB gefunden. Steckt er? Manche USB-Kabel "
                "uebertragen nur Strom und keine Daten - das ist die "
                "haeufigste Ursache.")
        try:
            self._s = serial.Serial(self.anschluss, GESCHWINDIGKEIT,
                                    timeout=geduld)
        except Exception as fehler:
            raise KeinPico("Anschluss %s nicht nutzbar: %s"
                           % (self.anschluss, fehler)) from fehler

    def __enter__(self) -> "Draht":
        return self

    def __exit__(self, *_) -> None:
        self.schliessen()

    def schliessen(self, weich_neustarten: bool = True) -> None:
        """Verbindung beenden - und den Pico wieder alleine laufen lassen.

        Strg-C haelt ein laufendes Programm an, Strg-D startet weich neu,
        sodass `main.py` (die WLAN-Bruecke) wieder hochfaehrt. Getrennt
        senden, siehe Modulkopf.
        """
        try:
            if weich_neustarten:
                self._s.write(b"\x03")
                time.sleep(0.3)
                self._s.write(b"\x04")
                time.sleep(0.2)
            self._s.close()
        except Exception:
            pass

    def leeren(self) -> None:
        self._s.reset_input_buffer()

    def abbrechen(self) -> None:
        """Ein laufendes Programm anhalten und an die Eingabezeile gehen."""
        self._s.write(b"\x03\x03")
        time.sleep(0.3)
        self._s.reset_input_buffer()

    def schreiben(self, text: str) -> None:
        self._s.write(text.encode() + b"\r\n")

    def lesen_bis(self, marke: str, geduld: float) -> str:
        """Lesen, bis `marke` auftaucht - oder die Geduld endet.

        Gibt zurueck, was gelesen wurde. Wer wissen will, ob es geklappt
        hat, prueft selbst auf die Marke.
        """
        ende = time.time() + geduld
        gesammelt = ""
        while time.time() < ende:
            gesammelt += self._s.read_all().decode("utf-8", "replace")
            if marke in gesammelt:
                return gesammelt
            time.sleep(0.05)
        return gesammelt

    def programm_starten(self, datei: str, geduld: float = 10.0) -> bool:
        """Ein Programm auf dem Pico starten und auf BEREIT warten."""
        self.abbrechen()
        self.schreiben("exec(open('%s').read())" % datei)
        return "BEREIT" in self.lesen_bis("BEREIT", geduld)

    def frage(self, befehl: str, geduld: float = 3.0) -> str:
        """Einen Befehl schicken und die Antwortzeile holen."""
        self.schreiben(befehl)
        roh = self.lesen_bis("OK", geduld)
        for zeile in roh.splitlines():
            zeile = zeile.strip()
            if zeile.startswith(("OK", "FEHLER")):
                return zeile
        return roh.strip() or "FEHLER keine Antwort"

    def frage_viele(self, befehl: str, geduld: float) -> list[str]:
        """Einen Befehl schicken und ALLE Antwortzeilen holen.

        Der Scan meldet je Fund eine Zeile und schliesst mit OK ab. Wer
        nur die erste Zeile liest, bekommt ein Geraet und verpasst den
        Rest.
        """
        self.schreiben(befehl)
        roh = self.lesen_bis("OK ", geduld)
        return [z.strip() for z in roh.splitlines()
                if z.strip().startswith(("OK", "FEHLER", "GERAET"))]

    def micropython_fassung(self) -> str | None:
        """Welche MicroPython-Fassung laeuft? None, wenn unklar."""
        self.abbrechen()
        self.schreiben("import sys; print('VERSION', sys.version)")
        roh = self.lesen_bis("VERSION", 5.0)
        for zeile in roh.splitlines():
            if zeile.strip().startswith("VERSION"):
                return zeile.strip()[len("VERSION"):].strip()
        return None

    def kann_bluetooth(self) -> bool:
        """Ist Bluetooth an Bord?

        Aeltere MicroPython-Fassungen (bis 1.19) haben es auf dem Pico W
        NICHT - und ohne Bluetooth kann die Bruecke nichts funken.
        """
        self.abbrechen()
        self.schreiben(
            "try:\r\n import bluetooth; print('BLE ja')\r\n"
            "except ImportError: print('BLE nein')")
        self.schreiben("")
        return "BLE ja" in self.lesen_bis("BLE ", 5.0)
