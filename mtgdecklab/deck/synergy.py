"""Deck synergy feedback: weak cards, cards that work well together, one
overall score, and cards to add.

`evaluate()` is pure. It takes a Deck, what outside sites said (Outside, any
part of which may be missing), and cards that could be added, and returns a
Synergy report. The plan reading comes from themes.py; EDHREC numbers and
Commander Spellbook combos sharpen it when they are there.
"""

import math
import re
from dataclasses import dataclass, field

from ..cards import Card
from ..util import COLOR_NAMES, norm
from .analyze import COMMANDER_TARGETS, ROLE_LABELS, Deck, color_stats, curve
from .themes import (
    BROAD,
    FEATURES,
    MANY,
    NOT_TRIBES,
    THEMES,
    Theme,
    creature_types,
    extra_roles,
    features,
    makes_type,
    mention_text,
    names_type,
    plays_cheaper,
    plural,
    subtypes,
    type_regex,
)

KEY_ROLES = ("ramp", "draw", "removal", "wipe", "counter", "tutor", "disruption", "protection")

# How many cards to show.
MAX_WEAK = {True: 12, False: 8}  # by "is Commander"
MAX_PAIRS = 8
MAX_SUGGEST = {True: 8, False: 6}


def name_key(name: str) -> str:
    """Match names across Scryfall, EDHREC and Spellbook: front face, folded."""
    return norm(name.split(" // ")[0])


# ---------------------------------------------------------------- outside data


@dataclass
class CardStat:
    """EDHREC numbers for one card with one commander."""

    inclusion: float  # share of this commander's decks that play it, 0..1
    synergy: float  # inclusion minus its share in other decks of these colors, -1..1
    decks: int = 0
    name: str = ""


@dataclass
class CommanderStats:
    name: str  # as EDHREC writes it, e.g. "Wilhelt, the Rotcleaver"
    decks: int
    cards: dict[str, CardStat] = field(default_factory=dict)  # by name_key
    themes: list[str] = field(default_factory=list)  # our theme keys, most popular first
    url: str = ""

    def stat(self, card: Card) -> CardStat | None:
        return self.cards.get(name_key(card.name))


@dataclass
class Combo:
    cards: list[str]
    produces: list[str]
    requires: list[str] = field(default_factory=list)
    popularity: int = 0
    url: str = ""
    missing: list[str] = field(default_factory=list)  # for near combos: the cards the deck lacks


@dataclass
class Outside:
    edhrec: CommanderStats | None = None
    combos: list[Combo] | None = None  # combos fully in the deck; None: Spellbook not asked or not reached
    near_combos: list[Combo] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # what could not be reached, for the page


# ---------------------------------------------------------------- report


@dataclass
class Weak:
    card: Card
    reason: str
    badness: float
    kinds: set = field(default_factory=set)  # off (no plan), low (EDHREC), slow (curve), hard (colors)


@dataclass
class Pair:
    cards: list[Card]
    reason: str
    kind: str  # combo | commander | theme | tribe | edhrec
    title: str = ""


@dataclass
class Suggestion:
    card: Card
    reason: str
    score: float
    plan: str = ""  # which plan or need it is for, to keep the list varied


@dataclass
class ThemeHit:
    key: str
    label: str
    theme: Theme | None
    enablers: list  # Entries
    payoffs: list
    strength: float
    commander: bool = False
    tribe: str = ""
    solo: bool = False

    def side_feature(self, e, payoff: bool) -> str | None:
        keys = self.theme.payoffs if payoff else self.theme.enablers
        return next((k for k in keys if k in e.feats), None)

    def phrase(self, e, payoff: bool, many: bool = False) -> str:
        if self.theme is None and not self.tribe:  # control
            return "answer threats or draw cards" if many else "answers threats or draws cards"
        if self.tribe:
            many_word = plural(self.tribe)
            if payoff:
                return f"reward {many_word}" if many else f"rewards {many_word}"
            return f"are {many_word}" if many else f"is {_article(self.tribe)} {self.tribe}"
        key = self.side_feature(e, payoff) or (self.theme.payoffs + self.theme.enablers)[0]
        return MANY[key] if many else FEATURES[key].phrase

    def serves(self, e) -> bool:
        """The card has a partner on the other side of this theme."""
        if self.solo:
            return e in self.enablers
        if e in self.enablers and any(p is not e for p in self.payoffs):
            return True
        if e in self.payoffs and any(x is not e for x in self.enablers):
            return True
        if self.theme:
            for a, b in self.theme.extra:
                if a in e.feats and any(x is not e and b in x.feats for x in self.payoffs):
                    return True
                if b in e.feats and any(x is not e and a in x.feats for x in self.payoffs):
                    return True
        return False


