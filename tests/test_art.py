"""The art behind each page: art crops, the scenic list and the art a checked deck gets."""

from mtgdecklab import art, db
from mtgdecklab.art import Gallery, deck_art
from mtgdecklab.cards import Card
from mtgdecklab.deck.analyze import analyze
from mtgdecklab.deck.load import load_deck
from mtgdecklab.web import create_app


def test_art_crop_comes_from_the_normal_picture(con):
    card = Card("X", image_normal="https://cards.scryfall.io/normal/front/a/b/ab.jpg?1")
    assert card.art_crop == "https://cards.scryfall.io/art_crop/front/a/b/ab.jpg?1"
    assert Card("No picture").art_crop is None
    delver = db.find_by_name(con, "Delver of Secrets")  # double-faced: the front face's art
    assert delver.art_crop and "/art_crop/front/" in delver.art_crop


def test_scenes_skip_names_not_in_the_database(db_path, monkeypatch):
    monkeypatch.setattr(art, "SCENES", [("Arid Mesa", "RW"), ("No Such Land", "U"), ("Island", "U")])
    gallery = Gallery(db_path)
    scenes = gallery.scenes()
    assert [a.name for a in scenes] == ["Arid Mesa", "Island"]
    assert all(a.url.startswith("https://cards.scryfall.io/art_crop/") and a.artist for a in scenes)
    assert gallery.pick("U").name == "Island"
    assert gallery.pick("R").name == "Arid Mesa"  # no red-only scene: one with red in it
    assert gallery.pick("G").name in ("Arid Mesa", "Island")  # nothing green: any scene


def test_missing_database_has_no_scenes(tmp_path):
    gallery = Gallery(tmp_path / "missing.db")
    assert gallery.scenes() == [] and gallery.pick() is None


def test_deck_art_is_the_commander_or_a_scene_in_the_main_color(con, db_path, monkeypatch):
    monkeypatch.setattr(art, "SCENES", [("Island", "U"), ("Mountain", "R")])
    gallery = Gallery(db_path)
    deck = load_deck(con, "Commander\n1 Atraxa, Praetors' Voice\n\nDeck\n1 Sol Ring\n1 Cultivate", "commander")
    got = deck_art(gallery, deck, analyze(deck))
    assert got.name == "Atraxa, Praetors' Voice" and got.url == deck.commanders[0].card.art_crop
    deck = load_deck(con, "4 Lightning Bolt\n4 Fire // Ice\n1 Counterspell\n20 Mountain", "modern")
    assert deck_art(gallery, deck, analyze(deck)).name == "Mountain"


def test_every_page_shows_art_with_its_credit(db_path, con):
    client = create_app(db_path).test_client()
    mesa = db.find_by_name(con, "Arid Mesa")
    credit = f'href="/card/{mesa.oracle_id}"'.encode()
    home = client.get("/").data
    assert mesa.art_crop.encode() in home and credit in home and mesa.artist.encode() in home
    assert credit in client.get("/?q=bolt").data
    assert credit in client.get("/deck").data
    missing = client.get("/nope")
    assert missing.status_code == 404 and credit in missing.data

    bolt = db.find_by_name(con, "Lightning Bolt")
    page = client.get(f"/card/{bolt.oracle_id}").data
    assert b'class="backdrop card-art"' in page and bolt.art_crop.encode() in page

    deck = client.post("/deck", data={"format": "commander", "deck": "Commander\n1 Atraxa, Praetors' Voice\n1 Sol Ring"})
    atraxa = db.find_by_name(con, "Atraxa, Praetors' Voice")
    assert atraxa.art_crop.encode() in deck.data and f'href="/card/{atraxa.oracle_id}"'.encode() in deck.data
