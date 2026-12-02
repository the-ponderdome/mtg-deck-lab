"""Check a deck against its format and work out basic stats.

Everything here works on Card objects and needs no database, so it is easy
to test. `analyze()` runs every function in CHECKS; to add a new kind of
feedback, write a check that takes a Deck and returns Issues, and add it to
CHECKS (or add a new stat to Report).
"""

import re
from collections import Counter
from dataclasses import dataclass, field

from ..cards import Card
from ..util import COLOR_NAMES, COLOR_ORDER, DECK_FORMATS, mask_colors, color_mask
from .parse import COMMANDER, COMPANION, MAIN, MAYBE, SIDEBOARD


@dataclass(frozen=True)
class FormatRules:
    name: str
    min_deck: int
    max_deck: int | None  # None: no upper limit
    copies: int
    sideboard: int
    commander: bool = False


FORMATS = {
    "commander": FormatRules("Commander", 100, 100, 1, 0, commander=True),
    **{
        key: FormatRules(label, 60, None, 4, 15)
        for key, label in DECK_FORMATS.items()
        if key != "commander"
    },
}

# Rough land counts most decks land in.
COMMANDER_LANDS = (34, 40)
LAND_SHARE = (0.33, 0.44)  # 20-26 lands in 60 cards

# Typical counts for a Commander deck. Shown as hints, not rules.
COMMANDER_TARGETS = {"ramp": 10, "draw": 10, "removal": 8, "wipe": 2}

ROLE_LABELS = {
    "ramp": "Ramp",
    "draw": "Card draw",
    "removal": "Removal",
    "wipe": "Board wipes",
    "counter": "Counterspells",
    "tutor": "Tutors",
}

GROUP_ORDER = ["Creature", "Planeswalker", "Battle", "Instant", "Sorcery", "Artifact", "Enchantment", "Land", "Other"]
GROUP_LABELS = {
    "Creature": "Creatures",
    "Planeswalker": "Planeswalkers",
    "Battle": "Battles",
    "Instant": "Instants",
    "Sorcery": "Sorceries",
    "Artifact": "Artifacts",
    "Enchantment": "Enchantments",
    "Land": "Lands",
    "Other": "Other",
}


@dataclass
class DeckCard:
    card: Card
    count: int
    section: str = MAIN


@dataclass
class Unknown:
    name: str
    count: int
    section: str
    line: int = 0
    suggestions: list[str] = field(default_factory=list)


@dataclass
class Deck:
    format: str
    cards: list[DeckCard] = field(default_factory=list)
    unknown: list[Unknown] = field(default_factory=list)
    unread: list[tuple[int, str]] = field(default_factory=list)

    @property
    def rules(self) -> FormatRules:
        return FORMATS[self.format]

    def section(self, name: str) -> list[DeckCard]:
        return [dc for dc in self.cards if dc.section == name]

    @property
    def main(self) -> list[DeckCard]:
        return self.section(MAIN)

    @property
    def commanders(self) -> list[DeckCard]:
        return self.section(COMMANDER)

    @property
    def playing(self) -> list[DeckCard]:
        """Cards that start the game in the deck or the command zone."""
        return [dc for dc in self.cards if dc.section in (MAIN, COMMANDER)]

    @property
    def deck_size(self) -> int:
        return sum(dc.count for dc in self.playing)

    @property
    def identity(self) -> str:
        return mask_colors(color_mask(c for dc in self.commanders for c in dc.card.identity))


@dataclass
class Issue:
    level: str  # "error", "warn" or "info"
    title: str
    cards: list[str] = field(default_factory=list)
    detail: str = ""
    key: str = ""  # names the kind of problem, for the page and for tests


@dataclass
class Report:
    deck: Deck
    issues: list[Issue]
    groups: list[tuple[str, list[DeckCard]]]
    curve: dict
    colors: list[dict]
    lands: dict
    roles: list[dict]
    commander_choices: list[str]
    price: float
    game_changers: list[str]

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "error"]


def names_of(cards: list[DeckCard]) -> list[str]:
    return sorted({dc.card.name for dc in cards})


def plural(n: int, word: str, many: str | None = None) -> str:
    return f"{n} {word if n == 1 else (many or word + 's')}"


# ---------------------------------------------------------------- checks


def check_unknown(deck: Deck) -> list[Issue]:
    issues = []
    if deck.unknown:
        n = sum(u.count for u in deck.unknown)
        issues.append(Issue("error", f"{plural(n, 'card')} not found", [u.name for u in deck.unknown], key="unknown"))
    if deck.unread:
        issues.append(Issue("warn", f"{plural(len(deck.unread), 'line')} not understood", [t for _, t in deck.unread], key="unread"))
    return issues


