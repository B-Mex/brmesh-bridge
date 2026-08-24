"""Ein Licht je Raum.

Warum je RAUM und nicht je Lampe: Die Hersteller-App richtet Gruppen
ein und schaltet sie; einzelne Birnen anzusprechen geht zwar, trifft
aber nicht das, was im Haus eingerichtet ist. Im Alltag schaltet man
ohnehin das Zimmer.

**Der Weisskanal ist ein eigener Modus, keine Farbe.** Diese Lampen
haben getrennte LEDs fuer warmes und kaltes Weiss. Wer Weiss aus Rot,
Gruen und Blau mischt, bekommt ein blasses Lila - deshalb bietet die
Entitaet ColorMode.WHITE an, und Home Assistant schickt dann den
Weissbefehl statt einer Farbe.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ATTR_WHITE,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import befehle, raeume
from .bruecke import BrueckeFehler
from .const import (
    ATTR_LAST_COMMAND,
    ATTR_LAST_SENDER_AGE,
    DOMAIN,
    EFFECTS,
    HA_MAX,
)
from .koordinator import BrueckeKoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, eintrag: ConfigEntry,
                            hinzufuegen: AddEntitiesCallback) -> None:
    koordinator: BrueckeKoordinator = hass.data[DOMAIN][eintrag.entry_id]
    hinzufuegen(RaumLicht(koordinator, raum) for raum in koordinator.raeume)


class RaumLicht(CoordinatorEntity[BrueckeKoordinator], LightEntity, RestoreEntity):
    """Ein Raum voller BRMesh-Lampen."""

    # Bewusst NICHT has_entity_name: Sonst setzt Home Assistant den
    # Geraetenamen davor, und jede Lampe hiesse "BRMesh Bridge Buero".
    # Das Geraet ist hier die Bruecke, die Entitaeten sind Raeume - der
    # Raumname allein ist der richtige Name.
    _attr_has_entity_name = False
    _attr_supported_color_modes = {ColorMode.RGB, ColorMode.WHITE}
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_effect_list = EFFECTS

    def __init__(self, koordinator: BrueckeKoordinator, raum: str) -> None:
        super().__init__(koordinator)
        self._raum = raum
        # Aus "buero" wird "Büro" mit Schreibtisch-Symbol. Wer es anders
        # will, aendert es in Home Assistant je Entitaet - das gewinnt.
        self._attr_name, self._attr_icon = raeume.anzeige(raum)
        self._attr_unique_id = "%s_%s" % (koordinator.eintrag.entry_id, raum)
        self._attr_color_mode = ColorMode.WHITE
        self._attr_is_on = False
        self._attr_brightness = HA_MAX
        self._attr_rgb_color = (255, 255, 255)
        self._attr_effect = None
        self._letzter_befehl: str | None = None
        self._letztes_alter: int | None = None

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.eintrag.entry_id)},
            name="BRMesh Bridge",
            manufacturer="Raspberry Pi Pico W",
            model="BRMesh WLAN bridge",
            sw_version=self.coordinator.version,
            configuration_url=self.coordinator.bruecke.adresse,
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            ATTR_LAST_COMMAND: self._letzter_befehl,
            ATTR_LAST_SENDER_AGE: self._letztes_alter,
        }

    async def async_added_to_hass(self) -> None:
        """Nach einem Neustart den letzten bekannten Stand wiederherstellen.

        Die Lampen antworten nicht - ohne das stuende nach jedem
        Neustart von Home Assistant alles auf "aus", obwohl im Haus
        Licht brennt.
        """
        await super().async_added_to_hass()
        self.coordinator.lichter.append(self)
        alt = await self.async_get_last_state()
        if alt is not None and alt.state in ("on", "off"):
            self._attr_is_on = alt.state == "on"
            if (helligkeit := alt.attributes.get(ATTR_BRIGHTNESS)) is not None:
                self._attr_brightness = int(helligkeit)
            if (farbe := alt.attributes.get(ATTR_RGB_COLOR)) is not None:
                self._attr_rgb_color = tuple(farbe)
        self._aus_koordinator_lesen()

    async def async_will_remove_from_hass(self) -> None:
        if self in self.coordinator.lichter:
            self.coordinator.lichter.remove(self)
        await super().async_will_remove_from_hass()

    def _handle_coordinator_update(self) -> None:
        self._aus_koordinator_lesen()
        super()._handle_coordinator_update()

    def _aus_koordinator_lesen(self) -> None:
        """Uebernehmen, was ein anderer Absender zuletzt geschickt hat."""
        eintrag = (self.coordinator.data or {}).get(self._raum)
        if not eintrag:
            return
        befehl = eintrag.get("befehl")
        self._letztes_alter = eintrag.get("vor_s")
        if befehl == self._letzter_befehl:
            return                    # nichts Neues - meist unser eigener
        self._letzter_befehl = befehl

        zustand = befehle.zustand_aus_befehl(befehl)
        if zustand is None:
            return
        self._uebernehmen(zustand)

    def _uebernehmen(self, zustand: dict) -> None:
        self._attr_is_on = zustand.get("an", self._attr_is_on)
        if "helligkeit" in zustand:
            self._attr_brightness = zustand["helligkeit"]
        if "rgb" in zustand:
            self._attr_rgb_color = zustand["rgb"]
            self._attr_color_mode = ColorMode.RGB
            self._attr_effect = None
        if zustand.get("weiss"):
            self._attr_color_mode = ColorMode.WHITE
            self._attr_effect = None
        if "effekt" in zustand:
            self._attr_effect = zustand["effekt"]

    async def _senden(self, befehl: str) -> None:
        try:
            antwort = await self.coordinator.bruecke.schalten(self._raum, befehl)
        except BrueckeFehler as fehler:
            raise HomeAssistantError(
                "Funkbruecke antwortet nicht: %s" % fehler) from fehler
        self._letzter_befehl = befehl
        _LOGGER.debug("%s: %s -> %s", self._raum, befehl, antwort.get("art"))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Einschalten, faerben, dimmen - je nachdem, was HA mitschickt.

        Reihenfolge ist Absicht: Ein Effekt ueberschreibt alles andere
        (die Lampe faehrt ihn danach selbst weiter), sonst gewinnt eine
        ausdrueckliche Farbe, dann Weiss, dann die reine Helligkeit.
        """
        helligkeit = kwargs.get(ATTR_BRIGHTNESS, self._attr_brightness)

        if (effekt := kwargs.get(ATTR_EFFECT)) is not None:
            # Das Tempo kommt vom gemeinsamen Regler dieser Bruecke -
            # so laufen alle Raeume im selben Takt.
            befehl = befehle.befehl_effekt(effekt,
                                           self.coordinator.tempo_prozent)
            if befehl is None:
                raise HomeAssistantError("Unbekannter Effekt: %s" % effekt)
            await self._senden(befehl)
            self._attr_is_on = True
            self._attr_effect = effekt
            self.async_write_ha_state()
            return

        if (rgb := kwargs.get(ATTR_RGB_COLOR)) is not None:
            await self._senden(befehle.befehl_farbe(rgb, helligkeit))
            self._attr_rgb_color = tuple(rgb)
            self._attr_color_mode = ColorMode.RGB
        elif (weiss := kwargs.get(ATTR_WHITE)) is not None:
            # ATTR_WHITE traegt die gewuenschte Helligkeit selbst.
            helligkeit = weiss
            await self._senden(befehle.befehl_weiss(helligkeit))
            self._attr_color_mode = ColorMode.WHITE
        elif ATTR_BRIGHTNESS in kwargs and self._attr_is_on:
            # Nur dimmen. Die Bruecke baut dafuer ein Byte OHNE Ein-Bit -
            # mit Ein-Bit wuerde die Lampe den Wert stillschweigend
            # verwerfen und blosss "an" verstehen.
            await self._senden(befehle.befehl_helligkeit(helligkeit))
        else:
            await self._senden(befehle.befehl_einschalten(
                helligkeit if ATTR_BRIGHTNESS in kwargs else None))

        self._attr_is_on = True
        self._attr_brightness = helligkeit
        self._attr_effect = None
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._senden(befehle.befehl_ausschalten())
        self._attr_is_on = False
        self._attr_effect = None
        self.async_write_ha_state()
