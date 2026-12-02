"""Legality and stats checks, with hand-made cards (no database needed)."""

from mtgdecklab.cards import Card
from mtgdecklab.deck.analyze import Deck, DeckCard, analyze, color_stats, pips
from mtgdecklab.deck.parse import COMMANDER, MAIN, SIDEBOARD

ALL = ["commander", "standard", "pioneer", "modern", "legacy", "vintage", "pauper"]


def card(name, type_line="Instant", identity="", mana_cost="", status=None, **kw):
    legal = {f: "legal" for f in ALL}
    legal.update(status or {})
    return Card(name=name, type_line=type_line, identity=identity, colors=identity, mana_cost=mana_cost,
                legalities=legal, **kw)


def basic(name, color):
    return card(name, f"Basic Land — {name}", produced_mana=[color])


def keys(report):
    return {i.key for i in report.issues}


def issue(report, key):
    return next(i for i in report.issues if i.key == key)


def filler(n, prefix="Spell", **kw):
    return [DeckCard(card(f"{prefix} {i}", **kw), 1) for i in range(n)]


def commander_deck(main, commander=None):
    cards = list(main)
    if commander:
        cards.append(DeckCard(commander, 1, COMMANDER))
    return Deck("commander", cards)


GIADA = card("Giada, Font of Hope", "Legendary Creature — Angel", "W", "{1}{W}")


# ---------------------------------------------------------------- Commander


def test_legal_commander_deck_has_no_errors():
    main = filler(62, identity="W", mana_cost="{1}{W}") + [DeckCard(basic("Plains", "W"), 37)]
    report = analyze(commander_deck(main, GIADA))
    assert report.deck.deck_size == 100
    assert report.errors == []


def test_commander_deck_size_must_be_exactly_100():
    main = filler(60) + [DeckCard(basic("Plains", "W"), 38)]
    report = analyze(commander_deck(main, GIADA))
    assert "size" in keys(report)
    assert "99 cards" in issue(report, "size").title


def test_commander_singleton_but_basics_and_rats_are_fine():
    rats = card("Relentless Rats", "Creature — Rat", "B",
                oracle_text="A deck can have any number of cards named Relentless Rats.")
    dwarves = card("Seven Dwarves", "Creature — Dwarf", "R",
                   oracle_text="A deck can have up to seven cards named Seven Dwarves.")
    main = [DeckCard(card("Sol Ring", "Artifact"), 2), DeckCard(rats, 20), DeckCard(dwarves, 8),
            DeckCard(basic("Swamp", "B"), 30)]
    report = analyze(Deck("commander", main))
    copies = issue(report, "copies")
    assert copies.cards == ["Seven Dwarves (8)", "Sol Ring (2)"]


def test_banned_and_not_legal_cards():
    lotus = card("Black Lotus", "Artifact", status={"commander": "banned"})
    unset = card("Silly Card", "Instant", status={"commander": "not_legal"})
    report = analyze(commander_deck([DeckCard(lotus, 1), DeckCard(unset, 1)], GIADA))
    assert issue(report, "banned").cards == ["Black Lotus"]
    assert issue(report, "not_legal").cards == ["Silly Card"]


def test_cards_outside_commander_colors():
    bolt = card("Lightning Bolt", identity="R", mana_cost="{R}")
    signet = card("Arcane Signet", "Artifact")
    report = analyze(commander_deck([DeckCard(bolt, 1), DeckCard(signet, 1)], GIADA))
    assert issue(report, "identity").cards == ["Lightning Bolt"]


def test_two_partner_commanders_share_identity():
    thrasios = card("Thrasios, Triton Hero", "Legendary Creature — Merfolk Wizard", "GU", keywords=["Partner"])
    tymna = card("Tymna the Weaver", "Legendary Creature — Human Cleric", "WB", keywords=["Partner"])
    deck = Deck("commander", [DeckCard(thrasios, 1, COMMANDER), DeckCard(tymna, 1, COMMANDER),
                              DeckCard(card("Swords to Plowshares", identity="W"), 1)])
    report = analyze(deck)
    assert "pair" not in keys(report)
    assert "identity" not in keys(report)


def test_two_commanders_without_partner():
    other = card("Lyra Dawnbringer", "Legendary Creature — Angel", "W")
    deck = Deck("commander", [DeckCard(GIADA, 1, COMMANDER), DeckCard(other, 1, COMMANDER)])
    assert "pair" in keys(analyze(deck))


def test_commander_must_be_legendary_creature():
    deck = Deck("commander", [DeckCard(card("Serra Angel", "Creature — Angel", "W"), 1, COMMANDER)])
    assert "bad_commander" in keys(analyze(deck))
    walker = card("Teferi", "Legendary Planeswalker — Teferi", "WU", oracle_text="Teferi can be your commander.")
    assert "bad_commander" not in keys(analyze(Deck("commander", [DeckCard(walker, 1, COMMANDER)])))


def test_missing_commander_offers_choices():
    main = [DeckCard(GIADA, 1), DeckCard(card("Serra Angel", "Creature — Angel", "W"), 1)]
    report = analyze(Deck("commander", main))
    assert "no_commander" in keys(report)
    assert report.commander_choices == ["Giada, Font of Hope"]


