"""Read cards from the SQLite database: lookups, search and name matching."""

import json
import sqlite3
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from .cards import Card
from .util import COLOR_BITS, mask_colors, norm

CARD_COLUMNS = (
    "id, oracle_id, name, layout, mana_cost, cmc, type_line, main_type, oracle_text, power, toughness, "
    "loyalty, defense, colors, identity, keywords, produced_mana, faces, image_small, image_normal, "
    "image_large, legalities, prices, game_changer, reserved, edhrec_rank, rarity, set_code, set_name, "
    "released_at, artist, scryfall_uri"
)

RANK_ORDER = "c.edhrec_rank IS NULL, c.edhrec_rank, c.name"


class NoDatabase(Exception):
    pass


def connect(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise NoDatabase(str(path))
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def _card(row: sqlite3.Row, roles=(), tags=()) -> Card:
    return Card(
        id=row["id"],
        oracle_id=row["oracle_id"],
        name=row["name"],
        layout=row["layout"] or "normal",
        mana_cost=row["mana_cost"] or "",
        cmc=row["cmc"] or 0,
        type_line=row["type_line"] or "",
        main_type=row["main_type"] or "",
        oracle_text=row["oracle_text"] or "",
        power=row["power"],
        toughness=row["toughness"],
        loyalty=row["loyalty"],
        defense=row["defense"],
        colors=mask_colors(row["colors"]),
        identity=mask_colors(row["identity"]),
        keywords=json.loads(row["keywords"] or "[]"),
        produced_mana=json.loads(row["produced_mana"] or "[]"),
        faces=json.loads(row["faces"] or "[]"),
        image_small=row["image_small"],
        image_normal=row["image_normal"],
        image_large=row["image_large"],
        legalities=json.loads(row["legalities"] or "{}"),
        prices=json.loads(row["prices"] or "{}"),
        game_changer=bool(row["game_changer"]),
        reserved=bool(row["reserved"]),
        edhrec_rank=row["edhrec_rank"],
        rarity=row["rarity"] or "",
        set_code=row["set_code"] or "",
        set_name=row["set_name"] or "",
        released_at=row["released_at"] or "",
        artist=row["artist"] or "",
        scryfall_uri=row["scryfall_uri"] or "",
        roles=set(roles),
        tags=list(tags),
    )


def meta(con) -> dict:
    return {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM meta")}


def cards_by_ids(con, ids, with_tags=False) -> dict[int, Card]:
    ids = list(dict.fromkeys(ids))
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    roles: dict[int, list] = {}
    for r in con.execute(f"SELECT card_id, role FROM roles WHERE card_id IN ({marks})", ids):
        roles.setdefault(r[0], []).append(r[1])
    tags: dict[int, list] = {}
    if with_tags:
        for r in con.execute(f"SELECT card_id, tag FROM tags WHERE card_id IN ({marks}) ORDER BY tag", ids):
            tags.setdefault(r[0], []).append(r[1])
    rows = con.execute(f"SELECT {CARD_COLUMNS} FROM cards WHERE id IN ({marks})", ids)
    return {r["id"]: _card(r, roles.get(r["id"], ()), tags.get(r["id"], ())) for r in rows}


def card_by_oracle_id(con, oracle_id: str) -> Card | None:
    row = con.execute("SELECT id FROM cards WHERE oracle_id = ?", (oracle_id,)).fetchone()
    if not row:
        return None
    return cards_by_ids(con, [row["id"]], with_tags=True)[row["id"]]


# ---------------------------------------------------------------- names


def find_by_name(con, name: str) -> Card | None:
    """Exact lookup by card name or face name, ignoring case, accents and punctuation."""
    ids = find_ids_by_names(con, [name])
    return cards_by_ids(con, ids.values()).get(ids.get(name)) if ids else None


def find_ids_by_names(con, names) -> dict[str, int]:
    """Map each given name to a card id, for names that match exactly."""
    keys = {}
    for name in names:
        key = norm(name)
        if key.startswith("a ") and "-" in name[:2]:
            key = key[2:]  # Arena's rebalanced "A-" cards: use the paper card
        keys[name] = key
    wanted = list(set(keys.values()))
    found: dict[str, int] = {}
    for start in range(0, len(wanted), 500):
        chunk = wanted[start : start + 500]
        marks = ",".join("?" * len(chunk))
        rows = con.execute(
            f"SELECT n.key, c.id FROM names n JOIN cards c ON c.id = n.card_id WHERE n.key IN ({marks}) "
            f"ORDER BY c.hidden, (c.search_name != n.key), {RANK_ORDER}",
            chunk,
        )
        for key, card_id in rows:
            found.setdefault(key, card_id)
    return {name: found[key] for name, key in keys.items() if key in found}


def _fts_phrase(text: str) -> str:
    return '"' + text.replace('"', "") + '"'


def fuzzy_ids(con, query: str, where: str = "1", params=(), limit: int = 60, min_score: float = 0.55) -> list[int]:
    """Card ids whose names look like the query, best first. Survives typos."""
    q = norm(query)
    if len(q) < 3:
        return []
    grams = {q[i : i + 3] for i in range(len(q) - 2)}
    match = " OR ".join(_fts_phrase(g) for g in grams)
    rows = con.execute(
        f"SELECT c.id, c.search_name, c.edhrec_rank FROM name_fts f JOIN cards c ON c.id = f.rowid "
        f"WHERE name_fts MATCH ? AND c.hidden = 0 AND {where} ORDER BY f.rank LIMIT 400",
        (match, *params),
    ).fetchall()
    scored = []
    for card_id, name, rank in rows:
        score = SequenceMatcher(None, q, name).ratio()
        if len(name) > len(q):  # typing the start of a long name
            score = max(score, 0.97 * SequenceMatcher(None, q, name[: len(q)]).ratio())
        if score >= min_score:
            scored.append((-score, rank if rank is not None else 10**9, card_id))
    scored.sort()
    return [card_id for _, _, card_id in scored[:limit]]


def suggest_names(con, name: str, n: int = 3) -> list[str]:
    ids = fuzzy_ids(con, name, limit=n, min_score=0.5)
    rows = {r[0]: r[1] for r in con.execute(
        f"SELECT id, name FROM cards WHERE id IN ({','.join('?' * len(ids))})", ids
    )} if ids else {}
    return [rows[i] for i in ids if i in rows]


# ---------------------------------------------------------------- search


@dataclass
class SearchQuery:
    name: str = ""
    text: str = ""
    colors: str = ""  # letters from WUBRGC
    color_mode: str = "any"  # any | exact | within
    type: str = ""
    mv: str = ""  # "", "0".."6", "7+"
    format: str = ""
    page: int = 1
    per_page: int = 60

    @property
    def empty(self) -> bool:
        return not (self.name or self.text or self.colors or self.type or self.mv or self.format)


@dataclass
class SearchResult:
    cards: list
    total: int
    fuzzy: bool
    has_more: bool


def _filters(q: SearchQuery) -> tuple[list[str], list]:
    where, params = ["c.hidden = 0"], []
    letters = [c for c in q.colors.upper() if c in COLOR_BITS]
    mask = sum(COLOR_BITS[c] for c in set(letters))
    colorless = "C" in q.colors.upper()
    if letters or colorless:
        if q.color_mode == "exact":
            where.append("c.colors = ?")
            params.append(mask)
        elif q.color_mode == "within":
            where.append("(c.identity & ?) = 0")
            params.append(31 & ~mask)
        else:
            parts = []
            if mask:
                parts.append("(c.colors & ?) != 0")
                params.append(mask)
            if colorless:
                parts.append("c.colors = 0")
            where.append("(" + " OR ".join(parts) + ")")
    if q.type:
        where.append("c.type_line LIKE ?")
        params.append(f"%{q.type}%")
    if q.mv:
        if q.mv.endswith("+"):
            where.append("c.cmc >= ?")
            params.append(float(q.mv[:-1]))
        else:
            where.append("c.cmc = ?")
            params.append(float(q.mv))
    if q.format:
        where.append(
            "c.id IN (SELECT card_id FROM legality WHERE format = ? AND status IN ('legal', 'restricted'))"
        )
        params.append(q.format)
    words = norm(q.text).split()
    if words:
        expr = " AND ".join(_fts_phrase(w) for w in words)
        where.append("c.id IN (SELECT rowid FROM text_fts WHERE text_fts MATCH ?)")
        params.append("{type_line oracle_text} : (" + expr + ")")
    return where, params


def search(con, q: SearchQuery) -> SearchResult:
    where, params = _filters(q)
    name = norm(q.name)
    order = RANK_ORDER
    order_params: list = []
    if name:
        long_words = [w for w in name.split() if len(w) >= 3]
        short_words = [w for w in name.split() if len(w) < 3]
        name_where = list(where)
        name_params = list(params)
        if long_words:
            name_where.append("c.id IN (SELECT rowid FROM name_fts WHERE name_fts MATCH ?)")
            name_params.append(" AND ".join(_fts_phrase(w) for w in long_words))
        for w in short_words:
            name_where.append("(' ' || c.search_name) LIKE ?")
            name_params.append(f"% {w}%")
        order = (
            "CASE WHEN c.search_name = ? THEN 0 WHEN c.search_name LIKE ? THEN 1 WHEN c.search_name LIKE ? THEN 2 "
            "WHEN (' ' || c.search_name) LIKE ? THEN 3 ELSE 4 END, " + RANK_ORDER
        )
        order_params = [name, f"{name} %", f"{name}%", f"% {name}%"]
        total = con.execute(
            f"SELECT count(*) FROM cards c WHERE {' AND '.join(name_where)}", name_params
        ).fetchone()[0]
        if total == 0:
            ids = fuzzy_ids(con, name, " AND ".join(where), params, limit=q.per_page)
            cards = cards_by_ids(con, ids)
            return SearchResult([cards[i] for i in ids if i in cards], len(ids), True, False)
        where, params = name_where, name_params
    else:
        total = con.execute(f"SELECT count(*) FROM cards c WHERE {' AND '.join(where)}", params).fetchone()[0]
    offset = (max(q.page, 1) - 1) * q.per_page
    ids = [
        r[0]
        for r in con.execute(
            f"SELECT c.id FROM cards c WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?",
            [*params, *order_params, q.per_page, offset],
        )
    ]
    cards = cards_by_ids(con, ids)
    return SearchResult([cards[i] for i in ids], total, False, offset + len(ids) < total)


def name_complete(con, prefix: str, limit: int = 8) -> list[str]:
    """Card names for an autocomplete box."""
    res = search(con, SearchQuery(name=prefix, per_page=limit))
    return [c.name for c in res.cards]


def candidate_ids(con, fmt: str, colors: str, words=(), limit: int = 1500) -> list[int]:
    """Popular nonland cards legal in a format and inside the given colors.

    With `words`, only cards whose type line or rules text holds one of them
    (for creature types: "Zombie" finds Zombies and cards that care about them).
    """
    mask = sum(COLOR_BITS[c] for c in set(colors) if c in COLOR_BITS)
    where = [
        "c.hidden = 0", "c.main_type != 'Land'", "(c.identity & ?) = 0",
        "c.id IN (SELECT card_id FROM legality WHERE format = ? AND status IN ('legal', 'restricted'))",
    ]
    params: list = [31 & ~mask, fmt]
    if words:
        where.append("(" + " OR ".join("(c.type_line LIKE ? OR c.oracle_text LIKE ?)" for _ in words) + ")")
        for w in words:
            params += [f"%{w}%", f"%{w}%"]
    rows = con.execute(
        f"SELECT c.id FROM cards c WHERE {' AND '.join(where)} ORDER BY {RANK_ORDER} LIMIT ?", [*params, limit]
    )
    return [r[0] for r in rows]
