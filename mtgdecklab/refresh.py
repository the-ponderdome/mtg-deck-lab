"""Download Scryfall bulk data and build the card database.

Run with `uv run mtg-refresh`. The database lands in $MTG_DATA_DIR/cards.db.
The raw downloads are deleted once the build is done.
"""

import argparse
import gzip
import json
import sqlite3
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .util import SHOWN_FORMATS, color_mask, main_type, norm

BULK_LIST = "https://api.scryfall.com/bulk-data"

# Cards that are not real game pieces (tokens, art cards, Jumpstart theme
# cards) stay out of search and deck lookups.
HIDDEN_LAYOUTS = {"token", "double_faced_token", "emblem", "art_series", "front_card"}

# Deck roles, built from Scryfall oracle tags (Tagger). A role holds every card
# tagged with an `include` tag or any tag below it, skipping the `skip`
# branches. `minus` drops cards that hold another role; `plus` adds cards from
# more tag trees even when they were dropped by `minus`.
ROLES = {
    "ramp": {"label": "Ramp", "include": ["ramp"], "skip": ["ritual"]},
    "draw": {
        "label": "Card draw",
        "include": ["card advantage"],
        "skip": ["regrowth", "loot", "rummage", "loot to library", "rummage to library", "loot to exile"],
    },
    "removal": {"label": "Removal", "include": ["removal"], "minus": ["wipe"], "plus": ["spot removal"]},
    "wipe": {"label": "Board wipes", "include": ["sweeper"]},
    "counter": {"label": "Counterspells", "include": ["counterspell"]},
    "tutor": {"label": "Tutors", "include": ["tutor"], "skip": ["tutor-land", "tutor-to"]},
}

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE cards (
    id INTEGER PRIMARY KEY,
    oracle_id TEXT NOT NULL UNIQUE,
    scryfall_id TEXT,
    name TEXT NOT NULL,
    search_name TEXT NOT NULL,
    layout TEXT,
    hidden INTEGER NOT NULL DEFAULT 0,
    mana_cost TEXT,
    cmc REAL,
    type_line TEXT,
    main_type TEXT,
    oracle_text TEXT,
    power TEXT, toughness TEXT, loyalty TEXT, defense TEXT,
    colors INTEGER NOT NULL,
    identity INTEGER NOT NULL,
    keywords TEXT,
    produced_mana TEXT,
    faces TEXT,
    image_small TEXT, image_normal TEXT, image_large TEXT,
    legalities TEXT,
    prices TEXT,
    game_changer INTEGER NOT NULL DEFAULT 0,
    reserved INTEGER NOT NULL DEFAULT 0,
    edhrec_rank INTEGER,
    rarity TEXT, set_code TEXT, set_name TEXT, released_at TEXT, artist TEXT,
    scryfall_uri TEXT
);
CREATE TABLE names (key TEXT NOT NULL, card_id INTEGER NOT NULL);
-- Only formats the site shows, and only rows that are not "not_legal".
CREATE TABLE legality (card_id INTEGER NOT NULL, format TEXT NOT NULL, status TEXT NOT NULL);
CREATE TABLE tags (card_id INTEGER NOT NULL, tag TEXT NOT NULL);
CREATE TABLE roles (card_id INTEGER NOT NULL, role TEXT NOT NULL);
CREATE VIRTUAL TABLE name_fts USING fts5(search_name, content='cards', content_rowid='id', tokenize='trigram');
CREATE VIRTUAL TABLE text_fts USING fts5(name, type_line, oracle_text, content='cards', content_rowid='id',
    tokenize='unicode61 remove_diacritics 2');
"""

INDEXES = """
CREATE INDEX names_key ON names(key);
CREATE INDEX legality_fmt ON legality(format, status, card_id);
CREATE INDEX tags_card ON tags(card_id);
CREATE INDEX tags_tag ON tags(tag);
CREATE INDEX roles_card ON roles(card_id);
CREATE INDEX roles_role ON roles(role, card_id);
CREATE INDEX cards_rank ON cards(hidden, edhrec_rank);
CREATE INDEX cards_cmc ON cards(cmc);
INSERT INTO name_fts(name_fts) VALUES('rebuild');
INSERT INTO text_fts(text_fts) VALUES('rebuild');
"""


# ---------------------------------------------------------------- download


def _get(url: str, accept: str = "application/json") -> urllib.request.addinfourl:
    req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT, "Accept": accept})
    resp = urllib.request.urlopen(req, timeout=60)
    time.sleep(0.15)  # stay well under Scryfall's 10 requests a second
    return resp


def bulk_files() -> dict:
    """Map bulk type -> (download url, updated_at) from Scryfall's bulk list."""
    with _get(BULK_LIST) as resp:
        items = json.load(resp)["data"]
    out = {}
    for item in items:
        url = item.get("jsonl_download_uri") or item.get("download_uri")
        if url:
            out[item["type"]] = (url, item.get("updated_at", ""))
    return out


