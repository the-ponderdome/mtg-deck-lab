"""Which piece of Magic art each page shows behind it.

All art is Scryfall's `art_crop` image of a card in the database (see
`Card.art_crop`), shown with the card's name and artist. Scenic pieces come
from `SCENES`, a short hand-picked list of lands; a name missing from the
database is skipped.
"""

import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import db
from .cards import Card

# Scenic land art, with the colors each scene stands for (used to match a
# deck's main color). Empty colors: a landscape that fits any page.
SCENES = [
    ("Castle Ardenvale", "W"),
    ("Windswept Heath", "WG"),
    ("Flooded Strand", "WU"),
    ("Arid Mesa", "RW"),
    ("Mystic Sanctuary", "U"),
    ("Tolaria West", "U"),
    ("Urborg, Tomb of Yawgmoth", "B"),
    ("Castle Locthwain", "B"),
    ("Polluted Delta", "UB"),
    ("Valakut, the Molten Pinnacle", "R"),
    ("Shivan Gorge", "R"),
    ("Scalding Tarn", "UR"),
    ("Boseiju, Who Endures", "G"),
    ("Misty Rainforest", "GU"),
    ("Wooded Foothills", "RG"),
    ("Horizon Canopy", "GW"),
    ("Myriad Landscape", ""),
    ("Glacial Chasm", ""),
    ("Exotic Orchard", ""),
    ("Mirrorpool", ""),
]


@dataclass(frozen=True)
class Art:
    name: str
    artist: str
    oracle_id: str
    url: str
    colors: str = ""  # the colors it stands for, like "WU"

    @property
    def tint(self) -> str:
        """One letter for the accent color: W, U, B, R, G, M (several) or C (none)."""
        return self.colors if len(self.colors) == 1 else ("M" if self.colors else "C")


def card_art(card: Card | None) -> Art | None:
    if card is None or not card.art_crop:
        return None
    return Art(card.name, card.artist, card.oracle_id, card.art_crop, card.colors or card.identity)


class Gallery:
    """The scenic art, looked up once per card database (a refresh reloads it)."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self._stamp = None
        self._scenes: list[Art] = []

    def scenes(self) -> list[Art]:
        try:
            stamp = self.db_path.stat().st_mtime_ns
        except OSError:
            return []
        if stamp != self._stamp:
            con = db.connect(self.db_path)
            try:
                self._scenes = load_scenes(con)
            finally:
                con.close()
            self._stamp = stamp
        return self._scenes

    def pick(self, color: str = "") -> Art | None:
        """A random scene; with a color, one that stands for that color (alone if possible)."""
        scenes = self.scenes()
        if color:
            alone = [a for a in scenes if a.colors == color]
            scenes = alone or [a for a in scenes if color in a.colors] or scenes
        return random.choice(scenes) if scenes else None


def load_scenes(con) -> list[Art]:
    ids = db.find_ids_by_names(con, [name for name, _ in SCENES])
    cards = db.cards_by_ids(con, ids.values())
    out = []
    for name, colors in SCENES:
        art = card_art(cards.get(ids.get(name)))
        if art:
            out.append(Art(art.name, art.artist, art.oracle_id, art.url, colors))
    return out


def deck_art(gallery: Gallery, deck, report) -> Art | None:
    """The commander's art, or a scene in the deck's main color."""
    for dc in deck.commanders:
        art = card_art(dc.card)
        if art:
            return art
    pips = Counter({row["color"]: row["pips"] for row in report.colors if row["color"] in "WUBRG"})
    main = next((c for c, n in pips.most_common(1) if n), "")
    return gallery.pick(main) if main else gallery.pick()
