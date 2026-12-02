"""Commander Spellbook: known combos in a deck, and combos one card away.

One POST per deck list to the public find-my-combos endpoint, cached by
outside.py.
"""

from ..cards import Card
from ..outside import get_json
from .synergy import Combo, name_key

URL = "https://backend.commanderspellbook.com/find-my-combos"
COMBO_PAGE = "https://commanderspellbook.com/combo/{}/"
MAX_NEAR = 60


def _combo(variant: dict, have: set[str]) -> Combo:
    names = [u["card"]["name"] for u in variant.get("uses") or [] if u.get("card")]
    return Combo(
        cards=names,
        produces=[p["feature"]["name"] for p in variant.get("produces") or [] if p.get("feature")],
        requires=[r["template"]["name"] for r in variant.get("requires") or [] if r.get("template")],
        popularity=int(variant.get("popularity") or 0),
        url=COMBO_PAGE.format(variant.get("id", "")),
        missing=[n for n in names if name_key(n) not in have],
    )


def parse(data: dict, fmt: str, deck_colors: str, have: set[str]) -> tuple[list[Combo], list[Combo]]:
    results = data.get("results") or {}
    combos = [_combo(v, have) for v in results.get("included") or []]
    near = []
    for v in results.get("almostIncluded") or []:
        if not (v.get("legalities") or {}).get(fmt, False):
            continue
        identity = (v.get("identity") or "").replace("C", "")
        if not set(identity) <= set(deck_colors):
            continue
        combo = _combo(v, have)
        if len(combo.missing) == 1:
            near.append(combo)
    near.sort(key=lambda c: -c.popularity)
    return combos, near[:MAX_NEAR]


def find_combos(commanders: list[Card], main: list[tuple[Card, int]], fmt: str, deck_colors: str):
    """(combos in the deck, combos one card away), or None when Spellbook can't be reached."""
    body = {
        "commanders": [{"card": c.name} for c in commanders],
        "main": [{"card": c.name, "quantity": n} for c, n in main],
    }
    data = get_json("spellbook", URL, body)
    if not data:
        return None
    have = {name_key(c.name) for c in commanders} | {name_key(c.name) for c, _ in main}
    return parse(data, fmt, deck_colors, have)
