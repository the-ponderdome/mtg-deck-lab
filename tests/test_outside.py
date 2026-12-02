"""The outside-data cache, the EDHREC and Spellbook readers, and the deck page's synergy section.

No real network: urlopen is swapped for a fake.
"""

import io
import json
import urllib.error

import pytest

from mtgdecklab import outside
from mtgdecklab.deck import edhrec, spellbook
from mtgdecklab.deck.load import load_deck
from mtgdecklab.deck.feedback import deck_synergy
from mtgdecklab.web import create_app


class FakeNet:
    def __init__(self, replies):
        self.replies = list(replies)  # dicts to return, or exceptions to raise
        self.calls = []

    def __call__(self, req, timeout=None):
        self.calls.append((req.get_method(), req.full_url, req.data))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(json.dumps(reply).encode())


@pytest.fixture()
def net(monkeypatch, tmp_path):
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MTG_OFFLINE", "0")
    monkeypatch.setattr(outside, "SITES", {k: outside.Site(k, v.max_age, 0) for k, v in outside.SITES.items()})
    outside.reset()
    fake = FakeNet([])
    monkeypatch.setattr(outside, "urlopen", fake)
    yield fake
    outside.reset()


def test_cache_keeps_answers_and_posts_json(net):
    net.replies = [{"a": 1}]
    assert outside.get_json("spellbook", "https://x.test/combos", {"main": ["Sol Ring"]}) == {"a": 1}
    assert outside.get_json("spellbook", "https://x.test/combos", {"main": ["Sol Ring"]}) == {"a": 1}
    assert len(net.calls) == 1
    method, url, body = net.calls[0]
    assert method == "POST" and json.loads(body) == {"main": ["Sol Ring"]}
    assert list((outside.cache_dir() / "spellbook").rglob("*.json"))


def test_cache_refreshes_old_answers_and_falls_back_to_them(net, monkeypatch):
    net.replies = [{"v": 1}, OSError("down")]
    assert outside.get_json("edhrec", "https://x.test/a.json") == {"v": 1}
    monkeypatch.setattr(outside, "SITES", {k: outside.Site(k, 0, 0) for k in outside.SITES})  # all answers stale
    assert outside.get_json("edhrec", "https://x.test/a.json") == {"v": 1}  # stale beats nothing
    assert outside.is_down("edhrec") and len(net.calls) == 2
    assert outside.get_json("edhrec", "https://x.test/b.json") is None  # down: no new requests for a while
    assert len(net.calls) == 2


def test_cache_remembers_not_found(net):
    net.replies = [urllib.error.HTTPError("u", 404, "nope", {}, None)]
    assert outside.get_json("edhrec", "https://x.test/new.json") is None
    assert outside.get_json("edhrec", "https://x.test/new.json") is None
    assert len(net.calls) == 1 and not outside.is_down("edhrec")


def test_offline_never_asks(monkeypatch, tmp_path):
    monkeypatch.setenv("MTG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MTG_OFFLINE", "1")
    monkeypatch.setattr(outside, "urlopen", FakeNet([]))
    assert outside.get_json("edhrec", "https://x.test/a.json") is None


EDHREC_PAGE = {
    "tag_counts": [{"slug": "angels", "count": 900}, {"slug": "lifegain", "count": 500}, {"slug": "tokens", "count": 50}],
    "container": {"json_dict": {
        "card": {"name": "Giada, Font of Hope", "num_decks": 5000},
        "cardlists": [{"cardviews": [
            {"name": "Serra Angel", "synergy": 0.31, "num_decks": 2000, "potential_decks": 5000},
            {"name": "Delver of Secrets // Insectile Aberration", "synergy": -0.1, "num_decks": 10, "potential_decks": 5000},
        ]}],
    }},
}


