# Let Me Check That Deck

A website for Magic: The Gathering cards. Look up any card ever printed. Paste a deck, pick its format, and get feedback: weak cards, cards that work well together, and how well the whole deck fits together.

Card data comes from Scryfall (https://scryfall.com). Not made by or endorsed by Wizards of the Coast.

## What it does

- **Cards**: search every card by name as you type. Typos are fine ("lightnig bolt" finds Lightning Bolt). Filter by color, type, mana value, format and rules text. Each card has a page with its picture, text, legal formats and price. Double-faced cards show both faces.
- **Deck check**: pick a format (Commander, Standard, Pioneer, Modern, Legacy, Vintage, Pauper), paste a deck list and press Check. You get:
  - cards it could not find, with "did you mean" buttons,
  - rule problems: banned or not legal cards, deck size, too many copies, cards outside the commander's colors, commander and partner rules,
  - a mana curve, color symbols against land sources, land count against the usual range,
  - counts of ramp, card draw, removal, board wipes, counterspells and tutors (from Scryfall's community card tags),
  - the deck as card pictures grouped by type.

Deck lists can be plain (`1 Sol Ring`, `1x Sol Ring`, `4 Lightning Bolt (2X2) 117`) or exports from Arena, Moxfield, Archidekt and MTGGoldfish, with `Commander`, `Deck`, `Sideboard`, `Companion` and `Maybeboard` sections. For Commander, mark the commander with a `Commander` line, type it in the Commander box, or pick it from the buttons the checker shows.

## Setup

Needs [uv](https://docs.astral.sh/uv/). All settings come from environment variables:

| Variable | Default | What |
| --- | --- | --- |
| `MTG_DATA_DIR` | `./data` | where the card database lives |
| `MTG_HOST` | `127.0.0.1` | address the site listens on |
| `MTG_PORT` | `8768` | port the site listens on |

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

The tests build a small database from real Scryfall records in `tests/fixtures`, so they need no network.

## How it is built

- Python, Flask for pages, Waitress as the web server, SQLite with full-text search. Pages are rendered on the server; a little plain JavaScript adds search-as-you-type and deck page helpers.
- Card pictures and mana symbols load straight from Scryfall's image servers; nothing is downloaded or stored here.
- `mtgdecklab/refresh.py`: download and database build (streams the big card file instead of loading it whole).
- `mtgdecklab/db.py`: search, name lookup and typo matching.
- `mtgdecklab/deck/parse.py`: reads pasted deck text.
- `mtgdecklab/deck/load.py`: turns the text into cards from the database.
- `mtgdecklab/deck/analyze.py`: format rules and stats. Each check is a function in `CHECKS`; new kinds of feedback go there.
- Deck roles (ramp, draw and so on) come from Scryfall Tagger tags, worked out at build time in `ROLES` in `refresh.py`. All card tags are kept in the `tags` table for later use.
