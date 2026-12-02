"""What each card does for a deck plan, read from its rules text and tags.

A *feature* is one thing a card does that other cards care about: "makes
creature tokens", "pays off when creatures die". A *theme* joins features
into a plan: enablers feed it, payoffs reward it. Two cards link when one
enables a theme the other pays off. Creature types work the same way
(tribes), and so do a few one-sided plans like burn.

Rules text is the main source. Scryfall's community tags (from Tagger) add
cards the patterns miss. Nothing here touches the database or the network.
"""

import re
from dataclasses import dataclass
from functools import lru_cache

from ..cards import Card


@dataclass(frozen=True)
class Feature:
    key: str
    phrase: str  # finishes "<card name> ..."
    patterns: tuple = ()
    tags: tuple = ()
    types: tuple = ()  # card types that always have this feature
    lands: bool = False  # lands can have it too


def _f(key, phrase, patterns=(), tags=(), types=(), lands=False):
    return Feature(key, phrase, tuple(re.compile(p) for p in patterns), tuple(tags), tuple(types), lands)


_COUNT = r"(?:a|an|one|two|three|four|five|six|x|that many|\d+)"

FEATURES = {
    f.key: f
    for f in [
        # tokens
        _f(
            "makes_tokens",
            "makes creature tokens",
            [
                r"\bcreates?\b[^.]*?\bcreature tokens?\b",
                r"\bpopulate\b",
                r"\bamass\b",
                r"\bincubate\b",
                r"\bcreates?\b[^.]*\btokens? that(?:'s| are) (?:a )?cop(?:y|ies) of (?:target |another )?(?:creature|it|this)",
                r"\bfabricate\b",
                r"\bembalm\b",
                r"\beternalize\b",
                r"\bmyriad\b",
                r"\bafterlife\b",
            ],
            ["repeatable creature tokens"],
        ),
        _f(
            "go_wide",
            "gets better the more creatures you have",
            [
                r"creatures you control (?:gain [^.]*? and )?get \+",
                r"\bfor each creature you control\b",
                r"number of creatures you control",
                r"\bconvoke\b",
                r"\btokens? you control\b",
                r"creature tokens? you control",
                r"if [^.]* would create one or more (?:creature )?tokens",
                r"whenever (?:a|another|one or more)(?: other)?(?: nontoken)? creatures? (?:tokens? )?(?:you control )?enters?\b",
                r"\bpopulate\b",
            ],
            ["anthem", "creature count matters", "synergy-token-creature", "synergy-token"],
        ),
        # sacrifice
        _f(
            "sac_outlet",
            "can sacrifice creatures whenever you want",
            [
                r"sacrifice (?:a|an|another|one or more|x) (?:other )?(?:nontoken )?(?:creature|artifact or creature|creature or artifact|permanent|\w+ creature)s?\b[^.\n]*?:",
                r"as an additional cost to cast this spell, sacrifice (?:a|an) (?:creature|artifact or creature)",
            ],
            ["free sacrifice outlet", "sacrifice outlet-creature"],
        ),
        _f(
            "death_payoff",
            "pays off whenever a creature dies",
            [
                r"whenever (?:a|an|another|one or more)(?: other)?(?: nontoken)?(?: \w+)? creatures?(?: you control| your opponents control| an opponent controls)? (?:dies|die)\b",
                r"whenever (?:a|another) (?:nontoken )?\w+ you control dies",
                r"whenever you sacrifice (?:a|one or more|another)",
            ],
            ["blood artist ability", "death trigger"],
        ),
        _f(
            "dies_value",
            "leaves something behind when it dies",
            [r"when (?:this creature|this) dies", r"\bafterlife\b", r"\bpersist\b", r"\bundying\b", r"\bblitz\b"],
            ["death trigger-self", "leaves body behind"],
        ),
        # +1/+1 counters
        _f(
            "puts_counters",
            "puts +1/+1 counters on creatures",
            [
                r"(?:put|puts|distribute|enters? with|with an additional|with that many)[^.]*\+1/\+1 counters?",
                r"\b(?:adapt|mentor|evolve|outlast|training|bolster|support|modular|graft|monstrosity|backup|riot|unleash|reinforce)\b",
            ],
            ["gives pp counters", "gives pp counters to all", "repeatable pp counters"],
        ),
        _f(
            "counter_payoff",
            "rewards creatures with +1/+1 counters",
            [
                r"(?:with|has|had) (?:a|one or more|an?y?) \+1/\+1 counters? on (?:it|them)",
                r"for each \+1/\+1 counter",
                r"whenever (?:one or more )?\+1/\+1 counters? (?:is|are) put",
                r"if [^.]* would (?:put|have|be put)[^.]*\bcounters?\b",
                r"counters? (?:on|onto) [^.]* (?:twice|plus one)",
                r"creatures? you control with counters",
            ],
            ["pp counters matter", "counter doubler"],
        ),
        _f("proliferate", "adds one more of every counter", [r"\bproliferate\b"], ["repeatable proliferate"]),
        # graveyard
        _f(
            "fills_graveyard",
            "fills your graveyard",
            [
                r"\b(?:you|target player|each player) mills? " + _COUNT,
                r"\bmill " + _COUNT + r" cards\b",
                r"\bsurveil\b",
                r"\bdredge\b",
                r"put the top [^.]* into your graveyard",
                r"\bdiscard (?:a|one|two|three|x|that many) cards?\b",
                r"\bdiscard your hand\b",
                r"\bconnive\b",
            ],
            ["mill-self", "loot", "repeatable loot", "repeatable surveil"],
        ),
        _f(
            "graveyard_payoff",
            "uses cards in your graveyard",
            [
                r"from (?:a|your) graveyard (?:to|onto) the battlefield",
                r"return (?:up to \w+ )?target [^.]*cards? from your graveyard",
                r"\b(?:flashback|escape|unearth|delve|embalm|eternalize|jump-start|retrace|scavenge|disturb|threshold|delirium|undergrowth|descend\w*|fathomless descent|harmonize|mayhem|renew)\b",
                r"cards? in your graveyard",
                r"cast [^.]* from your graveyard",
                r"play [^.]* from your graveyard",
                r"return [^.]* from your graveyard to the battlefield",
                r"(?:is|are) in your graveyard",
            ],
            [
                "reanimate-creature",
                "cards in graveyard matter",
                "castable from graveyard",
                "reanimate-permanent",
                "mass reanimation",
            ],
        ),
        # spells
        _f("instant_sorcery", "is an instant or sorcery", types=("Instant", "Sorcery")),
        _f(
            "spell_payoff",
            "rewards casting instants and sorceries",
            [
                r"whenever you cast (?:an?|your (?:first|second) )?\s?(?:instant or sorcery|instant|sorcery|noncreature) spell",
                r"instant (?:and|or) sorcery spells you cast",
                r"\bmagecraft\b",
                r"\bprowess\b",
                r"instant (?:and|or) sorcery cards? (?:in|from) your graveyard",
                r"whenever you cast or copy",
            ],
            ["synergy-instant", "synergy-sorcery", "cost-reducer-instant-sorcery", "prowess-like"],
        ),
        # lifegain
        _f(
            "gains_life",
            "gains life",
            [
                r"\byou gain " + _COUNT + r" life",
                r"\bgains? (?:\d+|x|that much|life equal)",
                r"\blifelink\b",
                r"\bgain life\b",
            ],
            ["lifegain", "repeatable lifegain", "gives lifelink", "soul warden ability"],
        ),
        _f(
            "life_payoff",
            "pays off whenever you gain life",
            [
                r"whenever you gain life",
                r"if you would gain life",
                r"whenever you gain \w+ or more life",
                r"if you(?:'ve)? gained (?:\d+ or more )?life this turn",
                r"for each 1 life you gained",
                r"amount of life you gained",
            ],
            ["lifegain matters", "pridemate"],
        ),
        # artifacts and enchantments
        _f("is_artifact", "is an artifact", types=("Artifact",)),
        _f(
            "makes_artifacts",
            "makes artifact tokens",
            [
                r"\bcreates?\b[^.]*\b(?:treasure|clue|food|blood|map|powerstone|gold|junk|incubator|lander|servo|thopter|construct|artifact)\b[^.]*\btokens?\b",
                r"\binvestigate\b",
                r"\bfabricate\b",
            ],
            ["repeatable treasures", "repeatable artifact tokens", "repeatable clues", "repeatable food"],
        ),
        _f(
            "artifact_payoff",
            "pays off artifacts",
            [
                r"whenever (?:an?|another|one or more) (?:nontoken )?artifacts? (?:you control )?(?:enters?|is put into a graveyard|leaves)",
                r"for each artifact you control",
                r"number of artifacts you control",
                r"\b(?:affinity for artifacts|improvise|metalcraft)\b",
                r"sacrifice (?:an|another) artifact\b[^.]*:",
                r"artifact creatures you control get",
                r"whenever you cast an artifact spell",
                r"artifact spells you cast cost",
                r"artifacts? (?:and/or|and|or) (?:non-?\w+ )?enchantments? you control",
                r"\beach (?:non-?\w+ )?artifact (?:and [^.]* )?you control",
            ],
            ["synergy-artifact", "artifact count matters", "synergy-treasure", "cost-reducer-artifact"],
        ),
        _f("is_enchantment", "is an enchantment", types=("Enchantment",)),
        _f(
            "enchantment_payoff",
            "pays off enchantments",
            [
                r"whenever you cast an enchantment spell",
                r"\bconstellation\b",
                r"whenever (?:an?|another) (?:nontoken )?enchantment (?:you control )?enters",
                r"for each enchantment you control",
                r"number of enchantments you control",
                r"enchantment spells you cast cost",
                r"artifacts? (?:and/or|and|or) (?:non-?\w+ )?enchantments? you control",
                r"\beach (?:non-?\w+ )?enchantment you control",
            ],
            ["synergy-enchantment"],
        ),
        # lands
        _f(
            "extra_lands",
            "puts extra lands into play",
            [
                r"play (?:an|two) additional lands?",
                r"put (?:up to )?(?:a|one|two|three|x|that many) (?:basic )?lands? cards?[^.]* onto the battlefield",
                r"search your library for [^.]*lands? cards?[^.]*(?:put (?:it|them|that card|those cards) onto the battlefield)",
                r"you may play lands from your graveyard",
                r"return [^.]*land cards?[^.]* to the battlefield",
                r"put (?:it|that card) onto the battlefield[^.]*if it's a land",
            ],
            ["land ramp", "tutor-land-to-battlefield", "multi land ramp"],
            lands=True,
        ),
        _f(
            "landfall",
            "pays off whenever a land enters",
            [
                r"\blandfall\b",
                r"whenever (?:a|one or more) lands? (?:you control )?enters?",
                r"whenever you play a land",
            ],
            ["landfall"],
        ),
        # blink
        _f(
            "etb",
            "does something when it enters",
            [
                r"\bwhen (?:this (?:creature|permanent|artifact|enchantment|land|vehicle)|this) enters\b(?! tapped)(?!, sacrifice it)"
            ],
        ),
        _f(
            "flicker",
            "can reuse enter-the-battlefield effects",
            [
                r"exile (?:up to \w+ )?(?:another )?(?:target|each)[^.]*(?:creatures?|permanents?)[^.]*(?:\.|,) (?:then )?return (?:it|that card|them|those cards|the exiled cards?)",
                r"exile [^.]*, then return (?:it|that card|them|those cards) to the battlefield",
                r"if [^.]* entering (?:the battlefield )?causes a triggered ability",
                r"triggers an additional time",
            ],
            ["flicker-creature", "flicker-slow", "trigger doubler"],
        ),
        # auras and equipment
        _f("gear", "suits up a creature", [r"\bequip\b", r"^enchant creature", r"\bbestow\b", r"\breconfigure\b"]),
        _f(
            "gear_payoff",
            "rewards Auras and Equipment",
            [
                r"for each (?:aura|equipment)",
                r"whenever (?:an? )?(?:aura|equipment)",
                r"equip abilities you activate cost",
                r"(?:enchanted|equipped) creatures? you control",
                r"attach (?:target|any number of|an?) (?:aura|equipment)",
                r"whenever you cast an aura",
                r"auras? and equipment",
            ],
            ["synergy-equipment", "synergy-aura"],
        ),
        # counters of other kinds
        _f("poison", "gives poison counters", [r"\binfect\b", r"\btoxic\b", r"\bpoisonous\b", r"poison counters?"]),
        _f("is_walker", "is a planeswalker", types=("Planeswalker",)),
        _f(
            "walker_payoff",
            "helps your planeswalkers",
            [r"loyalty abilit", r"planeswalkers? you control", r"loyalty counters? on (?:each|target) planeswalker"],
            ["synergy-planeswalker"],
        ),
        _f("energy_gain", "makes energy", [r"you get \{e\}"], ["energy generator"]),
        _f("energy_pay", "spends energy", [r"pay (?:any amount of |one or more |\w+ )?\{e\}"]),
        # discard
    _f(
        "makes_discard",
        "makes players discard",
        [
            r"\b(?:each player|each opponent|target opponent|target player|that player|each other player|defending player)"
            r"(?: \w+)? discards?\b",
            r"\bdiscards? (?:their|his or her|your) hand",
        ],
    ),
    _f(
        "discard_payoff",
        "pays off whenever a player discards",
        [r"whenever (?:an? )?(?:opponent|player|you) discards?", r"\bmadness\b", r"cards? in (?:each|that) player's hand"],
        ["self-discard matters"],
    ),
    # one-sided plans
        _f(
            "face_damage",
            "can hit the opponent's face",
            [
                r"deals? \w+ damage to (?:any target|target player|each opponent|target opponent|each player|that player|target player or planeswalker)",
                r"deals? \w+ damage to [^.]*(?:each opponent|any target)",
            ],
        ),
    ]
}


