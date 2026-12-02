"""Turn pasted deck text into a Deck of real cards from the database."""

import re

from .. import db
from .analyze import Deck, DeckCard, Unknown
from .parse import COMMANDER, MAIN, parse_deck

_SPLIT_COMMANDERS = re.compile(r"\s*\n\s*|\s+\+\s+|\s*\|\s*")


def commander_names(text: str) -> list[str]:
    return [n for n in _SPLIT_COMMANDERS.split(text or "") if n.strip()]


def load_deck(con, text: str, fmt: str, commander: str = "") -> Deck:
    parsed = parse_deck(text, fmt)
    picked = commander_names(commander)
    names = [e.name for e in parsed.entries] + picked
    ids = db.find_ids_by_names(con, names)
    cards = db.cards_by_ids(con, ids.values(), with_tags=True)

    counts: dict[tuple[int, str], int] = {}
    unknown: dict[tuple[str, str], Unknown] = {}
    for e in parsed.entries:
        section = e.section
        if section == COMMANDER and (fmt != "commander" or picked):
            section = MAIN
        card_id = ids.get(e.name)
        if card_id is None:
            u = unknown.setdefault((e.name.lower(), section), Unknown(e.name, 0, section, e.line))
            u.count += e.count
            continue
        counts[(card_id, section)] = counts.get((card_id, section), 0) + e.count

    if fmt == "commander":
        for name in picked:
            card_id = ids.get(name)
            if card_id is None:
                unknown.setdefault((name.lower(), COMMANDER), Unknown(name, 1, COMMANDER))
                continue
            if counts.get((card_id, MAIN), 0) > 0:
                counts[(card_id, MAIN)] -= 1
            counts[(card_id, COMMANDER)] = 1

    deck = Deck(format=fmt, unread=parsed.unread)
    for (card_id, section), n in counts.items():
        if n > 0:
            deck.cards.append(DeckCard(cards[card_id], n, section))
    for u in unknown.values():
        u.suggestions = db.suggest_names(con, u.name)
        deck.unknown.append(u)
    return deck
