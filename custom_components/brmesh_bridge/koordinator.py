"""Fragt die Bruecke regelmaessig nach ihrem Zustand.

**Warum ueberhaupt abfragen, wo die Lampen doch nichts zurueckmelden?**
Nicht wegen der Lampen - wegen der anderen Absender. Dieselbe Bruecke
darf von mehreren Seiten benutzt werden (Home Assistant, ein
Sprachassistent, ein Skript). Sie merkt sich je Raum den zuletzt
gesendeten Befehl, und dieser Abgleich sorgt dafuer, dass die Karte in
Home Assistant nicht "aus" zeigt, waehrend die Lampe leuchtet.

Das ist Zustandsaustausch, keine Abhaengigkeit: Faellt die Abfrage aus,
behaelt Home Assistant einfach seinen eigenen letzten Stand und
schaltet weiter.

Was die Bruecke NICHT weiss: was jemand mit der Hersteller-App
geschaltet hat. Die funkt an den Lampen vorbei direkt per Bluetooth.
Das ist die Grenze des Verfahrens, kein Fehler.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .bruecke import Bruecke, BrueckeFehler
from .const import DOMAIN, TEMPO_VORGABE, UPDATE_INTERVAL

_LOGGER = logging.getLogger(__name__)


class BrueckeKoordinator(DataUpdateCoordinator[dict]):
    """Haelt Raumliste und letzten Befehl je Raum aktuell."""

    def __init__(self, hass: HomeAssistant, bruecke: Bruecke,
                 eintrag: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN,
                         update_interval=UPDATE_INTERVAL)
        self.bruecke = bruecke
        self.eintrag = eintrag
        self.raeume: list[str] = []
        self.version: str = "?"
        self.kennung: str | None = None
        # Das gemeinsame Disko-Tempo (Reglerstellung 0-100, 100 =
        # schnell). Es wohnt hier und nicht in der Reglerentitaet,
        # damit die Lichter es lesen koennen, ohne den Umweg ueber
        # Zustandsabfragen zu gehen.
        self.tempo_prozent: float = TEMPO_VORGABE
        # Die Lichter dieser Bruecke - sie melden sich selbst an. So
        # trifft ein Tempowechsel genau sie und keine fremden Lampen,
        # die zufaellig auch einen Effekt "Disko" kennen.
        self.lichter: list = []

    async def erste_abfrage(self) -> None:
        """Beim Hochfahren: Raumliste und Version holen."""
        status = await self.bruecke.status()
        self.raeume = list(status.get("raeume") or [])
        self.version = str(status.get("version", "?"))
        self.kennung = status.get("id")
        await self.async_config_entry_first_refresh()

    async def _async_update_data(self) -> dict:
        try:
            return await self.bruecke.zustand()
        except BrueckeFehler as fehler:
            raise UpdateFailed(str(fehler)) from fehler
