"""Einrichtung im Browser - Adresse, Port, Token, fertig.

Geprueft wird in zwei Schritten, damit die Fehlermeldung sagt, was
wirklich los ist:

1. `GET /status` - ist da ueberhaupt eine Bruecke? (ohne Token)
2. `POST /pruef` - stimmt das Token? (baut ein Paket, funkt es NICHT)

Ohne den zweiten Schritt wuerde ein falsches Token erst beim ersten
Lichtschalten auffallen. Ohne `/pruef` muesste man dafuer im Haus eine
Lampe anschalten.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .bruecke import Bruecke, BrueckeAbgewiesen, BrueckeFehler
from .const import DEFAULT_NAME, DEFAULT_PORT, DOMAIN

_LOGGER = logging.getLogger(__name__)

SCHEMA = vol.Schema({
    vol.Required(CONF_HOST): str,
    vol.Required(CONF_PORT, default=DEFAULT_PORT): int,
    vol.Required(CONF_TOKEN): str,
})


class BrmeshBridgeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Fragt ab, was die Integration braucht - und prueft es sofort."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        fehler: dict[str, str] = {}

        if user_input is not None:
            adresse = "http://%s:%d" % (user_input[CONF_HOST], user_input[CONF_PORT])
            bruecke = Bruecke(async_get_clientsession(self.hass), adresse,
                              user_input[CONF_TOKEN])
            try:
                status = await bruecke.status()
                raeume = list(status.get("raeume") or [])
                if not raeume:
                    fehler["base"] = "keine_raeume"
                else:
                    # Token pruefen, ohne Licht zu schalten.
                    await bruecke.token_pruefen(raeume[0])
            except BrueckeAbgewiesen:
                fehler[CONF_TOKEN] = "falsches_token"
            except BrueckeFehler:
                fehler["base"] = "nicht_erreichbar"

            if not fehler:
                # Die Geraetekennung ist die MAC des WLAN-Chips: Sie
                # ueberlebt einen IP-Wechsel. Aeltere Firmware kennt sie
                # nicht - dann muss die Adresse herhalten.
                kennung = status.get("id") or "%s:%d" % (
                    user_input[CONF_HOST], user_input[CONF_PORT])
                await self.async_set_unique_id(str(kennung))
                self._abort_if_unique_id_configured(updates=dict(user_input))
                return self.async_create_entry(title=DEFAULT_NAME,
                                               data=user_input)

        return self.async_show_form(step_id="user", data_schema=SCHEMA,
                                    errors=fehler)
