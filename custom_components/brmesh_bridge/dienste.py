"""Dienste zum Anlernen - Raeume finden und benennen, ohne Kabel.

Warum es das gibt: Die Lampen sind in der Hersteller-App in Gruppen
("Raeume") eingeteilt, und diese Einteilung steht nirgends abrufbar -
sie steckt nur in den Funkspruechen. Wer eine neue Gruppe anlegt, muss
sie der Bruecke also erst beibringen.

Der Weg dafuer braucht **keinen Rechner und kein USB-Kabel**:

1. `brmesh_bridge.lauschen` aufrufen und waehrenddessen in der App den
   gewuenschten Raum schalten. Der Dienst meldet die gehoerten Nummern
   und sagt dazu, welche schon einen Namen haben.
2. `brmesh_bridge.raum_anlernen` mit Nummer und Wunschnamen aufrufen.
   Danach laedt die Integration sich selbst neu, und der Raum ist als
   Lampe da.

Beide Dienste liefern ihr Ergebnis zurueck (Entwicklerwerkzeuge ->
Aktionen -> "Antwort anzeigen"), damit man die Nummern sieht, ohne im
Protokoll zu suchen.
"""

from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .bruecke import BrueckeFehler
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

DIENST_LAUSCHEN = "lauschen"
DIENST_ANLERNEN = "raum_anlernen"
DIENST_VERGESSEN = "raum_vergessen"

SCHEMA_LAUSCHEN = vol.Schema({
    vol.Optional("sekunden", default=10): vol.All(
        vol.Coerce(int), vol.Range(min=1, max=25)),
})

SCHEMA_ANLERNEN = vol.Schema({
    vol.Required("nummer"): vol.All(vol.Coerce(int), vol.Range(min=1, max=255)),
    vol.Required("name"): cv.string,
})

SCHEMA_VERGESSEN = vol.Schema({
    vol.Required("name"): cv.string,
})


def _koordinator(hass: HomeAssistant):
    """Die eine eingerichtete Bruecke holen.

    Mehrere Bruecken gleichzeitig sind moeglich, aber selten. Statt die
    Dienste mit einer Auswahl zu belasten, gilt: Gibt es genau eine,
    wird die genommen; gibt es mehrere, sagen wir das ehrlich.
    """
    eintraege = list((hass.data.get(DOMAIN) or {}).values())
    if not eintraege:
        raise HomeAssistantError("Keine BRMesh-Bruecke eingerichtet.")
    if len(eintraege) > 1:
        raise HomeAssistantError(
            "Es sind mehrere Bruecken eingerichtet - dieser Dienst kann "
            "noch nicht auswaehlen.")
    return eintraege[0]