@dataclass(frozen=True)
class Theme:
    key: str
    label: str  # "+1/+1 counters"
    enablers: tuple
    payoffs: tuple
    extra: tuple = ()  # more (feature, feature) links that count
    solo: bool = False  # one-sided: every card with the feature serves it


THEMES = [
    Theme("tokens", "tokens", ("makes_tokens",), ("go_wide",)),
    Theme(
        "sacrifice",
        "sacrifice",
        ("makes_tokens", "dies_value"),
        ("sac_outlet", "death_payoff"),
        extra=(("sac_outlet", "death_payoff"),),
    ),
    Theme("counters", "+1/+1 counters", ("puts_counters",), ("counter_payoff", "proliferate")),
    Theme("graveyard", "graveyard", ("fills_graveyard",), ("graveyard_payoff",)),
    Theme("spells", "instants and sorceries", ("instant_sorcery",), ("spell_payoff",)),
    Theme("lifegain", "lifegain", ("gains_life",), ("life_payoff",)),
    Theme("artifacts", "artifacts", ("is_artifact", "makes_artifacts"), ("artifact_payoff",)),
    Theme("enchantments", "enchantments", ("is_enchantment",), ("enchantment_payoff",)),
    Theme("landfall", "landfall", ("extra_lands",), ("landfall",)),
    Theme("blink", "enter-the-battlefield effects", ("etb",), ("flicker",)),
    Theme("voltron", "Auras and Equipment", ("gear",), ("gear_payoff",)),
    Theme("poison", "poison", ("poison",), ("proliferate",)),
    Theme("superfriends", "planeswalkers", ("is_walker",), ("proliferate", "walker_payoff")),
    Theme("energy", "energy", ("energy_gain",), ("energy_pay",)),
    Theme("discard", "discard", ("makes_discard",), ("discard_payoff",)),
    Theme("burn", "burn", ("face_damage",), (), solo=True),
]
THEME_BY_KEY = {t.key: t for t in THEMES}

