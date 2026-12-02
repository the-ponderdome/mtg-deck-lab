"""Database build, search, name lookup, deck loading and the web pages, on a small real-data fixture."""

import gzip
import json
from pathlib import Path

from mtgdecklab import db
from mtgdecklab.deck.analyze import analyze
from mtgdecklab.deck.load import load_deck
from mtgdecklab.refresh import build_db, iter_records
from mtgdecklab.web import create_app

FIXTURES = Path(__file__).parent / "fixtures"


def test_stream_reader_handles_jsonl_and_gzipped_json_array(tmp_path):
    records = list(iter_records(FIXTURES / "oracle-cards.jsonl"))
    array = tmp_path / "cards.json.gz"
    with gzip.open(array, "wt", encoding="utf-8") as fh:
        json.dump(records, fh, indent=1)
    assert [r["name"] for r in iter_records(array)] == [r["name"] for r in records]


def test_build_from_json_array_matches(tmp_path):
    array = tmp_path / "cards.json"
    array.write_text(json.dumps(list(iter_records(FIXTURES / "oracle-cards.jsonl"))))
    n = build_db(array, None, tmp_path / "x.db")
    assert n == 30


def test_roles_follow_the_tag_tree(con):
    def roles(name):
        return db.find_by_name(con, name).roles

    assert "ramp" in roles("Sol Ring")
    assert "ramp" in roles("Cultivate") and "tutor" not in roles("Cultivate")  # land search is ramp, not a tutor
    assert "tutor" in roles("Demonic Tutor")
    assert "counter" in roles("Counterspell")
    assert "counter" in roles("Mana Leak")  # only linked by its tag's parent_ids
    assert "wipe" in roles("Wrath of God") and "removal" not in roles("Wrath of God")
    assert "removal" in roles("Swords to Plowshares")
    assert "draw" in roles("Rhystic Study")


def test_name_lookup(con):
    found = db.find_ids_by_names(con, [
        "fire/ice", "Fire // Ice", "Lim-Dul's Vault", "Fable of the Mirror-Breaker",
        "Llanowar Elves", "A-Lightning Bolt", "LIGHTNING BOLT", "Nope Card",
    ])
    cards = db.cards_by_ids(con, found.values())
    name = {k: cards[v].name for k, v in found.items()}
    assert name["fire/ice"] == name["Fire // Ice"] == "Fire // Ice"
    assert name["Lim-Dul's Vault"] == "Lim-Dûl's Vault"
    assert name["Fable of the Mirror-Breaker"].startswith("Fable of the Mirror-Breaker //")
    assert cards[found["Llanowar Elves"]].layout == "normal"  # the card, not the token
    assert name["A-Lightning Bolt"] == name["LIGHTNING BOLT"] == "Lightning Bolt"
    assert "Nope Card" not in found


def test_search_by_name_and_typos(con):
    res = db.search(con, db.SearchQuery(name="bolt"))
    assert [c.name for c in res.cards] == ["Lightning Bolt"]
    res = db.search(con, db.SearchQuery(name="lightnig blot"))
    assert res.fuzzy and res.cards[0].name == "Lightning Bolt"
    res = db.search(con, db.SearchQuery(name="serra angle"))
    assert res.cards[0].name == "Serra Angel"
    assert db.suggest_names(con, "Swords to Plowshare")[0] == "Swords to Plowshares"


def test_search_hides_tokens(con):
    res = db.search(con, db.SearchQuery(name="llanowar"))
    assert [c.layout for c in res.cards] == ["normal"]


def test_search_filters(con):
    def names(**kw):
        return {c.name for c in db.search(con, db.SearchQuery(per_page=100, **kw)).cards}

    assert names(colors="R", color_mode="exact", type="Instant") == {"Lightning Bolt"}
    assert "Fire // Ice" in names(colors="R", type="Instant")
    within = names(colors="W", color_mode="within", type="Creature")
    assert "Serra Angel" in within and "Atraxa, Praetors' Voice" not in within
    assert "Black Lotus" not in names(format="legacy")
    assert "Sol Ring" not in names(format="modern") and "Sol Ring" in names(format="commander")
    assert "Black Lotus" in names(mv="0") and {"Sol Ring", "Lightning Bolt"} <= names(mv="1")
    assert "Rhystic Study" in names(text="draw a card")
    assert names(colors="C", type="Artifact") >= {"Sol Ring", "Black Lotus"}


def test_load_deck_with_commander_field_and_unknown_cards(con):
    text = "1 Giada, Font of Hope\n1 Sol Ring\n1 Lightning Bolt\n1 Serra Angle\n10 Plains"
    deck = load_deck(con, text, "commander", "Giada, Font of Hope")
    assert [dc.card.name for dc in deck.commanders] == ["Giada, Font of Hope"]
    assert all(dc.card.name != "Giada, Font of Hope" for dc in deck.main)
    assert [(u.name, u.suggestions[0]) for u in deck.unknown] == [("Serra Angle", "Serra Angel")]
    report = analyze(deck)
    assert {i.key for i in report.issues} >= {"unknown", "identity", "size"}
    assert next(i for i in report.issues if i.key == "identity").cards == ["Lightning Bolt"]
    assert "(1 more not found.)" in next(i for i in report.issues if i.key == "size").title


def test_load_deck_merges_repeated_lines(con):
    deck = load_deck(con, "2 Lightning Bolt\n2 Lightning Bolt (2X2) 117\nSB: 1 Lightning Bolt", "modern")
    assert sorted((dc.section, dc.count) for dc in deck.cards) == [("main", 4), ("sideboard", 1)]
    report = analyze(deck)
    assert next(i for i in report.issues if i.key == "copies").cards == ["Lightning Bolt (5)"]


def test_pages(db_path, con):
    client = create_app(db_path).test_client()
    page = client.get("/?q=bolt")
    assert page.status_code == 200 and b"Lightning Bolt" in page.data
    frag = client.get("/results?q=lightnig+bolt")
    assert b"Close names" in frag.data and b"Lightning Bolt" in frag.data
    delver = db.find_by_name(con, "Delver of Secrets")
    card = client.get(f"/card/{delver.oracle_id}")
    assert b"Insectile Aberration" in card.data and card.data.count(b'class="face"') == 2
    assert client.get("/card/not-a-card").status_code == 404
    names = client.get("/api/names?q=atra").get_json()
    assert names == ["Atraxa, Praetors' Voice"]
    deck = client.post("/deck", data={"format": "commander", "deck": "1 Sol Ring\n1 Serra Angle", "commander": ""})
    assert deck.status_code == 200
    assert b"Did you mean" in deck.data and b"Serra Angel" in deck.data
    assert client.get("/deck").status_code == 200


def test_missing_database_page(tmp_path):
    client = create_app(tmp_path / "missing.db").test_client()
    page = client.get("/")
    assert page.status_code == 503 and b"mtg-refresh" in page.data
