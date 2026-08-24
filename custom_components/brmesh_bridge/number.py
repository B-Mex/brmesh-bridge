"""Ein Regler fuer die Disko-Geschwindigkeit - fuer alle Raeume zugleich.

Warum EIN Regler und nicht einer je Raum: Die Lampen fahren den Effekt
selbstaendig weiter, jede fuer sich. Wer in jedem Zimmer ein anderes
Tempo einstellt, bekommt kein schoeneres Bild, sondern nur mehr
Regler - und muss sie einzeln nachziehen. Ein gemeinsames Tempo ist das,
was man im Alltag will.

**Der Regler laeuft herum**: 100 % ist schnell. Die Lampe will dafuer
die kleine Zahl (2), fuer langsam die grosse (200). Die Umrechnung macht
`befehle.tempo_aus_prozent` - siehe dort, warum das eine Falle ist.

Aendert man das Tempo, wird es sofort an alle Raeume geschickt, die
gerade Disko fahren. Sonst muesste man erst den Regler stellen und dann
jeden Raum neu anstossen - das faellt beim Ausprobieren sofort
unangenehm auf.
"""

from __future__ import annotations

import logging

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN, EFFECT_DISCO, TEMPO_VORGABE
from .koordinator import BrueckeKoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, eintrag: ConfigEntry,
                            hinzufuegen: AddEntitiesCallback) -> None:
    koordinator: BrueckeKoordinator = hass.data[DOMAIN][eintrag.entry_id]
    hinzufuegen([DiskoTempo(koordinator)])


class DiskoTempo(NumberEntity, RestoreEntity):
    """Wie schnell der Diskomodus die Farben wechselt."""

    _attr_has_entity_name = False
    _attr_name = "Disko-Tempo"
    _attr_icon = "mdi:speedometer"
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 5
    _attr_native_unit_of_measurement = "%"
    _attr_mode = NumberMode.SLIDER

    def __init__(self, koordinator: BrueckeKoordinator) -> None:
        self._koordinator = koordinator
        self._attr_unique_id = "%s_disko_tempo" % koordinator.eintrag.entry_id
        self._attr_native_value = TEMPO_VORGABE

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._koordinator.eintrag.entry_id)})

    async def async_added_to_hass(self) -> None:
        """Den zuletzt eingestellten Wert wiederherstellen."""
        await super().async_added_to_hass()
        alt = await self.async_get_last_state()
        if alt is not None:
            try:
                self._attr_native_value = float(alt.state)
            except (TypeError, ValueError):
                pass          # "unknown" o.ae. - dann bleibt die Vorgabe
        self._koordinator.tempo_prozent = self._attr_native_value

    async def async_set_native_value(self, value: float) -> None:
        self._attr_native_value = value
        self._koordinator.tempo_prozent = value
        self.async_write_ha_state()
        await self._laufende_nachziehen()

    async def _laufende_nachziehen(self) -> None:
        """Das neue Tempo an alle Raeume schicken, die gerade Disko fahren.

        Raeume, die etwas anderes tun, bleiben unangetastet - ein
        Tempowechsel darf kein Licht anschalten. Gefragt werden nur die
        Lichter DIESER Bruecke; sie haben sich beim Start selbst
        angemeldet.
        """
        from .const import EFFECT_DISCO as _DISKO

        for licht in list(self._koordinator.lichter):
            if licht.is_on and licht.effect == _DISKO:
                await licht.async_turn_on(effect=_DISKO)