# The same phrases for two or more cards: "A and B make creature tokens".
MANY = {
    "makes_tokens": "make creature tokens",
    "go_wide": "get better the more creatures you have",
    "sac_outlet": "can sacrifice creatures whenever you want",
    "death_payoff": "pay off whenever a creature dies",
    "dies_value": "leave something behind when they die",
    "puts_counters": "put +1/+1 counters on creatures",
    "counter_payoff": "reward creatures with +1/+1 counters",
    "proliferate": "add one more of every counter",
    "fills_graveyard": "fill your graveyard",
    "graveyard_payoff": "use cards in your graveyard",
    "instant_sorcery": "are instants or sorceries",
    "spell_payoff": "reward casting instants and sorceries",
    "gains_life": "gain life",
    "life_payoff": "pay off whenever you gain life",
    "is_artifact": "are artifacts",
    "makes_artifacts": "make artifact tokens",
    "artifact_payoff": "pay off artifacts",
    "is_enchantment": "are enchantments",
    "enchantment_payoff": "pay off enchantments",
    "extra_lands": "put extra lands into play",
    "landfall": "pay off whenever a land enters",
    "etb": "do something when they enter",
    "flicker": "can reuse enter-the-battlefield effects",
    "gear": "suit up a creature",
    "gear_payoff": "reward Auras and Equipment",
    "poison": "give poison counters",
    "is_walker": "are planeswalkers",
    "walker_payoff": "help your planeswalkers",
    "energy_gain": "make energy",
    "energy_pay": "spend energy",
    "makes_discard": "make players discard",
    "discard_payoff": "pay off whenever a player discards",
    "face_damage": "can hit the opponent's face",
}
assert set(MANY) == set(FEATURES)

