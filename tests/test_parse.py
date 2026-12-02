from mtgdecklab.deck.parse import COMMANDER, COMPANION, MAIN, MAYBE, SIDEBOARD, parse_deck


def names(deck, section=None):
    return [(e.count, e.name) for e in deck.entries if section is None or e.section == section]


def test_plain_counts_and_x():
    deck = parse_deck("1 Sol Ring\n1x Arcane Signet\n4X Lightning Bolt\nCounterspell\nForest x3", "modern")
    assert names(deck) == [(1, "Sol Ring"), (1, "Arcane Signet"), (4, "Lightning Bolt"), (1, "Counterspell"), (3, "Forest")]
    assert deck.unread == []


def test_set_code_collector_number_and_foil_marks():
    deck = parse_deck(
        "4 Lightning Bolt (2X2) 117\n1 Sol Ring (CMR) 263 *F*\n1 Bitterblossom (PLST) MOR-58\n2 Thoughtseize (THS)\n1 Brainstorm [ICE]",
        "legacy",
    )
    bolt, ring, blossom, seize, storm = deck.entries
    assert (bolt.count, bolt.name, bolt.set_code, bolt.number) == (4, "Lightning Bolt", "2X2", "117")
    assert (ring.name, ring.set_code, ring.number) == ("Sol Ring", "CMR", "263")
    assert (blossom.name, blossom.number) == ("Bitterblossom", "MOR-58")
    assert (seize.name, seize.set_code, seize.number) == ("Thoughtseize", "THS", None)
    assert storm.name == "Brainstorm"


def test_arena_export_sections():
    text = """About
Name Atraxa Superfriends

Commander
1 Atraxa, Praetors' Voice (2X2) 190

Companion
1 Jegantha, the Wellspring

Deck
1 Sol Ring (CMR) 263
1 Command Tower (CMR) 350
30 Forest

Sideboard
1 Swords to Plowshares
"""
    deck = parse_deck(text, "commander")
    assert names(deck, COMMANDER) == [(1, "Atraxa, Praetors' Voice")]
    assert names(deck, COMPANION) == [(1, "Jegantha, the Wellspring")]
    assert names(deck, MAIN) == [(1, "Sol Ring"), (1, "Command Tower"), (30, "Forest")]
    assert names(deck, SIDEBOARD) == [(1, "Swords to Plowshares")]
    assert deck.unread == []  # the About block is skipped


def test_header_styles():
    text = "// Commander\n1 Giada, Font of Hope\n\n// Mainboard\n1 Sol Ring\nSIDEBOARD:\n1 Pyroblast\n# Maybeboard (2)\n1 Mox Opal\nCommander: 1 Tymna the Weaver"
    deck = parse_deck(text, "commander")
    assert names(deck, COMMANDER) == [(1, "Giada, Font of Hope"), (1, "Tymna the Weaver")]
    assert names(deck, MAIN) == [(1, "Sol Ring")]
    assert names(deck, SIDEBOARD) == [(1, "Pyroblast")]
    assert names(deck, MAYBE) == [(1, "Mox Opal")]


def test_lower_case_sideboard_header_from_mtggoldfish():
    deck = parse_deck("4 Ocelot Pride\n56 Plains\nsideboard\n2 Rest in Peace", "modern")
    assert deck.count(MAIN) == 60
    assert names(deck, SIDEBOARD) == [(2, "Rest in Peace")]


def test_card_names_that_start_like_headers_are_cards():
    deck = parse_deck("1 Commander's Sphere\nCommander's Plate\n1 Deck of Many Things\nSideboard Bonanza", "commander")
    assert [e.name for e in deck.entries] == ["Commander's Sphere", "Commander's Plate", "Deck of Many Things", "Sideboard Bonanza"]
    assert all(e.section == MAIN for e in deck.entries)


def test_sb_prefix():
    deck = parse_deck("4 Lightning Bolt\nSB: 2 Pyroblast\nSB:1 Red Elemental Blast", "legacy")
    assert names(deck, SIDEBOARD) == [(2, "Pyroblast"), (1, "Red Elemental Blast")]


def test_type_headings_stay_in_main():
    deck = parse_deck("Creatures (2)\n2 Delver of Secrets\nInstants\n4 Brainstorm\nLands (20)\n20 Island", "legacy")
    assert deck.count(MAIN) == 26
    assert deck.unread == []


def test_archidekt_categories():
    text = "1x Atraxa, Praetors' Voice (2x2) 190 [Commander{top}]\n1x Sol Ring (cmr) 263 [Ramp]\n1x Mox Opal [Maybeboard{noDeck}{noPrice},Ramp] ^Have,#37d67a^"
    deck = parse_deck(text, "commander")
    assert names(deck, COMMANDER) == [(1, "Atraxa, Praetors' Voice")]
    assert names(deck, MAIN) == [(1, "Sol Ring")]
    assert names(deck, MAYBE) == [(1, "Mox Opal")]


def test_blank_line_sideboard_without_headers():
    main = "\n".join(["4 Lightning Bolt"] * 14 + ["4 Mountain"])
    deck = parse_deck(main + "\n\n3 Pyroblast\n2 Smash to Smithereens", "modern")
    assert deck.count(MAIN) == 60
    assert deck.count(SIDEBOARD) == 5


def test_blank_line_commander_without_headers():
    body = "\n".join(f"1 Card {i}" for i in range(99))
    deck = parse_deck("1 Giada, Font of Hope\n\n" + body, "commander")
    assert names(deck, COMMANDER) == [(1, "Giada, Font of Hope")]
    deck = parse_deck(body + "\n\n1 Giada, Font of Hope", "commander")
    assert names(deck, COMMANDER) == [(1, "Giada, Font of Hope")]


def test_blank_lines_inside_a_short_list_change_nothing():
    deck = parse_deck("4 Lightning Bolt\n\n4 Counterspell", "modern")
    assert deck.count(MAIN) == 8


def test_unread_lines_and_comments():
    deck = parse_deck("1 Sol Ring\n// my notes\n# another note\n12345\n---", "commander")
    assert names(deck) == [(1, "Sol Ring")]
    assert [t for _, t in deck.unread] == ["12345", "---"]


def test_curly_apostrophes_are_straightened():
    deck = parse_deck("1 Atraxa, Praetors\u2019 Voice", "commander")
    assert deck.entries[0].name == "Atraxa, Praetors' Voice"