@dataclass
class Synergy:
    score: int
    verdict: str
    ups: list[str]
    downs: list[str]
    themes: list[ThemeHit]
    weak: list[Weak]
    pairs: list[Pair]
    suggestions: list[Suggestion]
    notes: list[str]
    commander: str = ""
    parts: dict = field(default_factory=dict)  # score parts, 0..1 each
    fit: dict = field(default_factory=dict)  # card name -> what it does for the deck (plan, role, off, ...)


def _article(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def _join(items: list[str]) -> str:
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _lower_first(text: str) -> str:
    """ "Infinite mana" -> "infinite mana", but "ETB triggers" stays."""
    if len(text) > 1 and text[1].isupper():
        return text
    return text[:1].lower() + text[1:]


def _pct(x: float) -> str:
    return f"{round(100 * x)}%"


# ---------------------------------------------------------------- deck reading


@dataclass(eq=False)
class Entry:
    card: Card
    count: int
    commander: bool
    feats: frozenset
    types: set
    w: float  # weight: 1 per card in Commander, copies in 60-card decks
    roles: set = field(default_factory=set)

    @property
    def name(self) -> str:
        return self.card.name


@dataclass
class Link:
    """One card names another's type or name: Greasefang names Vehicles."""

    a: Entry
    b: Entry
    kind: str  # the subtype named, or "" when it names the card itself


def _entries(deck: Deck) -> list[Entry]:
    singleton = deck.rules.commander
    merged: dict[str, Entry] = {}
    for dc in deck.playing:
        key = dc.card.name
        if key in merged:
            merged[key].count += dc.count
            merged[key].w = 1 if singleton else merged[key].count
            continue
        merged[key] = Entry(
            dc.card,
            dc.count,
            dc.section == "commander",
            features(dc.card),
            creature_types(dc.card),
            1 if singleton else dc.count,
            (dc.card.roles | extra_roles(dc.card)) & set(KEY_ROLES),
        )
    return list(merged.values())


# Clauses that name a type to hurt it ("destroy all Humans") or to turn something into it
# ("becomes a 3/3 Elemental creature") are not synergy.
_HARMS = re.compile(
    r"[^.\n]*\b(?:destroy|destroys|exile all|opponents? controls?|-\d+/-\d+)\b[^.\n]*"
    r"|\b(?:becomes?|is|are) (?:a|an|\d+/\d+)[^.\n]*\bcreatures?\b"
)


_NON = re.compile(r"\bnon-?[\w']+")  # "non-Human creatures" leaves Humans out


def _links(entries: list[Entry]) -> list[Link]:
    """Cards that name another card's subtype or the card itself."""
    spells = [e for e in entries if not e.card.is_land]
    kinds = {id(e): subtypes(e.card) for e in spells}
    out = []
    for a in spells:
        text = _NON.sub(" ", _HARMS.sub(" ", mention_text(a.card)))
        for b in spells:
            if b is a:
                continue
            front = b.name.split(" // ")[0].lower()
            if len(front) >= 5 and re.search(rf"\b{re.escape(front)}\b", text):
                out.append(Link(a, b, ""))
                continue
            hit = next((k for k in sorted(kinds[id(b)]) if type_regex(k).search(text)), None)
            if hit:
                out.append(Link(a, b, hit))
    return out


def _theme_hits(entries: list[Entry], commander_fmt: bool, nonland_w: float, edh_themes: list[str]) -> list[ThemeHit]:
    hits = []
    spells = [e for e in entries if not e.card.is_land]
    for theme in THEMES:
        en = [e for e in entries if e.feats & set(theme.enablers) and (not e.card.is_land or theme.key == "landfall")]
        pay = [e for e in spells if e.feats & set(theme.payoffs)]
        E = sum(e.w for e in en)
        P = sum(e.w for e in pay)
        cmd = any(e.commander for e in en + pay)
        known = theme.key in edh_themes[:6]
        if theme.solo:
            if nonland_w and E / nonland_w >= 0.3:
                hits.append(ThemeHit(theme.key, theme.label, theme, en, [], E, cmd, solo=True))
            continue
        broad = bool(set(theme.enablers) & BROAD)
        if commander_fmt:
            min_p = 3 if broad else 2
            ok = (P >= min_p and E >= 5 and E + P >= 10) or ((cmd or known) and E + P >= 7 and P >= 1 and E >= 2)
        else:
            min_p = 6 if broad else 3
            ok = P >= min_p and E >= 8 and E + P >= 14
        if ok:
            strength = min(E, 4 * P) + 2 * P + (8 if cmd else 0) + (5 if known else 0)
            hits.append(ThemeHit(theme.key, theme.label, theme, en, pay, strength, cmd))
    hits.sort(key=lambda h: -h.strength)
    return hits[:4]


def _tribe_hits(entries: list[Entry], commander_fmt: bool) -> list[ThemeHit]:
    creatures = [e for e in entries if e.types]
    counts: dict[str, float] = {}
    for e in creatures:
        for t in e.types - {"*"}:
            counts[t] = counts.get(t, 0) + e.w
    changelings = sum(e.w for e in creatures if "*" in e.types)
    hits = []
    for kind, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        n += changelings
        if n < (8 if commander_fmt else 12):
            break
        soft = kind in NOT_TRIBES
        members = [
            e for e in entries if kind in e.types or "*" in e.types or (not e.card.is_land and makes_type(e.card, kind))
        ]
        namers = [e for e in entries if not e.card.is_land and names_type(e.card, kind, any_type=not soft)]
        named = sum(e.w for e in namers)
        cmd = any(e.commander for e in namers)
        need = (3 if commander_fmt else 6) if soft else (2 if commander_fmt else 4)
        if named >= need or (cmd and not soft):
            strength = n + 2 * named + (8 if cmd else 0)
            hits.append(ThemeHit(f"tribe:{kind}", plural(kind), None, members, namers, strength, cmd, tribe=kind))
    return hits[:2]


# ---------------------------------------------------------------- color and curve rules

_SINGLE = re.compile(r"\{([WUBRG])\}")


def strict_pips(card: Card) -> dict[str, int]:
    """Colored symbols that must be paid with that color (no hybrid, no Phyrexian), worst face."""
    out: dict[str, int] = {}
    for cost in (card.mana_cost or "").split(" // "):
        here: dict[str, int] = {}
        for c in _SINGLE.findall(cost):
            here[c] = here.get(c, 0) + 1
        for c, n in here.items():
            out[c] = max(out.get(c, 0), n)
    return out


# Sources a card needs before we call it hard to cast, by symbols of one color.
SOURCES_NEEDED = {True: {1: 8, 2: 12, 3: 16}, False: {1: 6, 2: 10, 3: 13}}


def _hard_to_cast(card: Card, sources: dict[str, float], commander_fmt: bool) -> str | None:
    need = SOURCES_NEEDED[commander_fmt]
    for c, n in sorted(strict_pips(card).items(), key=lambda kv: -kv[1]):
        have = sources.get(c, 0)
        if have < need[min(n, 3)]:
            symbols = "".join(f"{{{c}}}" for _ in range(n))
            lands = "no lands make" if not have else f"only {round(have)} of your mana sources make"
            return f"Needs {symbols}, but {lands} {COLOR_NAMES[c].lower()} mana."
    return None


# ---------------------------------------------------------------- the report


def _read(deck: Deck, edh: CommanderStats | None):
    entries = _entries(deck)
    spells = [e for e in entries if not e.card.is_land]
    nonland_w = sum(e.w for e in spells) or 1
    commander_fmt = deck.rules.commander
    themes = _theme_hits(entries, commander_fmt, nonland_w, edh.themes if edh else [])
    tribes = _tribe_hits(entries, commander_fmt)
    plans = themes + tribes
    if not commander_fmt:
        control = _control_hit(spells, nonland_w)
        if control:
            plans.append(control)
    return entries, spells, nonland_w, plans, _links(entries)


INTERACTION = ("removal", "wipe", "counter", "draw", "disruption")
CONTROL_SHARE = 0.45  # share of spells that answer things or draw cards


def _control_hit(spells: list[Entry], nonland_w: float) -> ThemeHit | None:
    """60-card decks whose plan is answers and card draw rather than card combinations."""
    members = [e for e in spells if e.roles & set(INTERACTION) or "is_walker" in e.feats]
    share = sum(e.w for e in members) / nonland_w
    if share < CONTROL_SHARE:
        return None
    return ThemeHit("control", "control", None, members, [], share * 40, solo=True)


def deck_plans(deck: Deck, outside: Outside | None = None) -> list[ThemeHit]:
    """The deck's main plans (themes and tribes), strongest first."""
    edh = outside.edhrec if outside and deck.rules.commander else None
    return _read(deck, edh)[3]


def evaluate(deck: Deck, outside: Outside | None = None, candidates=()) -> Synergy:
    outside = outside or Outside()
    commander_fmt = deck.rules.commander
    edh = outside.edhrec if commander_fmt else None
    entries, spells, nonland_w, plans, links = _read(deck, edh)
    linked = {id(x) for link in links for x in (link.a, link.b)}
    cmd_entries = [e for e in entries if e.commander]
    cmd_name = " & ".join(e.name.split(",")[0].split(" // ")[0] for e in cmd_entries)
    avg_mv = curve(deck)["average"]

    combos = outside.combos or []
    in_combo: dict[str, list[Combo]] = {}
    for combo in combos:
        for n in combo.cards:
            in_combo.setdefault(name_key(n), []).append(combo)

    creatures_w = sum(e.w for e in spells if "Creature" in e.card.front_type)
    fast = not commander_fmt and avg_mv <= 2.6 and creatures_w / nonland_w >= 0.3
    control = any(p.key == "control" for p in plans)

    # What each spell does for the deck.
    status: dict[int, str] = {}  # plan | edhrec | combo | role | threat | off
    for e in spells:
        plan = [p for p in plans if p.serves(e)]
        stat = edh.stat(e.card) if edh else None
        if e.commander:
            status[id(e)] = "commander"
        elif plan or id(e) in linked:
            status[id(e)] = "plan"
        elif name_key(e.name) in in_combo:
            status[id(e)] = "combo"
        elif stat and (stat.synergy >= 0.1 or stat.inclusion >= 0.3):
            status[id(e)] = "edhrec"
        elif e.roles:
            status[id(e)] = "role"
        elif fast and e.card.cmc <= 2 and ("Creature" in e.card.front_type or _is_trick(e.card)):
            status[id(e)] = "threat"
        elif control and e.card.main_type in ("Creature", "Planeswalker"):
            status[id(e)] = "threat"  # a control deck's finisher
        else:
            status[id(e)] = "off"

    weak = _weak_cards(deck, entries, spells, plans, status, edh, cmd_name, avg_mv, commander_fmt)
    pairs = _pairs(entries, plans, links, combos, edh, cmd_entries, cmd_name)
    suggestions = _suggest(deck, entries, plans, edh, cmd_name, outside.near_combos, candidates, avg_mv)
    score, ups, downs, parts = _score(
        deck, spells, plans, status, weak, combos, edh, cmd_entries, cmd_name, avg_mv, nonland_w
    )

    if score >= 80:
        verdict = "Very tight"
    elif score >= 65:
        verdict = "Solid"
    elif score >= 50:
        verdict = "Loose"
    else:
        verdict = "Scattered"
    fit = {e.name: status[id(e)] for e in spells}
    return Synergy(
        score, verdict, ups, downs, plans, weak, pairs, suggestions, list(outside.notes), cmd_name, parts, fit
    )


def deck_colors(deck: Deck) -> str:
    """Colors to suggest cards in: the commander's colors, or colors the deck's lands make."""
    if deck.rules.commander:
        return deck.identity
    rows = color_stats(deck)
    made = "".join(r["color"] for r in rows if r["color"] != "C" and r["sources"] > 0 and r["pips"] > 0)
    return made or "".join(r["color"] for r in rows if r["color"] != "C")


def _is_trick(card: Card) -> bool:
    """A pump spell or combat trick: part of the plan in a fast creature deck."""
    return any(t.startswith(("combat trick", "giant growth")) for t in card.tags)


def _your_plans(plans: list[ThemeHit]) -> str:
    """"your tokens plan", "your tokens and sacrifice plans"."""
    return f"your {_plan_words(plans)} plan{'s' if len(plans) > 1 else ''}"


def _plan_words(plans: list[ThemeHit], n: int = 3) -> str:
    return _join([p.label for p in plans[:n]])


_SHOWN_KEYWORDS = (
    "Flying",
    "Deathtouch",
    "Lifelink",
    "Trample",
    "Haste",
    "Vigilance",
    "First strike",
    "Menace",
    "Reach",
    "Hexproof",
    "Flash",
)


def describe(card: Card) -> str:
    """A few plain words for what a card is: "A 5-mana 4/4 with flying"."""
    n = int(card.cmc)
    cost = f"{n}-mana "
    article = "An" if str(n).startswith("8") or n in (11, 18) else "A"
    kind = card.main_type
    if kind == "Creature" and card.power and card.toughness and card.toughness not in ("0", "*"):
        kw = next((k for k in _SHOWN_KEYWORDS if k in card.keywords), None)
        return f"{article} {cost}{card.power}/{card.toughness}" + (f" with {kw.lower()}" if kw else "")
    word = {"Other": "card"}.get(kind, kind.lower())
    return f"{article} {cost}{word}"


def _weak_cards(deck, entries, spells, plans, status, edh, cmd_name, avg_mv, commander_fmt) -> list[Weak]:
    rows = color_stats(deck)
    sources = {r["color"]: r["sources"] + 0.5 * r["other_sources"] for r in rows}
    no_fit = f"doesn't feed or use {_your_plans(plans)}" if plans else "isn't ramp, card draw or removal"
    out: list[Weak] = []
    for e in spells:
        if e.commander:
            continue
        card = e.card
        st = status[id(e)]
        stat = edh.stat(card) if edh else None
        cost = int(card.cmc)
        off_curve = cost >= (max(7, avg_mv + 3.5) if commander_fmt else max(5, avg_mv + 3)) and not plays_cheaper(card)
        parts: list[str] = []
        kinds: set[str] = set()
        badness = 0.0
        if st == "off":
            what = describe(card)
            if edh and stat is None:
                parts.append(f"{what} that {no_fit}, and few {cmd_name} decks play it.")
                kinds |= {"off", "low"}
                badness = 3
            elif edh and stat.synergy < 0.05 and stat.inclusion < 0.15:
                parts.append(f"{what} that {no_fit}, and only {_pct(stat.inclusion)} of {cmd_name} decks play it.")
                kinds |= {"off", "low"}
                badness = 2.5
            elif not edh and plans:
                parts.append(f"{what} that {no_fit}, and it isn't ramp, card draw or removal.")
                kinds.add("off")
                badness = 2
            if kinds and off_curve:
                parts.append("It is also slow for this deck.")
                kinds.add("slow")
                badness += 1
            elif off_curve:
                parts.append(f"Costs {cost} in a deck that averages {avg_mv:.1f} mana, and it doesn't push your plan.")
                kinds.add("slow")
                badness = 1.5
            if kinds and not commander_fmt and e.count <= 2:
                badness += 0.5
        elif st == "role" and off_curve:
            parts.append(f"Costs {cost} in a deck that averages {avg_mv:.1f} mana; cheaper cards can do this job.")
            kinds.add("slow")
            badness = 1.5
        elif st == "plan" and stat is not None and stat.synergy <= -0.15 and stat.inclusion < 0.1:
            parts.append(
                f"Fits your plan on paper, but only {_pct(stat.inclusion)} of {cmd_name} decks play it; "
                f"most pick other cards for this job."
            )
            kinds.add("low")
            badness = 1
        hard = _hard_to_cast(card, sources, commander_fmt)
        if hard:
            parts.append(hard)
            kinds.add("hard")
            badness += 1.5
        if parts:
            out.append(Weak(card, " ".join(parts), badness, kinds))
    out.sort(key=lambda w: (-w.badness, w.card.name))
    return out[: MAX_WEAK[commander_fmt]]


def _quality(e: Entry, edh) -> float:
    q = 1.0
    if e.commander:
        q += 5
    stat = edh.stat(e.card) if edh else None
    if stat:
        q += 3 * max(stat.synergy, 0) + stat.inclusion
    text = e.card.oracle_text.lower()
    if "whenever" in text or "at the beginning" in text or ":" in text:
        q += 0.5  # does it again and again
    q += min(e.count, 4) / 4
    q -= e.card.cmc / 20
    return q


def _pairs(entries, plans, links, combos, edh, cmd_entries, cmd_name) -> list[Pair]:
    by_key = {name_key(e.name): e for e in entries}
    out: list[Pair] = []
    used: dict[str, int] = {}

    def add(pair: Pair) -> None:
        if len(out) >= MAX_PAIRS:
            return
        out.append(pair)
        for c in pair.cards:
            used[c.name] = used.get(c.name, 0) + 1

    def free(e) -> bool:
        return used.get(e.name, 0) < (3 if e.commander else 2)

    shown = 0
    for combo in sorted(combos, key=lambda c: -c.popularity):
        cards = [by_key[name_key(n)].card for n in combo.cards if name_key(n) in by_key]
        if len(cards) < 2 or shown >= 3 or any(used.get(c.name, 0) >= 2 for c in cards):
            continue
        shown += 1
        what = _join([_lower_first(p) for p in combo.produces[:3]]) or "a known combo"
        reason = f"Together they make {what}."
        if combo.requires:
            reason += f" Also needs: {_join([_lower_first(r) for r in combo.requires[:2]])}."
        add(Pair(cards, reason, "combo", "Combo"))

    def group(plan: ThemeHit, lead, payoff_lead: bool, partners: list) -> Pair:
        lead_phrase = plan.phrase(lead, payoff_lead)
        many = len(partners) > 1
        part_phrase = plan.phrase(partners[0], not payoff_lead, many)
        names = _join([p.name for p in partners])
        reason = f"{lead.name} {lead_phrase}, and {names} {part_phrase}."
        kind = "tribe" if plan.tribe else "theme"
        return Pair([lead.card] + [p.card for p in partners], reason, kind, plan.label[:1].upper() + plan.label[1:])

    # The commander's plans first, then each plan's best payoff with its best enablers.
    cmd_groups = 0
    for plan in plans:
        if plan.solo:
            continue
        cmd = next((e for e in cmd_entries if e in plan.payoffs or e in plan.enablers), None)
        if cmd is not None and cmd_groups < 2:
            payoff_lead = cmd in plan.payoffs
            others = plan.enablers if payoff_lead else plan.payoffs
            partners = sorted([e for e in others if e is not cmd and free(e)], key=lambda e: -_quality(e, edh))[:2]
            if partners:
                pair = group(plan, cmd, payoff_lead, partners)
                pair.kind = "commander"
                add(pair)
                cmd_groups += 1
                continue
        payoffs = sorted([e for e in plan.payoffs if free(e) and not e.commander], key=lambda e: -_quality(e, edh))
        for lead in payoffs[:1]:
            partners = sorted(
                [e for e in plan.enablers if e is not lead and free(e) and not e.commander],
                key=lambda e: -_quality(e, edh),
            )[:2]
            if partners:
                add(group(plan, lead, True, partners))

    # Cards that name another card's type or name, unless a tribe above already says so.
    tribes = {p.tribe for p in plans if p.tribe}
    by_lead: dict[tuple, list] = {}
    for link in links:
        if link.kind not in tribes:
            by_lead.setdefault((link.a.name, link.kind), []).append(link)
    for (_, kind), group_links in sorted(by_lead.items(), key=lambda kv: -len(kv[1]))[:2]:
        lead = group_links[0].a
        partners = sorted({id(l.b): l.b for l in group_links}.values(), key=lambda e: -_quality(e, edh))[:2]
        if not free(lead) or not partners:
            continue
        names = _join([p.name for p in partners])
        if kind:
            many = len(partners) > 1
            what = f"are {plural(kind)}" if many else f"is {_article(kind)} {kind}"
            reason = f"{lead.name} cares about {plural(kind)}, and {names} {what}."
        else:
            reason = f"{lead.name} names {names} on the card, so they are built to go together."
        add(Pair([lead.card] + [p.card for p in partners], reason, "named", "Made for each other"))

    # A second pass for big plans: another payoff with fresh enablers.
    for plan in plans:
        if plan.solo:
            continue
        payoffs = sorted([e for e in plan.payoffs if used.get(e.name, 0) == 0], key=lambda e: -_quality(e, edh))
        for lead in payoffs[:1]:
            partners = sorted(
                [e for e in plan.enablers if e is not lead and used.get(e.name, 0) == 0],
                key=lambda e: -_quality(e, edh),
            )[:2]
            if partners:
                add(group(plan, lead, True, partners))

    if edh and cmd_entries:
        cmd = cmd_entries[0]
        loved = sorted(
            [
                e
                for e in entries
                if not e.commander
                and not e.card.is_land
                and edh.stat(e.card)
                and edh.stat(e.card).synergy >= 0.2
                and used.get(e.name, 0) == 0
            ],
            key=lambda e: -edh.stat(e.card).synergy,
        )
        for e in loved[:2]:
            st = edh.stat(e.card)
            add(
                Pair(
                    [cmd.card, e.card],
                    f"{_pct(st.inclusion)} of {cmd_name} decks play {e.name}, {round(100 * st.synergy)} points more "
                    f"than other decks in these colors.",
                    "edhrec",
                    "Loved with your commander",
                )
            )
    return out


ROLE_PHRASE = {
    "removal": "Removal",
    "wipe": "A board wipe",
    "counter": "A counterspell",
    "draw": "Card draw",
    "disruption": "Disruption",
    "protection": "Protection",
    "ramp": "Ramp",
    "tutor": "A tutor",
}


def _fit_plan(card: Card, plan: ThemeHit, feats, kinds, roles) -> tuple[float, str]:
    """How well a card would fit one of the deck's plans, and why."""
    if plan.tribe:
        if names_type(card, plan.tribe, any_type=plan.tribe not in NOT_TRIBES):
            return 2.5, f"Rewards your {plural(plan.tribe)}."
        if plan.tribe in kinds or "*" in kinds or makes_type(card, plan.tribe):
            return 1.2, f"Another {plan.tribe} for your {plural(plan.tribe)}."
        return 0.0, ""
    if plan.theme is None:  # control
        role = next((r for r in INTERACTION if r in roles), None)
        if not role or "ramp" in roles:
            return 0.0, ""
        return 1.0, f"{ROLE_PHRASE[role]} for your control plan."
    if plan.solo:
        key = plan.theme.enablers[0]
        return (1.0, f"{_cap(FEATURES[key].phrase)}, for your {plan.label} plan.") if key in feats else (0.0, "")
    pay = next((k for k in plan.theme.payoffs if k in feats), None)
    en = next((k for k in plan.theme.enablers if k in feats and k not in BROAD), None)
    n_pay = sum(e.w for e in plan.payoffs)
    n_en = sum(e.w for e in plan.enablers)
    if pay:
        s = 2.0 + (1 if n_pay * 3 < n_en else 0) + (0.5 if en else 0)
        return s, f"{_cap(FEATURES[pay].phrase)}, for your {plan.label} plan."
    if en:
        return 1.5 + (1 if n_en < 2 * n_pay else 0), f"{_cap(FEATURES[en].phrase)}, for your {plan.label} plan."
    return 0.0, ""


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _suggest(deck, entries, plans, edh, cmd_name, near_combos, candidates, avg_mv) -> list[Suggestion]:
    commander_fmt = deck.rules.commander
    have = {name_key(dc.card.name) for dc in deck.cards}
    colors = set(deck_colors(deck))
    role_counts = {r: sum(1 for e in entries if r in e.roles and not e.card.is_land) for r in COMMANDER_TARGETS}
    gaps = {r for r, n in role_counts.items() if commander_fmt and n < COMMANDER_TARGETS[r]}
    near: dict[str, Combo] = {}
    for combo in sorted(near_combos, key=lambda c: -c.popularity):
        if len(combo.missing) == 1:
            near.setdefault(name_key(combo.missing[0]), combo)

    seen: set[str] = set()
    scored: list[Suggestion] = []
    for card in candidates:
        key = name_key(card.name)
        if key in have or key in seen or card.is_land:
            continue
        seen.add(key)
        if card.legality(deck.format) not in ("legal", "restricted"):
            continue
        if not set(card.identity if commander_fmt else card.colors) <= colors:
            continue
        feats, kinds = features(card), creature_types(card)
        roles = (card.roles | extra_roles(card)) & set(KEY_ROLES)
        score, reason, plan_key = 0.0, "", ""
        for plan in plans:
            s, why = _fit_plan(card, plan, feats, kinds, roles)
            if s > score:
                score, reason, plan_key = s, why, plan.key
        combo = near.get(key)
        if combo:
            others = [n for n in combo.cards if name_key(n) != key]
            # Well-known combos first: Spellbook's popularity counts decks that run it.
            score += (1.5 + 2.5 * min(1.0, combo.popularity / 20000)) * (1 if commander_fmt else 0.6)
            reason = f"Completes a combo with {_join(others)}: {_join([_lower_first(p) for p in combo.produces[:2]])}."
            plan_key = "combo"
        stat = edh.stat(card) if edh else None
        if stat:
            score += 4 * max(stat.synergy, 0) + 2 * stat.inclusion
            if not reason and stat.synergy >= 0.2:
                reason = (
                    f"{_pct(stat.inclusion)} of {cmd_name} decks play it, {round(100 * stat.synergy)} points "
                    f"more than other decks in these colors."
                )
                plan_key = "edhrec"
        role_gap = sorted(roles & gaps)
        if role_gap and not combo:
            r = role_gap[0]
            score += 1.5
            if not reason:
                reason = (
                    f"More {ROLE_LABELS[r].lower()}: you have {role_counts[r]}, most Commander decks play "
                    f"about {COMMANDER_TARGETS[r]}."
                )
                plan_key = "role:" + r
        fallback = roles if commander_fmt or "ramp" not in roles else set()  # no mana rocks for 60-card decks
        if not reason and not plans and fallback and card.edhrec_rank and card.edhrec_rank < 2000:
            r = sorted(fallback)[0]
            reason = f"Popular {ROLE_PHRASE[r].lower().removeprefix('a ')} in your colors."
            plan_key = "role:" + r
            score += 0.5
        if not reason:
            continue
        if stat and plan_key not in ("combo", "edhrec"):
            reason += f" In {_pct(stat.inclusion)} of {cmd_name} decks."
        if edh is None and card.edhrec_rank:
            score += 1.5 * max(0.0, 1 - math.log(card.edhrec_rank) / math.log(40000))
        if not commander_fmt and card.cmc >= avg_mv + 2 and not plays_cheaper(card):
            score -= card.cmc - avg_mv - 1  # a fast deck wants cheap cards
        if score > 0:
            scored.append(Suggestion(card, reason, score, plan_key))

    scored.sort(key=lambda s: (-s.score, s.card.name))
    out = []
    per_plan: dict[str, int] = {}
    for s in scored:
        limit = 1 if s.plan == "combo" and not commander_fmt else 2
        if per_plan.get(s.plan, 0) >= limit:
            continue
        per_plan[s.plan] = per_plan.get(s.plan, 0) + 1
        out.append(s)
        if len(out) >= MAX_SUGGEST[commander_fmt]:
            break
    return out


# Credit a spell gets toward the plan part of the score, by what it does for the deck.
CREDIT = {"commander": 1.0, "plan": 1.0, "combo": 1.0, "threat": 0.8, "edhrec": 0.6, "role": 0.5, "off": 0.0}


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def _score(deck, spells, plans, status, weak, combos, edh, cmd_entries, cmd_name, avg_mv, nonland_w):
    """0-100 from a few parts, each 0..1 with a weight. Parts without data are left out."""
    commander_fmt = deck.rules.commander
    parts: dict[str, tuple[float, float]] = {}  # name -> (value, weight)
    ups: list[str] = []
    downs: list[str] = []

    def w_of(*kinds) -> float:
        return sum(e.w for e in spells if status[id(e)] in kinds)

    # Plan: how much of the deck pulls in the same direction.
    credit = sum(e.w * CREDIT[status[id(e)]] for e in spells) / nonland_w
    parts["plan"] = (_clamp((credit - 0.2) / 0.75), 35)
    off = w_of("off")
    if plans:
        n_plan = round(w_of("plan", "commander"))
        if credit >= 0.75:
            ups.append(f"{n_plan} of {round(nonland_w)} spells feed or use {_your_plans(plans)}.")
        if off >= max(3, 0.1 * nonland_w):
            downs.append(f"{round(off)} spells don't fit a plan and aren't ramp, draw or removal.")
        elif credit < 0.6:
            downs.append(f"Only {n_plan} of {round(nonland_w)} spells feed or use your plans.")
    else:
        downs.append("No clear plan: few cards feed or reward each other.")

    # Focus: one to three real plans, with enough payoffs.
    focus = 0.0
    if plans:
        n_themes = len([p for p in plans if not p.tribe])  # a tribe usually overlaps the themes
        count_part = {0: 0.75, 1: 0.75, 2: 1.0, 3: 1.0}.get(n_themes, 0.8)
        top = plans[0]
        pay_w = sum(e.w for e in top.enablers) / 3 if top.solo else sum(e.w for e in top.payoffs)
        density = _clamp(pay_w / (0.18 * nonland_w))
        focus = 0.5 * count_part + 0.5 * density
        if focus >= 0.85:
            ups.append(f"Clear plan: {_plan_words(plans)}.")
        elif n_themes >= 4:
            downs.append(f"Spread over {n_themes} plans, so each one gets fewer cards.")
        elif density < 0.5 and not top.solo:
            downs.append(f"Few payoffs for {top.label}: only {round(pay_w)} cards reward it.")
    parts["focus"] = (focus, 20)

    # Commander: how many cards play off what the commander does.
    if commander_fmt and cmd_entries:
        linked = sum(
            e.w
            for e in spells
            if not e.commander
            and any(p.serves(e) and any(c in p.payoffs or c in p.enablers for c in cmd_entries) for p in plans)
        )
        fit = _clamp(linked / (0.6 * nonland_w))
        parts["commander"] = (fit, 15)
        if fit >= 0.8:
            ups.append(f"{round(linked)} cards play off what {cmd_name} does.")
        elif fit < 0.4:
            downs.append(f"Only {round(linked)} cards play off what {cmd_name} does.")

    # EDHREC: are these the cards people pick for this commander?
    if edh:
        others = [e for e in spells if not e.commander]
        values = []
        for e in others:
            st = edh.stat(e.card)
            values.append(0.0 if st is None else 0.5 * _clamp(st.inclusion / 0.4) + 0.5 * _clamp(st.synergy / 0.3))
        avg = sum(values) / max(1, len(values))
        parts["edhrec"] = (_clamp(avg / 0.8), 20)
        common = sum(1 for e in others if edh.stat(e.card) and edh.stat(e.card).inclusion >= 0.1)
        if avg >= 0.45:
            ups.append(f"{common} of your {len(others)} spells are common picks in {cmd_name} decks on EDHREC.")
        elif avg < 0.3:
            downs.append(f"Only {common} of your {len(others)} spells are common picks in {cmd_name} decks on EDHREC.")

    # 60-card decks: copies make the plan show up.
    if not commander_fmt:
        steady = sum(e.w for e in spells if e.count >= 3 or (e.card.is_legendary and e.count >= 2))
        consistency = steady / nonland_w
        parts["copies"] = (_clamp(consistency / 0.75), 10)
        loose = sum(1 for e in spells if e.count <= 2 and not e.card.is_legendary)
        if consistency < 0.5:
            downs.append(f"{loose} spells are one- or two-ofs, so you draw your plan less often.")
        elif consistency >= 0.8:
            ups.append("Most spells are 3-4 copies, so the plan shows up every game.")

    slow = [w for w in weak if "slow" in w.kinds]
    parts["curve"] = (_clamp(1 - len(slow) / 4), 5)
    if slow:
        downs.append(
            f"{len(slow)} expensive card{'s' if len(slow) > 1 else ''} slow the deck without helping the plan."
        )
    hard = [w for w in weak if "hard" in w.kinds]
    parts["mana"] = (_clamp(1 - len(hard) / 5), 5)
    if hard:
        downs.append(f"{len(hard)} card{'s are' if len(hard) > 1 else ' is'} hard to cast with your lands.")

    total = sum(v * w for v, w in parts.values()) / sum(w for _, w in parts.values())
    bonus = 0
    if combos:
        bonus = min(6, 2 * len(combos))
        ups.append(f"{len(combos)} known combo{'s' if len(combos) > 1 else ''} in the deck (Commander Spellbook).")
    # Each card that works against the deck costs a little on top.
    penalty = min(15, 1.5 * sum(1 for w in weak if w.kinds & {"off", "low"}))
    score = max(0, min(100, round(100 * total + bonus - penalty)))
    return score, ups, downs, {k: round(v, 2) for k, (v, _) in parts.items()}