# Enablers almost every deck has plenty of. Themes built on them need more payoffs to count.
BROAD = {"etb", "is_artifact", "is_enchantment", "instant_sorcery", "gains_life", "fills_graveyard"}

# EDHREC theme names that match ours, to trust a commander's known plans.
EDHREC_THEMES = {
    "tokens": "tokens",
    "go-wide": "tokens",
    "aristocrats": "sacrifice",
    "sacrifice": "sacrifice",
    "plus-1-plus-1-counters": "counters",
    "counters-matter": "counters",
    "proliferate": "counters",
    "reanimator": "graveyard",
    "self-mill": "graveyard",
    "graveyard": "graveyard",
    "mill": "graveyard",
    "spellslinger": "spells",
    "lifegain": "lifegain",
    "artifacts": "artifacts",
    "treasure": "artifacts",
    "enchantress": "enchantments",
    "enchantments": "enchantments",
    "auras": "voltron",
    "equipment": "voltron",
    "voltron": "voltron",
    "landfall": "landfall",
    "lands-matter": "landfall",
    "blink": "blink",
    "flicker": "blink",
    "infect": "poison",
    "poison": "poison",
    "planeswalkers": "superfriends",
    "superfriends": "superfriends",
    "energy": "energy",
    "discard": "discard",
    "wheels": "discard",
    "burn": "burn",
}