def test_edhrec_slugs_and_parsing():
    assert edhrec.slug("Atraxa, Praetors' Voice") == "atraxa-praetors-voice"
    assert edhrec.slug("Lim-Dûl the Necromancer") == "lim-dul-the-necromancer"
    assert edhrec.slug("Esika, God of the Tree // The Prismatic Bridge") == "esika-god-of-the-tree"
    stats = edhrec.parse(EDHREC_PAGE, "u")
    assert stats.name == "Giada, Font of Hope" and stats.decks == 5000
    serra = stats.cards["serra angel"]
    assert (serra.inclusion, serra.synergy, serra.name) == (0.4, 0.31, "Serra Angel")
    assert "delver of secrets" in stats.cards
    assert stats.themes == ["lifegain", "tokens"]


def test_edhrec_tries_both_partner_orders(net):
    net.replies = [urllib.error.HTTPError("u", 404, "nope", {}, None), EDHREC_PAGE]
    stats = edhrec.commander_stats(["Thrasios, Triton Hero", "Tymna the Weaver"])
    assert stats is not None
    assert [c[1].rsplit("/", 1)[1] for c in net.calls] == [
        "thrasios-triton-hero-tymna-the-weaver.json", "tymna-the-weaver-thrasios-triton-hero.json"]


def _variant(names, produces, legal=True, identity="W", popularity=5):
    return {"id": "1-2", "uses": [{"card": {"name": n}} for n in names],
            "produces": [{"feature": {"name": p}} for p in produces], "requires": [],
            "popularity": popularity, "identity": identity, "legalities": {"modern": legal, "commander": legal}}


def test_spellbook_parsing_filters_near_combos():
    data = {"results": {
        "included": [_variant(["A", "B"], ["Infinite mana"])],
        "almostIncluded": [
            _variant(["A", "C"], ["Win the game"], popularity=3),
            _variant(["A", "D"], ["Win the game"], legal=False),
            _variant(["A", "E"], ["Win the game"], identity="WB"),
            _variant(["A", "F", "G"], ["Win the game"]),
        ],
    }}
    combos, near = spellbook.parse(data, "modern", "WU", {"a", "b"})
    assert [c.cards for c in combos] == [["A", "B"]] and combos[0].produces == ["Infinite mana"]
    assert [(c.cards, c.missing) for c in near] == [(["A", "C"], ["C"])]


DECK = "\n".join(f"4 {n}" for n in ["Lightning Bolt", "Mana Leak", "Counterspell", "Fire // Ice", "Delver of Secrets",
                                     "Llanowar Elves", "Serra Angel"]) + "\n10 Island\n10 Mountain"


def test_deck_synergy_works_without_outside_sites(con):
    deck = load_deck(con, DECK, "modern")
    s = deck_synergy(con, deck)
    assert s is not None and 0 <= s.score <= 100
    assert "Commander Spellbook could not be reached, so known combos are left out this time." in s.notes
    assert deck_synergy(con, load_deck(con, "4 Lightning Bolt\n20 Mountain", "modern")) is None  # too few spells


def test_deck_page_shows_synergy(db_path):
    client = create_app(db_path).test_client()
    page = client.post("/deck", data={"format": "modern", "deck": DECK})
    assert page.status_code == 200
    for text in (b'id="synergy"', b"Synergy:", b"Works well together", b"Weak in this deck", b"Try adding",
                 b"could not be reached"):
        assert text in page.data
    cmd = client.post("/deck", data={"format": "commander", "commander": "Giada, Font of Hope",
                                     "deck": "1 Serra Angel\n1 Swords to Plowshares\n" * 1 + "1 Sol Ring\n1 Rhystic Study\n"
                                     "1 Wrath of God\n1 Demonic Tutor\n1 Cultivate\n1 Counterspell\n1 Mana Leak\n"
                                     "1 Lightning Bolt\n1 Llanowar Elves\n30 Plains"})
    assert cmd.status_code == 200 and b"EDHREC could not be reached" in cmd.data
