"""Der Draht zur Funkbruecke - HTTP, mehr nicht.

Die Bruecke ist ein Raspberry Pi Pico W im WLAN. Sie spricht JSON und
nimmt nur benannte Raeume und Befehle an; rohe Funkpakete kann man ihr
nicht unterschieben. Was sie kann:

    GET  /status    Version, Raeume, Kennung        (ohne Token)
    GET  /zustand   letzter Befehl je Raum          (ohne Token)
    POST /licht     schalten                        (Token)
    POST /pruef     Paket bauen, aber NICHT funken  (Token)

`/pruef` ist der Grund, warum die Einrichtung das Token pruefen kann,
ohne im Haus das Licht anzuschalten.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import aiohttp

from . import befehle
from .const import REQUEST_TIMEOUT, SPERRFRIST

_LOGGER = logging.getLogger(__name__)


class BrueckeFehler(Exception):
    """Die Bruecke ist nicht erreichbar oder antwortet nicht sinnvoll."""


class BrueckeAbgewiesen(BrueckeFehler):
    """Die Bruecke hat geantwortet, lehnt aber ab (meist: falsches Token)."""


class Bruecke:
    """Ein Zugang zu einer Funkbruecke."""

    def __init__(self, sitzung: aiohttp.ClientSession, adresse: str,
                 token: str) -> None:
        self._sitzung = sitzung
        self._adresse = adresse.rstrip("/")
        self._token = token
        # EINE Anfrage nach der anderen. Der Pico hat wenig Speicher und
        # eine kurze Warteschlange; ruft Home Assistant bei "alle Raeume"
        # neun Lampen gleichzeitig auf, brechen sonst Verbindungen ab
        # ("Remote end closed connection"). Am 24.08.2026 nachgemessen:
        # 7 von 9 kamen an. Nacheinander kommen alle an.
        #
        # Es ist ohnehin ehrlicher so: Der Funkchip kann nur EINEN
        # Rundruf gleichzeitig senden. Gleichzeitigkeit gaebe es hier
        # also gar nicht zu gewinnen.
        self._reihe = asyncio.Lock()
        # Bis wann nach einem Fehlschlag gar nicht erst versucht wird.
        self._flaute_bis = 0.0

    @property
    def adresse(self) -> str:
        return self._adresse

    async def _rufen(self, methode: str, pfad: str,
                     daten: dict | None = None,
                     zeitgrenze: float | None = None) -> dict[str, Any]:
        kopf = {"X-Token": self._token} if methode == "POST" else {}

        # Ist die Bruecke gerade nachweislich weg, sofort aufgeben -
        # nicht anstellen und die Zeitgrenze nochmal abwarten. Das ist
        # der Unterschied zwischen "der Schalter sagt Bescheid" und "die
        # Oberflaeche haengt".
        if time.monotonic() < self._flaute_bis:
            raise BrueckeFehler(
                "Bruecke war eben nicht erreichbar - es wird gleich "
                "wieder versucht")

        try:
            async with self._reihe:
                # ZWEITE Probe, jetzt an der Reihe: Zwischen der ersten
                # und diesem Punkt kann die Bruecke ausgefallen sein.
                # Bei "alle Raeume" kommen neun Anfragen gleichzeitig an
                # und rutschen alle durch die erste Probe, bevor die
                # erste ueberhaupt scheitern konnte - ohne diese zweite
                # wartet jede von ihnen ihre volle Zeitgrenze ab.
                if time.monotonic() < self._flaute_bis:
                    raise BrueckeFehler(
                        "Bruecke war eben nicht erreichbar - es wird "
                        "gleich wieder versucht")
                async with asyncio.timeout(zeitgrenze or REQUEST_TIMEOUT):
                    antwort = await self._sitzung.request(
                        methode, self._adresse + pfad, json=daten, headers=kopf)
                    rumpf = await antwort.json(content_type=None)
        except BrueckeFehler:
            raise                     # schon erklaert, nicht neu verpacken
        except aiohttp.ClientError as fehler:
            self._flaute_bis = time.monotonic() + SPERRFRIST
            raise BrueckeFehler("Bruecke nicht erreichbar: %s" % fehler) from fehler
        except TimeoutError as fehler:
            self._flaute_bis = time.monotonic() + SPERRFRIST
            raise BrueckeFehler("Bruecke antwortet nicht") from fehler
        except ValueError as fehler:
            raise BrueckeFehler("Bruecke antwortet kein JSON") from fehler

        # Sie ist wieder da - Sperrfrist aufheben.
        self._flaute_bis = 0.0

        if antwort.status == 401:
            raise BrueckeAbgewiesen("Token stimmt nicht")
        if antwort.status >= 400:
            grund = (rumpf or {}).get("fehler", "Fehler %d" % antwort.status)
            raise BrueckeAbgewiesen(str(grund))
        if not isinstance(rumpf, dict):
            raise BrueckeFehler("unerwartete Antwort")
        return rumpf

    async def status(self) -> dict[str, Any]:
        """Version, Raeume und (ab Firmware 2.1) die Geraetekennung."""
        return await self._rufen("GET", "/status")

    async def zustand(self) -> dict[str, Any]:
        """Was zuletzt je Raum gesendet wurde - von wem auch immer."""
        return await self._rufen("GET", "/zustand")

    async def schalten(self, raum: str, befehl: str) -> dict[str, Any]:
        """Einen benannten Befehl an einen Raum schicken."""
        return await self._rufen("POST", "/licht",
                                 {"raum": raum, "befehl": befehl})

    async def lauschen(self, ms: int = 8000) -> dict[str, Any]:
        """Dem Funk zuhoeren und melden, welche Raeume angesprochen wurden.

        Das ist der Weg zum Anlernen ohne Kabel: Wer in der
        Hersteller-App einen Raum schaltet, funkt dessen Nummer mit -
        die Bruecke hoert sie und liest sie ab. Gefunkt wird dabei nichts.
        """
        # Zeitgrenze laenger als die Lauschdauer - sonst bricht der
        # Aufruf ab, waehrend die Bruecke noch zuhoert.
        return await self._rufen("POST", "/lauschen", {"ms": int(ms)},
                                 zeitgrenze=befehle.lausch_zeitgrenze(ms))

    async def raum_merken(self, name: str, nummer: int) -> dict[str, Any]:
        """Einen gehoerten Raum benennen und dauerhaft speichern."""
        return await self._rufen("POST", "/raum",
                                 {"name": name, "nummer": int(nummer)})

    async def raum_vergessen(self, name: str) -> dict[str, Any]:
        """Einen Raum wieder aus der Bruecke entfernen."""
        return await self._rufen("POST", "/raum",
                                 {"name": name, "entfernen": True})

    async def token_pruefen(self, raum: str) -> None:
        """Prueft das Token, ohne Licht zu schalten.

        `/pruef` baut das Paket und wirft es weg. Ohne diesen Weg
        muesste die Einrichtung im Haus eine Lampe anschalten, nur um zu
        sehen, ob das Token stimmt.
        """
        await self._rufen("POST", "/pruef",
                          {"raum": raum, "befehl": "an", "sequenz": 1})