# ---------------------------------------------------------------- reading cards

_GIVES_AWAY = re.compile(
    r"[^.\n]*\b(?:its controller|their controllers?|that player|target opponent|each opponent|an opponent) "
    r"(?:creates?|gains?|puts?|mills?)\b[^.\n]*[.\n]?"
)
_REMINDER = re.compile(r"\([^)]*\)")


def card_text(card: Card) -> str:
    """Rules text in lower case with the card's own name swapped for "this"."""
    text = card.oracle_text or ""
    names = {card.name, *(f.get("name", "") for f in card.faces)}
    for name in sorted(filter(None, names), key=len, reverse=True):
        text = text.replace(name, "this")
        short = name.split(",")[0]
        if short != name and len(short) > 3:
            text = text.replace(short, "this")
    text = _REMINDER.sub("", text).lower()
    return text


def _types(card: Card) -> str:
    return card.type_line.split("//")[0] if card.layout not in ("split", "adventure") else card.type_line


@lru_cache(maxsize=50_000)
def _features_cached(name, oracle_text, type_line, layout, tags, face_names) -> frozenset:
    card = Card(
        name=name, oracle_text=oracle_text, type_line=type_line, layout=layout, faces=[{"name": n} for n in face_names]
    )
    text = card_text(card)
    own = _GIVES_AWAY.sub(" ", text)
    tagset = set(tags)
    front = _types(card)
    is_land = "Land" in front
    out = set()
    for f in FEATURES.values():
        if is_land and not f.lands:
            continue
        if any(t in front for t in f.types):
            out.add(f.key)
        elif any(p.search(own) for p in f.patterns) or tagset & set(f.tags):
            out.add(f.key)
    return frozenset(out)


