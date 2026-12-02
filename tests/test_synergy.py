"""Synergy scoring with hand-made cards: no database, no network."""

from mtgdecklab.cards import Card
from mtgdecklab.deck.analyze import Deck, DeckCard
from mtgdecklab.deck.parse import COMMANDER
from mtgdecklab.deck.synergy import CardStat, Combo, CommanderStats, Outside, evaluate, name_key, strict_pips
from mtgdecklab.deck.themes import creature_types, features, names_type

ALL = ["commander", "standard", "pioneer", "modern", "legacy", "vintage", "pauper"]


def card(name, type_line="Creature — Human", text="", cost="{1}{W}", cmc=2, colors="W", pt=("2", "2"), **kw):
    creature = "Creature" in type_line
    return Card(name=name, type_line=type_line, oracle_text=text, mana_cost=cost, cmc=cmc, colors=colors,
                identity=colors, legalities={f: "legal" for f in ALL}, power=pt[0] if creature else None,
                toughness=pt[1] if creature else None, **kw)


def plains(n):
    return DeckCard(Card(name="Plains", type_line="Basic Land — Plains", produced_mana=["W"],
                         legalities={f: "legal" for f in ALL}), n)


def maker(i):
    return card(f"Token Maker {i}", text="When this creature enters, create two 1/1 white Soldier creature tokens.")


def anthem(i):
    return card(f"Banner {i}", "Enchantment", "Creatures you control get +1/+1.", "{2}{W}", 3, pt=(None, None))


def removal(i):
    return card(f"Answer {i}", "Instant", "Exile target creature.", "{W}", 1, roles={"removal"})


def bear(i, **kw):
    return card(f"Bear {i}", "Creature — Bear", "", "{1}{W}", 2, **kw)


def ogre(i, **kw):
    """Off-plan, and not cheap enough to count as a fast deck's threat."""
    return card(f"Ogre {i}", "Creature — Ogre", "", "{3}{W}", 4, pt=("3", "3"), **kw)


def sixty(spells, lands=22):
    """A 60-card deck: each spell as a 4-of."""
    return Deck("modern", [DeckCard(c, 4) for c in spells] + [plains(lands)])


TOKENS = [maker(i) for i in range(5)] + [anthem(i) for i in range(2)] + [removal(i) for i in range(2)]


# ---------------------------------------------------------------- reading cards


def test_features_read_rules_text():
    assert "makes_tokens" in features(maker(0))
    assert "go_wide" in features(anthem(0))
    swords = card("Swords", "Instant", "Exile target creature. Its controller gains life equal to its power.")
    assert "gains_life" not in features(swords)  # the opponent gains it, not you
    beast_within = card("Beast Within", "Instant", "Destroy target permanent. Its controller creates a 3/3 green "
                        "Beast creature token.")
    assert "makes_tokens" not in features(beast_within)


def test_tribes_and_token_text():
    elf = card("Elf", "Creature — Elf Druid")
    assert creature_types(elf) == {"Elf", "Druid"}
    lord = card("Lord", "Creature — Elf", "Other Elves you control get +1/+1.")
    maker_ = card("Elf Maker", "Sorcery", "Create a 1/1 green Elf Warrior creature token.", pt=(None, None))
    assert names_type(lord, "Elf") and not names_type(maker_, "Warrior")


def test_strict_pips_skip_hybrid_and_phyrexian():
    assert strict_pips(card("x", cost="{1}{B}{B}{W/B}{G/P}")) == {"B": 2}


# ---------------------------------------------------------------- 60-card decks


def test_tokens_deck_reads_its_plan_and_pairs():
    s = evaluate(sixty(TOKENS))
    assert [p.key for p in s.themes] == ["tokens"]
    assert s.weak == []
    pair = next(p for p in s.pairs if p.kind == "theme")
    assert "gets better the more creatures you have" in pair.reason and "make creature tokens" in pair.reason
    assert s.score >= 80 and s.verdict == "Very tight"


def test_off_plan_cards_are_weak_but_jobs_are_not():
    s = evaluate(sixty(TOKENS + [ogre(1), bear(1)]))
    weak = {w.card.name: w for w in s.weak}
    assert list(weak) == ["Ogre 1"]
    assert weak["Ogre 1"].reason == ("A 4-mana 3/3 that doesn't feed or use your tokens plan, and it isn't ramp, "
                                     "card draw or removal.")
    assert s.fit["Answer 0"] == "role"
    assert s.fit["Bear 1"] == "threat"  # a cheap creature is part of a fast deck's plan