def test_commander_role_hints():
    ramp = card("Sol Ring", "Artifact", roles={"ramp"})
    report = analyze(commander_deck([DeckCard(ramp, 1)], GIADA))
    lows = [i.title for i in report.issues if i.key == "role_low"]
    assert any(t.startswith("Ramp: 1.") for t in lows)


# ---------------------------------------------------------------- 60-card formats


def test_sixty_card_minimum_and_sideboard_limit():
    deck = Deck("modern", filler(52) + [DeckCard(card("Pyroblast"), 16, SIDEBOARD)])
    report = analyze(deck)
    assert "52 cards" in issue(report, "size").title
    assert "16 cards" in issue(report, "sideboard").title


def test_four_copy_limit_counts_main_and_sideboard():
    bolt = card("Lightning Bolt", mana_cost="{R}")
    deck = Deck("modern", [DeckCard(bolt, 3), DeckCard(bolt, 2, SIDEBOARD), DeckCard(basic("Mountain", "R"), 57)])
    report = analyze(deck)
    assert issue(report, "copies").cards == ["Lightning Bolt (5)"]


def test_vintage_restricted_cards():
    lotus = card("Black Lotus", "Artifact", status={"vintage": "restricted"})
    deck = Deck("vintage", [DeckCard(lotus, 2), DeckCard(basic("Island", "U"), 58)])
    report = analyze(deck)
    assert issue(report, "restricted").cards == ["Black Lotus (2)"]
    assert "not_legal" not in keys(report)


def test_pauper_not_legal():
    rare = card("Ragavan, Nimble Pilferer", "Legendary Creature — Monkey", status={"pauper": "not_legal"})
    deck = Deck("pauper", [DeckCard(rare, 4), DeckCard(basic("Mountain", "R"), 56)])
    assert issue(analyze(deck), "not_legal").cards == ["Ragavan, Nimble Pilferer"]


def test_fifteen_card_sideboard_is_fine():
    deck = Deck("modern", filler(60) + [DeckCard(card("Sideboard card"), 15, SIDEBOARD)])
    assert "sideboard" not in keys(analyze(deck))


def test_land_range():
    few = Deck("modern", filler(45) + [DeckCard(basic("Mountain", "R"), 15)])
    assert "lands_low" in keys(analyze(few))
    ok = Deck("modern", filler(37) + [DeckCard(basic("Mountain", "R"), 23)])
    assert "lands_low" not in keys(analyze(ok)) and "lands_high" not in keys(analyze(ok))


# ---------------------------------------------------------------- stats


def test_pips_count_hybrid_and_phyrexian():
    assert pips("{2}{W}{W}") == {"W": 2}
    assert pips("{W/U}{B/P}{2/G}") == {"W": 1, "U": 1, "B": 1, "G": 1}


def test_fetch_lands_count_for_what_they_can_find():
    foundry = card("Sacred Foundry", "Land — Mountain Plains", produced_mana=["R", "W"])
    flats = card("Marsh Flats", "Land", oracle_text="{T}, Pay 1 life, Sacrifice Marsh Flats: Search your library for a Plains or Swamp card, put it onto the battlefield, then shuffle.")
    wilds = card("Evolving Wilds", "Land", oracle_text="{T}, Sacrifice Evolving Wilds: Search your library for a basic land card, put it onto the battlefield tapped, then shuffle.")
    bolt = card("Lightning Bolt", mana_cost="{R}")
    helix = card("Lightning Helix", mana_cost="{R}{W}")
    deck = Deck("modern", [DeckCard(foundry, 1), DeckCard(flats, 1), DeckCard(wilds, 1),
                           DeckCard(basic("Mountain", "R"), 1), DeckCard(bolt, 1), DeckCard(helix, 1)])
    rows = {r["color"]: r for r in color_stats(deck)}
    # Foundry, Flats (finds Foundry), Wilds (finds Mountain) and Mountain all make red.
    assert rows["R"]["sources"] == 4
    # Foundry and Flats make white; Wilds only finds the Mountain.
    assert rows["W"]["sources"] == 2


def test_missing_color_source_warns():
    deck = Deck("modern", [DeckCard(card("Counterspell", mana_cost="{U}{U}"), 30),
                           DeckCard(basic("Mountain", "R"), 30)])
    assert "color_sources" in keys(analyze(deck))


def test_groups_and_curve():
    deck = Deck("modern", [
        DeckCard(card("Bear", "Creature — Bear", cmc=2), 4),
        DeckCard(card("Bolt", cmc=1), 4),
        DeckCard(card("Titan", "Creature — Giant", cmc=8), 1),
        DeckCard(basic("Mountain", "R"), 20),
        DeckCard(card("Side", cmc=3), 2, SIDEBOARD),
    ])
    report = analyze(deck)
    assert [label for label, _ in report.groups] == ["Creatures", "Instants", "Lands", "Sideboard"]
    assert report.curve["buckets"]["1"] == 4 and report.curve["buckets"]["2"] == 4 and report.curve["buckets"]["7+"] == 1
    assert report.lands["lands"] == 20


def test_main_entries_default_to_main():
    assert DeckCard(card("X"), 1).section == MAIN