def features(card: Card) -> frozenset:
    """The feature keys a card has."""
    return _features_cached(
        card.name,
        card.oracle_text,
        card.type_line,
        card.layout,
        tuple(card.tags),
        tuple(f.get("name", "") for f in card.faces),
    )


# ---------------------------------------------------------------- tribes

_PLURALS = {
    "Elf": "Elves",
    "Dwarf": "Dwarves",
    "Wolf": "Wolves",
    "Werewolf": "Werewolves",
    "Merfolk": "Merfolk",
    "Sphinx": "Sphinxes",
    "Fox": "Foxes",
    "Ox": "Oxen",
    "Mouse": "Mice",
    "Fungus": "Fungi",
    "Djinn": "Djinn",
    "Octopus": "Octopuses",
    "Thrull": "Thrulls",
    "Kor": "Kor",
    "Moonfolk": "Moonfolk",
    "Kithkin": "Kithkin",
    "Sheep": "Sheep",
    "Fish": "Fish",
    "Homunculus": "Homunculi",
    "Cyclops": "Cyclopes",
    "Phoenix": "Phoenixes",
    "Lich": "Liches",
    "Witch": "Witches",
    "Locus": "Loci",
    "Mongoose": "Mongooses",
    "Eldrazi": "Eldrazi",
    "Elk": "Elk",
    "Salamander": "Salamanders",
    "Fishfolk": "Fishfolk",
    "Ninja": "Ninjas",
    "Samurai": "Samurai",
    "Vedalken": "Vedalken",
    "Viashino": "Viashino",
    "Leviathan": "Leviathans",
}
# Creature types too common or too vague to call a tribe on their own.
NOT_TRIBES = {
    "Human",
    "Warrior",
    "Soldier",
    "Wizard",
    "Cleric",
    "Rogue",
    "Shaman",
    "Scout",
    "Advisor",
    "Citizen",
    "Peasant",
    "Noble",
    "Artificer",
    "Monk",
    "Druid",
    "Berserker",
    "Knight",
    "Pilot",
    "Performer",
    "Detective",
    "Mutant",
    "Construct",
    "Spirit",
    "Beast",
    "Elemental",
    "Horror",
    "Avatar",
    "Insect",
    "Bird",
    "Cat",
    "Dog",
    "Wall",
    "Archer",
    "Assassin",
    "Mercenary",
    "Minion",
    "Coward",
    "Nomad",
    "Pirate",
    "Ranger",
    "Warlock",
    "Bard",
    "Employee",
    "Child",
    "Scientist",
    "Survivor",
    "Astartes",
    "Alien",
    "Hero",
    "Villain",
}
# These can still be a tribe when enough cards name them.
SOFT_TRIBES = NOT_TRIBES - {"Human"}


def plural(kind: str) -> str:
    if kind in _PLURALS:
        return _PLURALS[kind]
    if kind.endswith(("s", "x", "ch", "sh")):
        return kind + "es"
    if kind.endswith("y") and kind[-2:-1] not in "aeiou":
        return kind[:-1] + "ies"
    return kind + "s"