def download(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with _get(url, accept="application/json, application/gzip, */*") as resp, open(tmp, "wb") as out:
        while chunk := resp.read(1 << 20):
            out.write(chunk)
    tmp.replace(dest)
    return dest


# ---------------------------------------------------------------- streaming


def iter_records(path: Path):
    """Yield objects from a Scryfall bulk file one at a time.

    Handles JSON Lines and one big JSON array, gzipped or not, without
    loading the whole file.
    """
    with open(path, "rb") as raw:
        gz = raw.read(2) == b"\x1f\x8b"
    opener = gzip.open if gz else open
    with opener(path, "rt", encoding="utf-8") as fh:
        first = ""
        while not first:
            ch = fh.read(1)
            if not ch:
                return
            first = ch.strip()
        if first == "[":
            yield from _iter_array(fh)
        else:
            line = first + fh.readline()
            if line.strip():
                yield json.loads(line)
            for line in fh:
                if line.strip():
                    yield json.loads(line)


def _iter_array(fh):
    decoder = json.JSONDecoder()
    buf = ""
    while True:
        chunk = fh.read(1 << 20)
        buf += chunk
        while True:
            buf = buf.lstrip(" \r\n\t,")
            if not buf or buf[0] == "]":
                break
            try:
                obj, end = decoder.raw_decode(buf)
            except json.JSONDecodeError:
                break  # need more text
            yield obj
            buf = buf[end:]
        if not chunk:
            return


# ---------------------------------------------------------------- build


def _faces(card: dict) -> list[dict]:
    faces = []
    for face in card.get("card_faces") or []:
        imgs = face.get("image_uris") or {}
        faces.append(
            {
                "name": face.get("name", ""),
                "mana_cost": face.get("mana_cost", ""),
                "type_line": face.get("type_line", ""),
                "oracle_text": face.get("oracle_text", ""),
                "power": face.get("power"),
                "toughness": face.get("toughness"),
                "loyalty": face.get("loyalty"),
                "defense": face.get("defense"),
                "colors": face.get("colors"),
                "image_normal": imgs.get("normal"),
                "image_large": imgs.get("large"),
            }
        )
    return faces


def card_row(card: dict) -> dict:
    faces = _faces(card)
    imgs = card.get("image_uris") or {}
    if not imgs and card.get("card_faces"):
        imgs = card["card_faces"][0].get("image_uris") or {}
    colors = card.get("colors")
    if colors is None:
        colors = sorted({c for f in card.get("card_faces") or [] for c in f.get("colors") or []})
    text = card.get("oracle_text")
    if text is None and faces:
        text = "\n//\n".join(f["oracle_text"] for f in faces)
    mana_cost = card.get("mana_cost")
    if mana_cost is None and faces:
        mana_cost = " // ".join(f["mana_cost"] for f in faces if f["mana_cost"])
    front = faces[0] if faces else {}
    type_line = card.get("type_line") or " // ".join(f["type_line"] for f in faces)
    return {
        "oracle_id": card.get("oracle_id") or card["id"],
        "scryfall_id": card.get("id"),
        "name": card["name"],
        "search_name": norm(card["name"]),
        "layout": card.get("layout"),
        "hidden": int(card.get("layout") in HIDDEN_LAYOUTS),
        "mana_cost": mana_cost or "",
        "cmc": card.get("cmc") or 0,
        "type_line": type_line,
        "main_type": main_type(type_line),
        "oracle_text": text or "",
        "power": card.get("power", front.get("power")),
        "toughness": card.get("toughness", front.get("toughness")),
        "loyalty": card.get("loyalty", front.get("loyalty")),
        "defense": card.get("defense", front.get("defense")),
        "colors": color_mask(colors),
        "identity": color_mask(card.get("color_identity")),
        "keywords": json.dumps(card.get("keywords") or []),
        "produced_mana": json.dumps(card.get("produced_mana") or []),
        "faces": json.dumps(faces),
        "image_small": imgs.get("small"),
        "image_normal": imgs.get("normal"),
        "image_large": imgs.get("large"),
        "legalities": json.dumps(card.get("legalities") or {}),
        "prices": json.dumps({k: v for k, v in (card.get("prices") or {}).items() if v}),
        "game_changer": int(bool(card.get("game_changer"))),
        "reserved": int(bool(card.get("reserved"))),
        "edhrec_rank": card.get("edhrec_rank"),
        "rarity": card.get("rarity"),
        "set_code": card.get("set"),
        "set_name": card.get("set_name"),
        "released_at": card.get("released_at"),
        "artist": card.get("artist"),
        "scryfall_uri": card.get("scryfall_uri"),
    }


def _name_keys(row: dict, faces: list[dict]) -> set[str]:
    keys = {row["search_name"]}
    for face in faces:
        if face["name"]:
            keys.add(norm(face["name"]))
    keys.discard("")
    return keys


def role_members(tag_records) -> dict[str, set[str]]:
    """Work out which oracle ids hold each deck role from oracle tag records."""
    tags = {t["id"]: t for t in tag_records}
    by_label = {t["label"]: t for t in tags.values()}
    # Tagger lists the tree both ways and the two do not always agree, so merge them.
    children: dict[str, set[str]] = {tid: set() for tid in tags}
    for t in tags.values():
        for cid in t.get("child_ids") or []:
            if cid in tags:
                children[t["id"]].add(cid)
        for pid in t.get("parent_ids") or []:
            if pid in tags:
                children[pid].add(t["id"])

    def closure(labels, skip=()):
        out: set[str] = set()
        seen: set[str] = set()
        stack = [by_label[label]["id"] for label in labels if label in by_label]
        while stack:
            tid = stack.pop()
            if tid in seen or tags[tid]["label"] in skip:
                continue
            seen.add(tid)
            out.update(g["oracle_id"] for g in tags[tid].get("taggings") or [])
            stack.extend(children[tid])
        return out

    members = {}
    for role, spec in ROLES.items():
        members[role] = closure(spec["include"], spec.get("skip", ()))
    for role, spec in ROLES.items():
        for other in spec.get("minus", ()):
            members[role] -= members[other]
        members[role] |= closure(spec.get("plus", ()))
    return members


def build_db(cards_path: Path, tags_path: Path | None, out_path: Path, source_date: str = "") -> int:
    """Build a fresh database at out_path. Returns the number of cards."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + ".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + SCHEMA)
    ids: dict[str, int] = {}
    count = 0
    cols = None
    with con:
        for card in iter_records(cards_path):
            if card.get("object") != "card" or "name" not in card:
                continue
            row = card_row(card)
            if row["oracle_id"] in ids:
                continue
            if cols is None:
                cols = list(row)
                sql = f"INSERT INTO cards ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
            cur = con.execute(sql, [row[c] for c in cols])
            card_id = cur.lastrowid
            ids[row["oracle_id"]] = card_id
            count += 1
            faces = json.loads(row["faces"])
            con.executemany(
                "INSERT INTO names VALUES (?, ?)", [(k, card_id) for k in _name_keys(row, faces)]
            )
            con.executemany(
                "INSERT INTO legality VALUES (?, ?, ?)",
                [
                    (card_id, fmt, status)
                    for fmt, status in (card.get("legalities") or {}).items()
                    if fmt in SHOWN_FORMATS and status != "not_legal"
                ],
            )
        if tags_path is not None:
            records = list(iter_records(tags_path))
            for tag in records:
                rows = {(ids[g["oracle_id"]], tag["label"]) for g in tag.get("taggings") or [] if g["oracle_id"] in ids}
                con.executemany("INSERT INTO tags VALUES (?, ?)", rows)
            for role, oracle_ids in role_members(records).items():
                con.executemany(
                    "INSERT INTO roles VALUES (?, ?)", [(ids[o], role) for o in oracle_ids if o in ids]
                )
        con.executescript(INDEXES)
        con.executemany(
            "INSERT INTO meta VALUES (?, ?)",
            [
                ("built_at", datetime.now(timezone.utc).isoformat(timespec="seconds")),
                ("source_date", source_date),
                ("card_count", str(count)),
            ],
        )
    con.execute("VACUUM")
    con.close()
    tmp.replace(out_path)
    return count


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Download Scryfall card data and build the card database.")
    parser.add_argument("--cards", type=Path, help="use this oracle cards file instead of downloading")
    parser.add_argument("--tags", type=Path, help="use this oracle tags file instead of downloading")
    parser.add_argument("--keep", action="store_true", help="keep the downloaded files")
    args = parser.parse_args(argv)

    data = config.data_dir()
    data.mkdir(parents=True, exist_ok=True)
    downloads = data / "downloads"
    fetched: list[Path] = []
    source_date = ""
    cards_path, tags_path = args.cards, args.tags
    try:
        if cards_path is None or tags_path is None:
            print("Asking Scryfall for the bulk data list...")
            files = bulk_files()
            source_date = files["oracle_cards"][1]
            for kind in ("oracle_cards", "oracle_tags"):
                if (kind == "oracle_cards" and cards_path) or (kind == "oracle_tags" and tags_path):
                    continue
                url = files[kind][0]
                dest = downloads / url.rsplit("/", 1)[-1]
                print(f"Downloading {kind} ...")
                download(url, dest)
                fetched.append(dest)
                if kind == "oracle_cards":
                    cards_path = dest
                else:
                    tags_path = dest
        print("Building the database...")
        started = time.time()
        n = build_db(cards_path, tags_path, config.db_path(), source_date)
        print(f"Done: {n} cards in {config.db_path()} ({time.time() - started:.0f}s)")
    finally:
        if not args.keep:
            for path in fetched:
                path.unlink(missing_ok=True)
            if downloads.exists() and not any(downloads.iterdir()):
                downloads.rmdir()
    return 0


if __name__ == "__main__":
    sys.exit(main())
