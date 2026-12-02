"""EDHREC's public JSON: how often each card shows up with a commander.

One request per commander (or partner pair), cached by outside.py. EDHREC's
per-card pages are not needed: a card's overall popularity is already in the
database as Scryfall's `edhrec_rank`.
"""

from ..outside import get_json
from ..util import norm
from .synergy import CardStat, CommanderStats, name_key
from .themes import EDHREC_THEMES

BASE = "https://json.edhrec.com/pages/commanders/{}.json"
PAGE = "https://edhrec.com/commanders/{}"


def slug(name: str) -> str:
    """EDHREC's page name for a card: "Atraxa, Praetors' Voice" -> "atraxa-praetors-voice"."""
    return norm(name.split(" // ")[0]).replace(" ", "-")


def parse(data: dict, url: str = "") -> CommanderStats | None:
    try:
        jd = data["container"]["json_dict"]
        head = jd.get("card") or {}
        stats = CommanderStats(name=head.get("name", ""), decks=int(head.get("num_decks") or 0), url=url)
        for cardlist in jd.get("cardlists") or []:
            for cv in cardlist.get("cardviews") or []:
                name = cv.get("name")
                potential = cv.get("potential_decks") or 0
                if not name or not potential:
                    continue
                stats.cards[name_key(name)] = CardStat(
                    inclusion=(cv.get("num_decks") or 0) / potential,
                    synergy=float(cv.get("synergy") or 0),
                    decks=int(cv.get("num_decks") or 0),
                    name=name,
                )
    except (KeyError, TypeError, ValueError):
        return None
    themes = []
    for tag in sorted(data.get("tag_counts") or [], key=lambda t: -(t.get("count") or 0)):
        ours = EDHREC_THEMES.get(tag.get("slug", ""))
        if ours and ours not in themes:
            themes.append(ours)
    stats.themes = themes
    return stats


def commander_stats(names: list[str]) -> CommanderStats | None:
    """Stats for a commander or a partner pair. None when EDHREC has no page or can't be reached."""
    slugs = [slug(n) for n in names]
    tries = ["-".join(slugs)]
    if len(slugs) == 2:
        tries.append("-".join(reversed(slugs)))
    for s in tries:
        data = get_json("edhrec", BASE.format(s))
        if data:
            stats = parse(data, PAGE.format(s))
            if stats and stats.cards:
                return stats
    return None
