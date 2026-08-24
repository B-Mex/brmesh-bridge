"""Anzeigename und Symbol je Raum - damit es ohne Nacharbeit gut aussieht.

Die Raumnamen der Bruecke sind bewusst klein und ohne Umlaute
(`buero`, `kueche`): Sie laufen als Text ueber die Leitung, und manche
Absender lassen dort nur `[A-Za-z0-9_.-]` durch. Zum Anschauen taugt das
nur maessig - "Buero" ist kein Wort.

Diese Tabelle uebersetzt zurueck: aus `buero` wird **Büro** mit einem
Schreibtisch-Symbol. Was nicht in der Tabelle steht, bekommt einen
sauberen Grossbuchstaben und eine Gluehbirne - nie einen Fehler.

Die Symbolauswahl stammt aus einem echten Haushalt, nicht aus dem
Katalog: Besteck fuers Esszimmer, Sofa fuers Wohnzimmer, Teddy fuers
Kinderzimmer, Herd fuer die Kueche. Wem etwas anderes lieber ist, aendert
es in Home Assistant je Entitaet - das ueberschreibt, was hier steht.
"""

from __future__ import annotations

STANDARD_SYMBOL = "mdi:lightbulb"

# raum -> (Anzeigename, Symbol). Deutsch und Englisch, dazu die
# gaengigen Schreibweisen ohne Umlaut.
RAEUME: dict[str, tuple[str, str]] = {
    # Wohnen
    "wohnzimmer": ("Wohnzimmer", "mdi:sofa"),
    "living_room": ("Living room", "mdi:sofa"),
    "livingroom": ("Living room", "mdi:sofa"),
    "esszimmer": ("Esszimmer", "mdi:silverware-fork-knife"),
    "essbereich": ("Essbereich", "mdi:silverware-fork-knife"),
    "dining_room": ("Dining room", "mdi:silverware-fork-knife"),
    "kueche": ("Küche", "mdi:stove"),
    "kuche": ("Küche", "mdi:stove"),
    "kitchen": ("Kitchen", "mdi:stove"),
    # Schlafen
    "schlafzimmer": ("Schlafzimmer", "mdi:bed-king"),
    "bedroom": ("Bedroom", "mdi:bed-king"),
    "kinderzimmer": ("Kinderzimmer", "mdi:teddy-bear"),
    "kinderbett": ("Kinderbett", "mdi:bed"),
    "kids_room": ("Kids room", "mdi:teddy-bear"),
    "nursery": ("Nursery", "mdi:bed"),
    "gaestezimmer": ("Gästezimmer", "mdi:bed-outline"),
    "gastezimmer": ("Gästezimmer", "mdi:bed-outline"),
    "guest_room": ("Guest room", "mdi:bed-outline"),
    # Arbeiten
    "buero": ("Büro", "mdi:desk"),
    "buro": ("Büro", "mdi:desk"),
    "arbeitszimmer": ("Arbeitszimmer", "mdi:desk"),
    "office": ("Office", "mdi:desk"),
    "werkstatt": ("Werkstatt", "mdi:hammer-wrench"),
    "workshop": ("Workshop", "mdi:hammer-wrench"),
    # Durchgang
    "flur": ("Flur", "mdi:door-open"),
    "diele": ("Diele", "mdi:door-open"),
    "hallway": ("Hallway", "mdi:door-open"),
    "treppenhaus": ("Treppenhaus", "mdi:stairs"),
    "stairs": ("Stairs", "mdi:stairs"),
    "eingang": ("Eingang", "mdi:door"),
    "entrance": ("Entrance", "mdi:door"),
    # Nass
    "bad": ("Bad", "mdi:shower"),
    "badezimmer": ("Badezimmer", "mdi:shower"),
    "bathroom": ("Bathroom", "mdi:shower"),
    "wc": ("WC", "mdi:toilet"),
    # Nebenraeume
    "keller": ("Keller", "mdi:home-floor-negative-1"),
    "basement": ("Basement", "mdi:home-floor-negative-1"),
    "dachboden": ("Dachboden", "mdi:home-roof"),
    "attic": ("Attic", "mdi:home-roof"),
    "garage": ("Garage", "mdi:garage"),
    "abstellraum": ("Abstellraum", "mdi:package-variant-closed"),
    "waschkueche": ("Waschküche", "mdi:washing-machine"),
    "waschkuche": ("Waschküche", "mdi:washing-machine"),
    "laundry": ("Laundry", "mdi:washing-machine"),
    # Draussen
    "garten": ("Garten", "mdi:flower"),
    "garden": ("Garden", "mdi:flower"),
    "terrasse": ("Terrasse", "mdi:table-chair"),
    "terrace": ("Terrace", "mdi:table-chair"),
    "balkon": ("Balkon", "mdi:balcony"),
    "balcony": ("Balcony", "mdi:balcony"),
}


def anzeige(raum: str) -> tuple[str, str]:
    """(Anzeigename, Symbol) fuer einen Raumnamen der Bruecke.

    Unbekannte Raeume bekommen einen lesbaren Namen und die Gluehbirne -
    lieber schlicht als falsch. Aus `mein_zimmer` wird "Mein Zimmer".
    """
    schluessel = str(raum).strip().lower()
    if schluessel in RAEUME:
        return RAEUME[schluessel]
    lesbar = schluessel.replace("_", " ").replace("-", " ").strip()
    return (lesbar.title() or str(raum)), STANDARD_SYMBOL
