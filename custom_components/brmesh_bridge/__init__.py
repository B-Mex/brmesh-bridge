"""BRMesh Bridge - BRMesh-/Broadlink-Fastcon-Lampen ohne Hersteller-Cloud.

Die Lampen hoeren auf BLE-Rundrufe, die Home Assistant selbst nicht
senden kann. Das uebernimmt ein Raspberry Pi Pico W im WLAN. Diese
Integration spricht ihn direkt an - **kein weiterer Rechner in der
Kette**: Faellt sonst irgendetwas im Haus aus, schaltet das Licht
trotzdem.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .bruecke import Bruecke, BrueckeFehler
from .const import DOMAIN
from .dienste import dienste_anmelden
from .koordinator import BrueckeKoordinator

_LOGGER = logging.getLogger(__name__)

PLATTFORMEN: list[Platform] = [Platform.LIGHT, Platform.NUMBER]


async def async_setup_entry(hass: HomeAssistant, eintrag: ConfigEntry) -> bool:
    """Eine eingerichtete Bruecke hochfahren."""
    adresse = "http://%s:%d" % (eintrag.data[CONF_HOST], eintrag.data[CONF_PORT])
    bruecke = Bruecke(async_get_clientsession(hass), adresse,
                      eintrag.data[CONF_TOKEN])

    koordinator = BrueckeKoordinator(hass, bruecke, eintrag)
    try:
        await koordinator.erste_abfrage()
    except BrueckeFehler as fehler:
        # ConfigEntryNotReady statt eines harten Fehlers: Nach einem
        # Stromausfall braucht der Router laenger als Home Assistant.
        # Es waere unschoen, wenn die Lampen dann bis zum naechsten
        # Neustart von Hand wiederbelebt werden muessten.
        raise ConfigEntryNotReady(str(fehler)) from fehler

    hass.data.setdefault(DOMAIN, {})[eintrag.entry_id] = koordinator
    await dienste_anmelden(hass)
    await hass.config_entries.async_forward_entry_setups(eintrag, PLATTFORMEN)
    eintrag.async_on_unload(eintrag.add_update_listener(_neu_laden))
    return True


async def async_unload_entry(hass: HomeAssistant, eintrag: ConfigEntry) -> bool:
    """Eine Bruecke wieder abbauen."""
    geladen = await hass.config_entries.async_unload_platforms(eintrag, PLATTFORMEN)
    if geladen:
        hass.data[DOMAIN].pop(eintrag.entry_id, None)
    return geladen


async def _neu_laden(hass: HomeAssistant, eintrag: ConfigEntry) -> None:
    await hass.config_entries.async_reload(eintrag.entry_id)
