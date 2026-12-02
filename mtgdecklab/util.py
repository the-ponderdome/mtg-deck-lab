"""Small helpers shared by the database build, search and deck code."""

import re
import unicodedata

COLOR_ORDER = "WUBRG"
COLOR_BITS = {c: 1 << i for i, c in enumerate(COLOR_ORDER)}
COLOR_NAMES = {"W": "White", "U": "Blue", "B": "Black", "R": "Red", "G": "Green", "C": "Colorless"}

# Formats the deck checker supports, in picker order. Commander comes first.
DECK_FORMATS = {
    "commander": "Commander",
    "standard": "Standard",
    "pioneer": "Pioneer",
    "modern": "Modern",
    "legacy": "Legacy",
    "vintage": "Vintage",
    "pauper": "Pauper",
}

# Formats shown on card pages and in the search filter.
SHOWN_FORMATS = {
    **DECK_FORMATS,
    "historic": "Historic",
    "timeless": "Timeless",
    "brawl": "Brawl",
    "oathbreaker": "Oathbreaker",
    "paupercommander": "Pauper Commander",
    "premodern": "Premodern",
    "penny": "Penny Dreadful",
}

# Card kinds used to group a deck and to filter search, in display order.
CARD_TYPES = ["Creature", "Planeswalker", "Battle", "Instant", "Sorcery", "Artifact", "Enchantment", "Land"]

_SPACES = re.compile(r"\s+")
_DROP = re.compile(r"['\u2019\u2018`\"]")
_PUNCT = re.compile(r"[^a-z0-9 ]+")


def norm(text: str) -> str:
    """Fold a card name for matching: lower case, no accents, no punctuation."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("æ", "ae")
    text = _DROP.sub("", text)
    text = _PUNCT.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def color_mask(colors) -> int:
    mask = 0
    for c in colors or ():
        mask |= COLOR_BITS.get(c, 0)
    return mask


def mask_colors(mask: int) -> str:
    return "".join(c for c in COLOR_ORDER if mask & COLOR_BITS[c])


def main_type(type_line: str) -> str:
    """The group a card sits in on the deck page, from its front face."""
    front = (type_line or "").split("//")[0]
    if "Land" in front:
        return "Land"
    for kind in CARD_TYPES:
        if kind in front:
            return kind
    return "Other"