def check_size(deck: Deck) -> list[Issue]:
    rules = deck.rules
    size = deck.deck_size
    missing = sum(u.count for u in deck.unknown if u.section in (MAIN, COMMANDER))
    note = f" ({missing} more not found.)" if missing else ""
    issues = []
    if rules.commander:
        if size != rules.min_deck:
            extra = " counting the commander" if deck.commanders else ""
            issues.append(
                Issue("error", f"Deck has {size} cards{extra}. Commander needs exactly {rules.min_deck}.{note}", key="size")
            )
    elif size < rules.min_deck:
        issues.append(Issue("error", f"Deck has {size} cards. {rules.name} needs at least {rules.min_deck}.{note}", key="size"))
    side = sum(dc.count for dc in deck.cards if dc.section in (SIDEBOARD, COMPANION))
    if not rules.commander and side > rules.sideboard:
        issues.append(Issue("error", f"Sideboard has {side} cards. The most is {rules.sideboard}.", key="sideboard"))
    return issues


def check_legality(deck: Deck) -> list[Issue]:
    banned, not_legal = [], []
    for dc in deck.cards:
        if dc.section == MAYBE:
            continue
        status = dc.card.legality(deck.format)
        if status == "banned":
            banned.append(dc)
        elif status == "not_legal":
            not_legal.append(dc)
    name = deck.rules.name
    issues = []
    if banned:
        issues.append(Issue("error", f"Banned in {name}", names_of(banned), key="banned"))
    if not_legal:
        issues.append(Issue("error", f"Not legal in {name}", names_of(not_legal), key="not_legal"))
    return issues


def check_copies(deck: Deck) -> list[Issue]:
    sections = (MAIN, COMMANDER) if deck.rules.commander else (MAIN, COMMANDER, SIDEBOARD, COMPANION)
    counts: Counter = Counter()
    cards: dict[str, Card] = {}
    for dc in deck.cards:
        if dc.section in sections:
            counts[dc.card.name] += dc.count
            cards[dc.card.name] = dc.card
    too_many, restricted = [], []
    for name, n in counts.items():
        card = cards[name]
        limit = card.copy_limit
        if limit is None:
            continue
        if card.legality(deck.format) == "restricted":
            if n > 1:
                restricted.append(f"{name} ({n})")
            continue
        if n > (limit or deck.rules.copies):
            too_many.append(f"{name} ({n})")
    issues = []
    if too_many:
        if deck.rules.commander:
            title = "More than one copy (Commander allows one of each card except basic lands)"
        else:
            title = f"More than {deck.rules.copies} copies"
        issues.append(Issue("error", title, sorted(too_many), key="copies"))
    if restricted:
        issues.append(Issue("error", "Restricted: only one copy allowed", sorted(restricted), key="restricted"))
    return issues


def check_commander(deck: Deck) -> list[Issue]:
    if not deck.rules.commander:
        return []
    cmd = deck.commanders
    if not cmd:
        return [Issue("warn", "Pick your commander to check color identity.", key="no_commander")]
    issues = []
    bad = [dc.card.name for dc in cmd if not dc.card.can_be_commander]
    if bad:
        issues.append(Issue("error", "Can't be a commander", bad, "A commander must be a legendary creature.", key="bad_commander"))
    if len(cmd) > 2 or sum(dc.count for dc in cmd) > 2:
        issues.append(Issue("error", "Too many commanders. The most is two.", names_of(cmd), key="too_many_commanders"))
    elif len(cmd) == 2 and not _can_pair(cmd[0].card, cmd[1].card):
        issues.append(
            Issue("error", "These two can't share the command zone", names_of(cmd),
                  "Two commanders need Partner, Friends forever, Choose a Background or Doctor's companion.", key="pair")
        )
    allowed = set(deck.identity)
    outside = [
        dc for dc in deck.cards
        if dc.section in (MAIN, SIDEBOARD, COMPANION) and not set(dc.card.identity) <= allowed
    ]
    if outside:
        colors = " ".join(COLOR_NAMES[c] for c in deck.identity) or "colorless"
        issues.append(Issue("error", f"Outside your commander's colors ({colors})", names_of(outside), key="identity"))
    return issues