def test_price_and_rarity_never_make_a_card_weak():
    cheap = ogre(1, rarity="common", prices={"usd": "0.05"})
    rare = ogre(1, rarity="mythic", prices={"usd": "90.00"})
    a, b = evaluate(sixty(TOKENS + [cheap])), evaluate(sixty(TOKENS + [rare]))
    assert [w.reason for w in a.weak] == [w.reason for w in b.weak]
    assert a.score == b.score


def test_more_off_plan_cards_lower_the_score():
    clean = evaluate(sixty(TOKENS))
    some = evaluate(sixty(TOKENS + [ogre(i) for i in range(3)]))
    lots = evaluate(sixty(TOKENS + [ogre(i) for i in range(8)]))
    assert clean.score > some.score > lots.score
    assert any("don't fit a plan" in d for d in lots.downs)


def test_a_pile_with_no_plan_scores_low():
    pile = [bear(i) for i in range(10)] + [card(f"Odd {i}", "Sorcery", "Scry 2.", pt=(None, None)) for i in range(5)]
    deck = Deck("modern", [DeckCard(c, 1 + i % 2) for i, c in enumerate(pile)] + [plains(22)])
    s = evaluate(deck)
    assert s.themes == [] and s.score < 40 and s.verdict == "Scattered"
    assert "No clear plan: few cards feed or reward each other." in s.downs
    assert s.weak == []  # without a plan nothing is "off plan"


def test_score_parts_stay_in_range():
    for deck in (sixty(TOKENS), sixty([bear(i) for i in range(9)])):
        s = evaluate(deck)
        assert 0 <= s.score <= 100
        assert all(0 <= v <= 1 for v in s.parts.values())


def test_expensive_card_in_a_fast_deck_is_slow_unless_it_costs_less():
    big = card("Big", "Creature — Giant", "", "{5}{W}{W}", 7)
    delve = card("Delver Big", "Creature — Giant", "Delve", "{5}{W}{W}", 7)
    s = evaluate(sixty(TOKENS + [big, delve]))
    weak = {w.card.name: w for w in s.weak}
    assert "slow" in weak["Big"].kinds and "Delver Big" not in {n for n, w in weak.items() if "slow" in w.kinds}


def test_hard_to_cast_color_needs():
    splash = card("Splash", "Instant", "Destroy target creature.", "{B}{B}", 2, colors="B", roles={"removal"})
    swamps = DeckCard(Card(name="Swamp", type_line="Basic Land — Swamp", produced_mana=["B"]), 3)
    deck = sixty(TOKENS + [splash], lands=19)
    deck.cards.append(swamps)
    weak = {w.card.name: w for w in evaluate(deck).weak}
    assert weak["Splash"].reason == "Needs {B}{B}, but only 3 of your mana sources make black mana."


def test_cards_that_name_a_type_link_to_it():
    boss = card("Boss", "Creature — Rat", "Return target Vehicle card from your graveyard to the battlefield.")
    ship = card("Ship", "Artifact — Vehicle", "Flying. Crew 3", "{8}", 8, colors="", pt=(None, None))
    s = evaluate(sixty(TOKENS + [boss, ship]))
    assert s.fit["Ship"] == "plan" and s.fit["Boss"] == "plan"
    assert any(p.kind == "named" and "cares about Vehicles" in p.reason for p in s.pairs)


def test_combo_pieces_pair_up_and_suggest_the_missing_piece():
    a, b = card("Combo A", "Artifact", "{T}: Untap target permanent.", pt=(None, None)), bear(9)
    missing = card("Combo C", "Instant", "Copy target spell.", "{U}", 1, colors="W")
    info = Outside(combos=[Combo(["Combo A", "Bear 9"], ["Infinite mana", "Infinite ETB"])],
                   near_combos=[Combo(["Combo A", "Combo C"], ["Win the game"], missing=["Combo C"], popularity=9)])
    s = evaluate(sixty(TOKENS + [a, b]), info, candidates=[missing])
    combo = next(p for p in s.pairs if p.kind == "combo")
    assert combo.reason == "Together they make infinite mana and infinite ETB."
    assert s.fit["Bear 9"] == "combo"
    assert s.suggestions[0].reason == "Completes a combo with Combo A: win the game."