def creature_types(card: Card) -> set[str]:
    """Creature types on any face. Changelings have every type: shown as '*'."""
    out = set()
    lines = [f.get("type_line", "") for f in card.faces] or [card.type_line]
    for line in lines:
        if "Creature" not in line and "Kindred" not in line and "Tribal" not in line:
            continue
        if "—" in line:
            out.update(line.split("—", 1)[1].split())
    if "Changeling" in card.keywords or "changeling" in card_text(card):
        out.add("*")
    return out


_MAKES_TOKEN = re.compile(r"\bcreates?\b[^.]*?\btokens?\b")


def _type_pattern(kind: str) -> str:
    return rf"\b(?:{re.escape(kind.lower())}|{re.escape(plural(kind).lower())})\b"


def makes_type(card: Card, kind: str) -> bool:
    """The card makes tokens of this creature type."""
    return any(re.search(_type_pattern(kind), m.group(0)) for m in _MAKES_TOKEN.finditer(card_text(card)))


def names_type(card: Card, kind: str, any_type: bool = True) -> bool:
    """The card's text cares about this creature type, or (any_type) a type you choose.
    Making tokens of the type doesn't count: that makes it a member, not a payoff."""
    text = _MAKES_TOKEN.sub(" ", card_text(card))
    if re.search(_type_pattern(kind), text):
        return True
    return any_type and bool(
        re.search(r"creature type of your choice|choose a creature type|chosen type|share a creature type", text)
    )


# ---------------------------------------------------------------- direct mentions

_LAND_TYPES = {
    "Plains",
    "Island",
    "Swamp",
    "Mountain",
    "Forest",
    "Desert",
    "Gate",
    "Cave",
    "Sphere",
    "Town",
    "Locus",
    "Lair",
    "Mine",
    "Power-Plant",
    "Tower",
    "Urza's",
    "Cloud",
    "Planet",
}


def subtypes(card: Card) -> set[str]:
    """Subtypes on any face (Vehicle, Equipment, Elf...), leaving out land types."""
    out = set()
    lines = [f.get("type_line", "") for f in card.faces] or [card.type_line]
    for line in lines:
        if "—" in line and "Land" not in line.split("—")[0]:
            out.update(w for w in line.split("—", 1)[1].split() if w not in _LAND_TYPES)
    return out


def mention_text(card: Card) -> str:
    """Rules text for spotting types and names a card cares about (token making left out)."""
    return _MAKES_TOKEN.sub(" ", card_text(card))


@lru_cache(maxsize=4096)
def type_regex(kind: str) -> re.Pattern:
    return re.compile(_type_pattern(kind))


_DISRUPTION = re.compile(r"target (?:player|opponent) (?:reveals|discards)|each opponent discards")


_DISRUPTION_TAGS = {"hatebear", "thoughtseize", "mass land denial", "prevent cast", "lockdown-creature"}
_PROTECTION_TAGS = {"protects-all", "protects-creature"}
# Cards that usually cost less than their mana value: the curve rule leaves them alone.
_CHEAPER_TAGS = {"cheaper than mv", "alternative cost", "free-cast-another"}
_CHEAPER_WORDS = re.compile(
    r"\b(?:delve|convoke|affinity for|improvise|emerge|evoke|cost \{\d+\} less|costs? \{x\} less|"
    r"you may pay \w+ rather than|without paying its mana cost|domain)\b"
)


def plays_cheaper(card: Card) -> bool:
    return bool(_CHEAPER_TAGS & set(card.tags)) or bool(_CHEAPER_WORDS.search(card_text(card)))


def extra_roles(card: Card) -> set[str]:
    """Jobs the role tags don't cover: disruption (discard, hatebears), protection, and Learn as a tutor."""
    text = card_text(card)
    out = set()
    if _DISRUPTION.search(text) or _DISRUPTION_TAGS & set(card.tags):
        out.add("disruption")
    if re.search(r"\blearn\b", text):
        out.add("tutor")
    if _PROTECTION_TAGS & set(card.tags):
        out.add("protection")
    return out
