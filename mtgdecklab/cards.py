"""The Card type the site and the deck checker work with."""

import re
from dataclasses import dataclass, field

from .util import main_type

_ANY_NUMBER = re.compile(r"a deck can have any number of cards named", re.I)
_UP_TO = re.compile(r"a deck can have up to (\w+) cards named", re.I)
_WORD_NUMBERS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}

# Keywords that let two cards share the command zone.
PAIR_KEYWORDS = ("Partner", "Partner with", "Friends forever", "Choose a background", "Doctor's companion")


@dataclass
class Card:
    name: str
    type_line: str = ""
    mana_cost: str = ""
    cmc: float = 0
    oracle_text: str = ""
    colors: str = ""  # like "WU"
    identity: str = ""
    legalities: dict = field(default_factory=dict)
    keywords: list = field(default_factory=list)
    produced_mana: list = field(default_factory=list)
    roles: set = field(default_factory=set)
    tags: list = field(default_factory=list)
    faces: list = field(default_factory=list)
    id: int = 0
    oracle_id: str = ""
    layout: str = "normal"
    main_type: str = ""
    power: str | None = None
    toughness: str | None = None
    loyalty: str | None = None
    defense: str | None = None
    image_small: str | None = None
    image_normal: str | None = None
    image_large: str | None = None
    prices: dict = field(default_factory=dict)
    game_changer: bool = False
    reserved: bool = False
    edhrec_rank: int | None = None
    rarity: str = ""
    set_code: str = ""
    set_name: str = ""
    released_at: str = ""
    artist: str = ""
    scryfall_uri: str = ""

    def __post_init__(self):
        if not self.main_type:
            self.main_type = main_type(self.type_line)

    @property
    def front_type(self) -> str:
        return self.type_line.split("//")[0]

    @property
    def is_land(self) -> bool:
        return "Land" in self.front_type

    @property
    def is_basic(self) -> bool:
        return "Basic" in self.front_type and self.is_land

    @property
    def is_legendary(self) -> bool:
        return "Legendary" in self.front_type

    @property
    def back_is_land(self) -> bool:
        """A modal double-faced card that can be played as a land."""
        return self.layout == "modal_dfc" and not self.is_land and "Land" in self.type_line

    @property
    def copy_limit(self) -> int | None:
        """How many copies a card's own text allows. None means no limit."""
        if self.is_basic or _ANY_NUMBER.search(self.oracle_text):
            return None
        m = _UP_TO.search(self.oracle_text)
        if m:
            word = m.group(1).lower()
            return _WORD_NUMBERS.get(word) or (int(word) if word.isdigit() else None)
        return 0  # use the format's normal limit

    @property
    def can_be_commander(self) -> bool:
        front = self.front_type
        if "Legendary" in front and "Creature" in front:
            return True
        if "can be your commander" in self.oracle_text:
            return True
        return False

    @property
    def pair_keyword(self) -> str | None:
        for kw in self.keywords:
            if kw in PAIR_KEYWORDS:
                return kw
        if "Partner with" in self.oracle_text:
            return "Partner with"
        return None

    @property
    def is_background(self) -> bool:
        return "Background" in self.front_type

    @property
    def art_crop(self) -> str | None:
        """Scryfall's picture of just the art (front face), about 626 px wide."""
        if not self.image_normal or "/normal/" not in self.image_normal:
            return None
        return self.image_normal.replace("/normal/", "/art_crop/", 1)

    @property
    def price(self) -> str | None:
        return self.prices.get("usd") or self.prices.get("usd_foil") or self.prices.get("usd_etched")

    def legality(self, fmt: str) -> str:
        return self.legalities.get(fmt, "not_legal")