def _can_pair(a: Card, b: Card) -> bool:
    ka, kb = a.pair_keyword, b.pair_keyword
    if ka == "Partner with" or kb == "Partner with":
        return b.name in a.oracle_text or a.name in b.oracle_text
    if ka and ka == kb and ka != "Choose a background":
        return True
    if (ka == "Choose a background" and b.is_background) or (kb == "Choose a background" and a.is_background):
        return True
    if (ka == "Doctor's companion" and "Doctor" in b.type_line) or (kb == "Doctor's companion" and "Doctor" in a.type_line):
        return True
    return False


def check_lands(deck: Deck) -> list[Issue]:
    info = land_stats(deck)
    low, high = info["range"]
    n = info["lands"]
    if n < low:
        return [Issue("warn", f"Only {plural(n, 'land')}. Most {deck.rules.name} decks play {low}–{high}.", key="lands_low")]
    if n > high:
        return [Issue("warn", f"{plural(n, 'land')} is a lot. Most {deck.rules.name} decks play {low}–{high}.", key="lands_high")]
    return []


def check_colors(deck: Deck) -> list[Issue]:
    issues = []
    for row in color_stats(deck):
        if row["color"] == "C" or not row["pips"]:
            continue
        name = COLOR_NAMES[row["color"]]
        if row["sources"] == 0:
            issues.append(Issue("warn", f"No lands make {name.lower()} mana, but your spells need it "
                                        f"({plural(row['pips'], 'symbol')}).", key="color_sources"))
        elif row["pip_share"] >= 0.1 and row["source_share"] < row["pip_share"] - 0.15:
            issues.append(
                Issue("warn", f"{name} is {row['pip_share']:.0%} of your mana symbols but only "
                      f"{row['source_share']:.0%} of your colored land sources.", key="color_sources")
            )
    return issues


def check_roles(deck: Deck) -> list[Issue]:
    if not deck.rules.commander:
        return []
    issues = []
    for row in role_stats(deck):
        target = row["target"]
        if target and row["count"] < target:
            issues.append(
                Issue("info", f"{row['label']}: {row['count']}. Most Commander decks play about {target} or more.", key="role_low")
            )
    return issues


def check_game_changers(deck: Deck) -> list[Issue]:
    if not deck.rules.commander:
        return []
    gc = names_of([dc for dc in deck.playing if dc.card.game_changer])
    if not gc:
        return []
    note = "More than 3 puts the deck in bracket 4." if len(gc) > 3 else "Up to 3 fits bracket 3."
    return [Issue("info", f"{plural(len(gc), 'Game Changer')}. {note}", gc, key="game_changers")]


CHECKS = [
    check_unknown,
    check_size,
    check_legality,
    check_copies,
    check_commander,
    check_lands,
    check_colors,
    check_roles,
    check_game_changers,
]


# ---------------------------------------------------------------- stats

_SYMBOL = re.compile(r"\{([^}]+)\}")


def pips(mana_cost: str) -> Counter:
    """Count colored mana symbols. Hybrid symbols count for each color."""
    out: Counter = Counter()
    for sym in _SYMBOL.findall(mana_cost or ""):
        for c in COLOR_ORDER:
            if c in sym.upper().split("/"):
                out[c] += 1
    return out


def curve(deck: Deck) -> dict:
    buckets = {str(i): 0 for i in range(7)} | {"7+": 0}
    total = mv_sum = 0
    for dc in deck.main:
        if dc.card.is_land:
            continue
        mv = int(dc.card.cmc)
        buckets["7+" if mv >= 7 else str(mv)] += dc.count
        total += dc.count
        mv_sum += dc.card.cmc * dc.count
    return {"buckets": buckets, "max": max(buckets.values()) or 1, "average": mv_sum / total if total else 0}


_BASIC_TYPES = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G"}


def _fetch_types(card: Card) -> tuple[set[str], bool] | None:
    """For a land that searches for other lands: (land types it finds, basic only)."""
    text = card.oracle_text
    if "search your library for" not in text.lower():
        return None
    return {t for t in _BASIC_TYPES if t in text}, "basic land" in text.lower()


def land_colors(deck: Deck, deck_colors: set[str]) -> dict[str, set[str]]:
    """Colors each land can give this deck, by name. A fetch land counts for
    the colors of the lands in the deck it can find."""
    lands = [dc.card for dc in deck.playing if dc.card.is_land]
    direct = {c.name: set(c.produced_mana) & (deck_colors | {"C"}) for c in lands}
    out = dict(direct)
    for card in lands:
        fetch = _fetch_types(card)
        if fetch is None:
            continue
        types, basic_only = fetch
        found = set(direct[card.name])
        for other in lands:
            if other is card or _fetch_types(other) is not None:
                continue
            if basic_only and not other.is_basic:
                continue
            if (types and any(t in other.type_line for t in types)) or (not types and basic_only):
                found |= direct[other.name]
        out[card.name] = found
    return out


