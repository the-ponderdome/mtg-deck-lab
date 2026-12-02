"""Gather what the synergy report needs: outside data and cards to suggest.

This is the only deck module that talks to the database and outside sites
for synergy; the scoring itself lives in synergy.py.
"""

from .. import db, outside
from .analyze import Deck
from .edhrec import commander_stats
from .spellbook import find_combos
from .synergy import Outside, Synergy, deck_colors, deck_plans, evaluate, name_key
from .themes import plural

MIN_SPELLS = 10  # below this there is no deck to read

# Words that find more cards for a plan, to widen the suggestion pool.
THEME_WORDS = {
    "tokens": ["token"],
    "sacrifice": ["dies", "Sacrifice a"],
    "counters": ["+1/+1 counter", "proliferate"],
    "graveyard": ["graveyard"],
    "spells": ["instant or sorcery", "instant and sorcery", "Prowess", "Magecraft"],
    "lifegain": ["gain life", "you gain"],
    "artifacts": ["artifact"],
    "enchantments": ["enchantment"],
    "landfall": ["Landfall", "land card"],
    "blink": ["then return", "enters"],
    "voltron": ["Equip", "Aura"],
    "poison": ["poison", "toxic", "Infect", "proliferate"],
    "superfriends": ["planeswalker", "loyalty", "proliferate"],
    "energy": ["{E}"],
}


def deck_synergy(con, deck: Deck) -> Synergy | None:
    spells = [dc for dc in deck.playing if not dc.card.is_land]
    if sum(dc.count for dc in spells) < MIN_SPELLS:
        return None
    commander_fmt = deck.rules.commander
    colors = deck_colors(deck)
    info = Outside()

    if commander_fmt and deck.commanders:
        info.edhrec = commander_stats([dc.card.name for dc in deck.commanders])
        if info.edhrec is None:
            if outside.is_down("edhrec"):
                info.notes.append("EDHREC could not be reached, so commander play rates are left out this time.")
            else:
                info.notes.append("EDHREC has no page for this commander yet, so play rates are left out.")
    elif commander_fmt:
        info.notes.append("Pick your commander to compare with other decks for it on EDHREC.")

    main = [(dc.card, dc.count) for dc in deck.main]
    found = find_combos([dc.card for dc in deck.commanders], main, deck.format, colors)
    if found is None:
        info.notes.append("Commander Spellbook could not be reached, so known combos are left out this time.")
    else:
        info.combos, info.near_combos = found

    candidates = _candidates(con, deck, info, colors)
    return evaluate(deck, info, candidates)


def _candidates(con, deck: Deck, info: Outside, colors: str) -> list:
    """Cards that could go in: EDHREC's picks for the commander, missing combo
    pieces, and popular cards for the deck's plans."""
    names = []
    if info.edhrec:
        names += [s.name for s in info.edhrec.cards.values() if s.name]
    for combo in info.near_combos:
        names += combo.missing
    ids = list(db.find_ids_by_names(con, names).values()) if names else []

    if info.edhrec is None:
        ids += db.candidate_ids(con, deck.format, colors)
    # A first reading of the deck's plans tells us where else to look.
    for plan in deck_plans(deck, info):
        if plan.tribe:
            words = [plan.tribe, plural(plan.tribe)]
        else:
            words = THEME_WORDS.get(plan.key, [])
        if words:
            ids += db.candidate_ids(con, deck.format, colors, words, limit=400)
    cards = db.cards_by_ids(con, ids, with_tags=True)
    have = {name_key(dc.card.name) for dc in deck.cards}
    return [c for c in cards.values() if name_key(c.name) not in have]
