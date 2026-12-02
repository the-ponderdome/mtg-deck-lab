# Nice Deck

A website for Magic: The Gathering cards. Look up any card ever printed. Paste a deck, pick its format, and get feedback: weak cards, cards that work well together, and how well the whole deck fits together.

Card data comes from Scryfall (https://scryfall.com). Not made by or endorsed by Wizards of the Coast.

## What it does

- **Cards**: search every card by name as you type. Typos are fine ("lightnig bolt" finds Lightning Bolt). Filter by color, type, mana value, format and rules text. Each card has a page with its picture, text, legal formats and price. Double-faced cards show both faces.
- **Deck check**: pick a format (Commander, Standard, Pioneer, Modern, Legacy, Vintage, Pauper), paste a deck list and press Check. You get:
  - cards it could not find, with "did you mean" buttons,
  - rule problems: banned or not legal cards, deck size, too many copies, cards outside the commander's colors, commander and partner rules,
  - a mana curve, color symbols against land sources, land count against the usual range,
  - counts of ramp, card draw, removal, board wipes, counterspells and tutors (from Scryfall's community card tags),
  - **synergy feedback**, as card pictures with a short reason each:
    - a synergy score from 0 to 100 with what pulls it up and down,
    - cards that work well together: known combos, a commander and the cards that feed it, payoffs with the cards that feed them, tribes, and cards made for each other,
    - weak cards: cards that don't feed or use the deck's plans, cost too much for the deck's curve, need more of a color than the lands make, or (Commander) that few decks with this commander play,
    - cards to add, each with the reason it fits.
  - the deck as card pictures grouped by type.

Deck lists can be plain (`1 Sol Ring`, `1x Sol Ring`, `4 Lightning Bolt (2X2) 117`) or exports from Arena, Moxfield, Archidekt and MTGGoldfish, with `Commander`, `Deck`, `Sideboard`, `Companion` and `Maybeboard` sections. For Commander, mark the commander with a `Commander` line, type it in the Commander box, or pick it from the buttons the checker shows.

## Setup

Needs [uv](https://docs.astral.sh/uv/). All settings come from environment variables:

| Variable | Default | What |
| --- | --- | --- |
| `MTG_DATA_DIR` | `./data` | where the card database lives |
| `MTG_HOST` | `127.0.0.1` | address the site listens on |
| `MTG_PORT` | `8768` | port the site listens on |
| `MTG_OFFLINE` | off | set to `1` to never ask EDHREC or Commander Spellbook |

On the home server use `MTG_DATA_DIR=/mnt/storage/mtg-deck-lab`.

### Get the card data

```sh
uv run mtg-refresh
```

This downloads Scryfall's `oracle_cards` and `oracle_tags` bulk files (about 32 MB together), builds `cards.db` (about 110 MB) in `MTG_DATA_DIR`, and deletes the downloads. It takes under a minute. The new database replaces the old one in one step, so you can refresh while the site runs. Scryfall updates its bulk files once a day; refreshing once a week is plenty, for example with a cron line:

```cron
0 5 * * 1  cd /path/to/mtg-deck-lab && MTG_DATA_DIR=/mnt/storage/mtg-deck-lab uv run mtg-refresh
```

`uv run mtg-refresh --cards FILE --tags FILE` builds from files you already have, and `--keep` keeps the downloads.

### Start the site

```sh
uv run mtg-deck-lab
```

Then open http://127.0.0.1:8768. To reach it from a phone on the same network, set `MTG_HOST=0.0.0.0`.

### Tests

```sh
uv run pytest
```

The tests build a small database from real Scryfall records in `tests/fixtures`, so they need no network. They run with `MTG_OFFLINE=1` and their own data folder.

## How it is built

- Python, Flask for pages, Waitress as the web server, SQLite with full-text search. Pages are rendered on the server; a little plain JavaScript adds search-as-you-type and deck page helpers.
- Card pictures and mana symbols load straight from Scryfall's image servers; nothing is downloaded or stored here.
- `mtgdecklab/art.py`: the art behind each page (see below).
- `mtgdecklab/refresh.py`: download and database build (streams the big card file instead of loading it whole).
- `mtgdecklab/db.py`: search, name lookup and typo matching.
- `mtgdecklab/deck/parse.py`: reads pasted deck text.
- `mtgdecklab/deck/load.py`: turns the text into cards from the database.
- `mtgdecklab/deck/analyze.py`: format rules and stats. Each check is a function in `CHECKS`; new kinds of feedback go there.
- Deck roles (ramp, draw and so on) come from Scryfall Tagger tags, worked out at build time in `ROLES` in `refresh.py`. All card tags are kept in the `tags` table for later use.

### Synergy feedback

No AI model and no paid service: the feedback comes from card data and rules.

- `mtgdecklab/deck/themes.py` reads what each card does for a plan from its rules text, with Tagger tags to catch what the patterns miss. A *feature* is one thing a card does ("makes creature tokens", "pays off whenever a creature dies"). A *theme* joins enablers and payoffs: tokens, sacrifice, +1/+1 counters, graveyard, instants and sorceries, lifegain, artifacts, enchantments, landfall, enter-the-battlefield effects, Auras and Equipment, poison, planeswalkers, energy and burn. Tribes come from creature types and cards that name them. To teach it a new plan, add features to `FEATURES` and a `Theme` to `THEMES`.
- `mtgdecklab/deck/synergy.py` holds the scoring, all of it pure functions with tests in `tests/test_synergy.py`:
  - A theme is one of the deck's plans when it has enough enablers *and* payoffs (fewer when the commander is part of it). 60-card decks that are mostly answers and card draw get a "control" plan.
  - Every spell gets a status: on plan (has a partner on the other side of a plan, names another card's type or name, or is the commander), combo piece, known EDHREC pick, a role card (ramp, draw, removal, wipes, counters, tutors, disruption), a cheap threat in a fast deck, or off plan.
  - Weak cards: off plan (and, in Commander with EDHREC data, rarely played with this commander), too expensive for the curve (cards with delve, convoke and other discounts are left alone), or hard to cast with the lands' colors. Price and rarity are never used.
  - The score is a weighted mix of parts, each 0 to 1: plan (35), focus (20), commander fit (15, Commander), EDHREC play rates (20, Commander), copies (10, 60-card), curve (5) and mana (5). Parts without data are left out. Known combos add up to 6; each weak off-plan card takes off 1.5 (at most 15). 80+ reads "Very tight", 65+ "Solid", 50+ "Loose", below that "Scattered".
  - Suggestions come from EDHREC's cards for the commander, the missing piece of combos one card away, and popular cards in the deck's colors and format that feed its plans. Without EDHREC, popularity is Scryfall's `edhrec_rank`.
- `mtgdecklab/deck/feedback.py` gathers what the scoring needs: outside data and candidate cards from the database.
- `mtgdecklab/outside.py` is the only way out to other sites. Answers are cached in `MTG_DATA_DIR/cache` (EDHREC for 7 days, Spellbook for 14), requests to one site are at least a second apart, a site that fails is skipped for 10 minutes, and an old cached answer is used when a fresh one can't be had. When a site can't be reached the page says so and shows the rest.
  - EDHREC (`mtgdecklab/deck/edhrec.py`): one commander page per deck (`json.edhrec.com/pages/commanders/<slug>.json`; partner pairs try both orders) for each card's play rate and synergy with that commander. Card pages aren't needed: a card's overall popularity is already in the database.
  - Commander Spellbook (`mtgdecklab/deck/spellbook.py`): one `find-my-combos` request per deck list, for combos in the deck and combos one card away (legal in the format and inside the deck's colors).

## Art and fonts

Every page shows real Magic art, always with the card's name and artist, linked to its card page. The pictures are Scryfall's `art_crop` images (the art without the card frame, about 626 px wide), worked out from each card's picture link by `Card.art_crop`.

- **Home, search, deck check before a check, not found**: a random land from `SCENES` in `mtgdecklab/art.py`, a short hand-picked list of scenic lands with at least one per color plus a few colorless landscapes. A new one is picked on every visit. The names are looked up in the card database when the site starts (and again after a refresh); a name that isn't there is skipped.
- **Card pages**: the card's own art, blurred and darkened behind the details.
- **Deck check after a check**: the commander's art, or for decks without one a scene in the deck's main color (the color with the most mana symbols).

Each page has the art twice: blurred and dark across the whole window, and sharp in a banner at no more than its real width, so it never looks stretched. Art and card pictures come from Scryfall; the art is by the artists credited on each page, © Wizards of the Coast.

Headings use [Cinzel](https://github.com/NDISCOVER/Cinzel) by Natanael Gama, under the SIL Open Font License 1.1 (`mtgdecklab/static/fonts/OFL.txt`), served from this site. Body text uses the device's own font. Panel textures are drawn in CSS; mana symbols are Scryfall's SVGs.

## Public link

Anyone can use the site at https://ponderdome.tail201782.ts.net:10000 (Tailscale Funnel to the `mtg-deck-lab-web` service on 100.112.58.1:8768). It works while the PC is on. Turn it off with `tailscale funnel --https=10000 off`; check it with `tailscale funnel status`.