def color_stats(deck: Deck) -> list[dict]:
    pip_count: Counter = Counter()
    for dc in deck.playing:
        if not dc.card.is_land:
            pip_count.update({c: n * dc.count for c, n in pips(dc.card.mana_cost).items()})
    deck_colors = set(pip_count) | (set(deck.identity) if deck.rules.commander else set())
    by_land = land_colors(deck, deck_colors)
    land_sources: Counter = Counter()
    other_sources: Counter = Counter()
    for dc in deck.playing:
        card = dc.card
        if card.is_land:
            for c in by_land[card.name]:
                land_sources[c] += dc.count
        elif "ramp" in card.roles:
            for c in set(card.produced_mana) & deck_colors:
                other_sources[c] += dc.count
    pip_total = sum(pip_count.values()) or 1
    source_total = sum(land_sources[c] for c in COLOR_ORDER) or 1
    rows = []
    for c in COLOR_ORDER + "C":
        if not (pip_count[c] or land_sources[c] or other_sources[c]):
            continue
        rows.append(
            {
                "color": c,
                "name": COLOR_NAMES[c],
                "pips": pip_count[c],
                "pip_share": pip_count[c] / pip_total,
                "sources": land_sources[c],
                "source_share": land_sources[c] / source_total if c != "C" else 0,
                "other_sources": other_sources[c],
            }
        )
    return rows


def land_stats(deck: Deck) -> dict:
    lands = sum(dc.count for dc in deck.playing if dc.card.is_land)
    mdfc = sum(dc.count for dc in deck.playing if dc.card.back_is_land)
    if deck.rules.commander:
        rng = COMMANDER_LANDS
    else:
        size = max(deck.deck_size, deck.rules.min_deck)
        rng = (round(size * LAND_SHARE[0]), round(size * LAND_SHARE[1]))
    return {"lands": lands, "mdfc": mdfc, "range": rng}


def role_stats(deck: Deck) -> list[dict]:
    rows = []
    for role, label in ROLE_LABELS.items():
        cards = [dc for dc in deck.playing if role in dc.card.roles and not dc.card.is_land]
        target = COMMANDER_TARGETS.get(role) if deck.rules.commander else None
        rows.append(
            {
                "role": role,
                "label": label,
                "count": sum(dc.count for dc in cards),
                "cards": names_of(cards),
                "target": target,
            }
        )
    return rows


def group(deck: Deck) -> list[tuple[str, list[DeckCard]]]:
    out = []
    if deck.commanders:
        out.append(("Commander" if len(deck.commanders) == 1 else "Commanders", deck.commanders))
    by_type: dict[str, list[DeckCard]] = {}
    for dc in deck.main:
        by_type.setdefault(dc.card.main_type if dc.card.main_type in GROUP_ORDER else "Other", []).append(dc)
    for kind in GROUP_ORDER:
        if kind in by_type:
            cards = sorted(by_type[kind], key=lambda dc: (dc.card.cmc, dc.card.name))
            out.append((GROUP_LABELS[kind], cards))
    for section, label in ((COMPANION, "Companion"), (SIDEBOARD, "Sideboard"), (MAYBE, "Maybe")):
        cards = deck.section(section)
        if cards:
            out.append((label, sorted(cards, key=lambda dc: (dc.card.cmc, dc.card.name))))
    return out


def price(deck: Deck) -> float:
    total = 0.0
    for dc in deck.playing:
        try:
            total += float(dc.card.price or 0) * dc.count
        except ValueError:
            pass
    return total


def analyze(deck: Deck) -> Report:
    issues = [issue for check in CHECKS for issue in check(deck)]
    choices = []
    if deck.rules.commander and not deck.commanders:
        choices = names_of([dc for dc in deck.main if dc.card.can_be_commander])
    return Report(
        deck=deck,
        issues=issues,
        groups=group(deck),
        curve=curve(deck),
        colors=color_stats(deck),
        lands=land_stats(deck),
        roles=role_stats(deck),
        commander_choices=choices,
        price=price(deck),
        game_changers=names_of([dc for dc in deck.playing if dc.card.game_changer]),
    )