async def dienste_anmelden(hass: HomeAssistant) -> None:
    """Die Anlern-Dienste bereitstellen (einmal je Home Assistant)."""

    async def lauschen(aufruf: ServiceCall) -> ServiceResponse:
        koordinator = _koordinator(hass)
        sekunden = aufruf.data["sekunden"]
        try:
            antwort = await koordinator.bruecke.lauschen(sekunden * 1000)
        except BrueckeFehler as fehler:
            raise HomeAssistantError(str(fehler)) from fehler

        bekannt = antwort.get("bekannt") or {}
        gefunden = antwort.get("raeume") or []
        ergebnis = {
            "gehoerte_pakete": antwort.get("pakete", 0),
            # Wie viele davon sich entschluesseln liessen. Ohne diese
            # Zahl sieht "gehoert, aber nichts erkannt" genauso aus wie
            # "nichts gehoert" - und man sucht den Fehler an der
            # falschen Stelle.
            "davon_gedeutet": antwort.get("gedeutet", 0),
            "raeume": gefunden,
            "schon_benannt": bekannt,
            "neu": [n for n in gefunden if str(n) not in bekannt],
            "einzelne_lampen": antwort.get("lampen") or [],
        }
        # Nur wenn der Schluessel der Bruecke NICHT zu den gehoerten
        # Lampen passt, meldet sie den richtigen mit. Das gehoert in die
        # Antwort - sonst sucht jemand stundenlang den Fehler woanders.
        if antwort.get("mesh_key"):
            ergebnis["mesh_key_passt_nicht"] = True
            ergebnis["gehoerter_mesh_key"] = antwort["mesh_key"]
        # Drei verschiedene Lagen, drei verschiedene Hinweise - sie
        # brauchen naemlich voellig verschiedene naechste Schritte.
        if not antwort.get("pakete"):
            ergebnis["hinweis"] = (
                "Nichts gehoert. Die Lampen funken nur, WAEHREND die "
                "Hersteller-App einen Befehl sendet - also waehrend des "
                "Lauschens in der App druecken.")
        elif not antwort.get("gedeutet"):
            ergebnis["hinweis"] = (
                "Funk gehoert, aber nichts davon liess sich entschluesseln. "
                "Meist gehoeren die Lampen zu einem anderen Mesh-Schluessel "
                "als dem, den diese Bruecke kennt.")
        elif not gefunden:
            ergebnis["hinweis"] = (
                "Kein Raumbefehl gehoert. Zum Anlernen in der "
                "Hersteller-App eine GRUPPE (einen Raum) schalten, nicht "
                "eine einzelne Lampe.")

        # Einzelne Lampen IMMER erklaeren, auch wenn nebenbei Raeume
        # gefunden wurden. Sonst steht da eine Nummer, mit der niemand
        # etwas anfangen kann - und der Grund (die Lampe haengt in
        # keinem Raum) bleibt im Dunkeln.
        if ergebnis["einzelne_lampen"]:
            ergebnis["einzelne_lampen_hinweis"] = (
                "Diese Lampen (Nummer %s) wurden EINZELN angesprochen und "
                "gehoeren zu keinem Raum. So lassen sie sich nicht "
                "einbinden - diese Integration schaltet Raeume. Ordne sie "
                "in der Hersteller-App zuerst einem Raum (einer Gruppe) "
                "zu. Danach hier erneut lauschen und dabei DIESEN RAUM in "
                "der App schalten: dann erscheint eine Raumnummer, die "
                "sich mit \"Raum anlernen\" benennen laesst."
                % ", ".join(str(n) for n in ergebnis["einzelne_lampen"]))
        return ergebnis

    async def raum_anlernen(aufruf: ServiceCall) -> ServiceResponse:
        koordinator = _koordinator(hass)
        try:
            antwort = await koordinator.bruecke.raum_merken(
                aufruf.data["name"], aufruf.data["nummer"])
        except BrueckeFehler as fehler:
            raise HomeAssistantError(str(fehler)) from fehler
        # Neu laden, damit der Raum sofort als Lampe erscheint.
        hass.async_create_task(
            hass.config_entries.async_reload(koordinator.eintrag.entry_id))
        return {"raeume": antwort.get("raeume") or {},
                "gemerkt": antwort.get("gemerkt")}

    async def raum_vergessen(aufruf: ServiceCall) -> ServiceResponse:
        koordinator = _koordinator(hass)
        try:
            antwort = await koordinator.bruecke.raum_vergessen(
                aufruf.data["name"])
        except BrueckeFehler as fehler:
            raise HomeAssistantError(str(fehler)) from fehler
        hass.async_create_task(
            hass.config_entries.async_reload(koordinator.eintrag.entry_id))
        return {"raeume": antwort.get("raeume") or {},
                "vergessen": antwort.get("vergessen")}

    for name, wirkung, schema in (
            (DIENST_LAUSCHEN, lauschen, SCHEMA_LAUSCHEN),
            (DIENST_ANLERNEN, raum_anlernen, SCHEMA_ANLERNEN),
            (DIENST_VERGESSEN, raum_vergessen, SCHEMA_VERGESSEN)):
        if not hass.services.has_service(DOMAIN, name):
            hass.services.async_register(
                DOMAIN, name, wirkung, schema=schema,
                supports_response=SupportsResponse.ONLY)