def test_suggestions_fit_the_plan_format_and_colors():
    good = card("More Tokens", "Sorcery", "Create three 1/1 white Soldier creature tokens.", pt=(None, None))
    off_color = card("Red Tokens", "Sorcery", "Create three 1/1 red Goblin creature tokens.", "{R}", 1, colors="R")
    banned = card("Banned Tokens", "Sorcery", "Create three 1/1 white Soldier creature tokens.")
    banned.legalities["modern"] = "banned"
    unrelated = card("Scry Thing", "Sorcery", "Scry 2.", pt=(None, None))
    s = evaluate(sixty(TOKENS), candidates=[good, off_color, banned, unrelated, TOKENS[0]])
    assert [g.card.name for g in s.suggestions] == ["More Tokens"]
    assert s.suggestions[0].reason == "Makes creature tokens, for your tokens plan."


def test_control_decks_have_a_plan():
    spells = [removal(i) for i in range(6)] + [card(f"Draw {i}", "Instant", "Draw two cards.", roles={"draw"},
                                                    pt=(None, None)) for i in range(3)] + [bear(1)]
    s = evaluate(sixty(spells))
    assert [p.key for p in s.themes] == ["control"]
    assert s.fit["Bear 1"] == "threat" and s.weak == []


# ---------------------------------------------------------------- Commander


def commander_deck(spells, commander):
    cards = [DeckCard(c, 1) for c in spells] + [DeckCard(commander, 1, COMMANDER), plains(30)]
    return Deck("commander", cards)


LEADER = card("Leader, Token Lord", "Legendary Creature — Human", "At the beginning of combat, create a 1/1 white "
              "Soldier creature token.")
CMD_SPELLS = ([maker(i) for i in range(6)] + [anthem(i) for i in range(3)] + [removal(i) for i in range(4)]
              + [ogre(1), ogre(2)])


def edhrec(**stats):
    cards = {name_key(n): CardStat(inc, syn, name=n) for n, (inc, syn) in stats.items()}
    return CommanderStats("Leader, Token Lord", 1000, cards)


def test_commander_without_edhrec_uses_rules_only():
    s = evaluate(commander_deck(CMD_SPELLS, LEADER))
    assert s.commander == "Leader" and "tokens" in [p.key for p in s.themes]
    assert {w.card.name for w in s.weak} == {"Ogre 1", "Ogre 2"}
    assert any(p.kind == "commander" and p.cards[0].name == "Leader, Token Lord" for p in s.pairs)


def test_edhrec_play_rates_decide_weak_cards():
    stats = {"Ogre 1": (0.45, 0.35)}  # Ogre 1 is a known pick with this commander; Ogre 2 is not listed
    s = evaluate(commander_deck(CMD_SPELLS, LEADER), Outside(edhrec=edhrec(**stats)))
    weak = {w.card.name: w for w in s.weak}
    assert "Ogre 1" not in weak and s.fit["Ogre 1"] == "edhrec"
    assert weak["Ogre 2"].reason.endswith("and few Leader decks play it.")
    assert "edhrec" in s.parts
    assert any(p.kind == "edhrec" and "45% of Leader decks play Ogre 1" in p.reason for p in s.pairs)


def test_edhrec_suggestions_and_role_gaps():
    pick = card("Popular Pick", "Enchantment", "Creatures you control get +1/+1 and have vigilance.", pt=(None, None))
    rock = card("Mana Rock", "Artifact", "{T}: Add {C}{C}.", "{2}", 2, colors="", roles={"ramp"}, pt=(None, None))
    info = Outside(edhrec=edhrec(**{"Popular Pick": (0.6, 0.4)}))
    s = evaluate(commander_deck(CMD_SPELLS, LEADER), info, candidates=[pick, rock])
    reasons = {g.card.name: g.reason for g in s.suggestions}
    assert reasons["Popular Pick"] == ("Gets better the more creatures you have, for your tokens plan. "
                                       "In 60% of Leader decks.")
    assert reasons["Mana Rock"] == "More ramp: you have 0, most Commander decks play about 10."


def test_outside_notes_pass_through():
    s = evaluate(sixty(TOKENS), Outside(notes=["Spellbook is down."]))
    assert s.notes == ["Spellbook is down."]
