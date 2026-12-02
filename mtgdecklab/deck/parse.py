"""Read a pasted deck list.

Handles the usual text forms:

    1 Sol Ring
    1x Sol Ring
    4 Lightning Bolt (2X2) 117
    1 Sol Ring (CMR) 263 *F*
    SB: 2 Pyroblast
    1x Atraxa, Praetors' Voice (2x2) 190 [Commander{top}]   (Archidekt)

and section headers such as "Commander", "Deck", "Sideboard", "Companion",
"Maybeboard" (Arena and Moxfield exports), with or without "//" or a colon.
When a list has no headers, a short block after a blank line is read as the
sideboard (or as the commander for Commander decks).
"""

import re
from dataclasses import dataclass, field

MAIN, COMMANDER, COMPANION, SIDEBOARD, MAYBE = "main", "commander", "companion", "sideboard", "maybe"
SKIP = "skip"

SECTION_WORDS = {
    "commander": COMMANDER,
    "commanders": COMMANDER,
    "command zone": COMMANDER,
    "companion": COMPANION,
    "companions": COMPANION,
    "deck": MAIN,
    "main": MAIN,
    "maindeck": MAIN,
    "main deck": MAIN,
    "mainboard": MAIN,
    "library": MAIN,
    "sideboard": SIDEBOARD,
    "side": SIDEBOARD,
    "side board": SIDEBOARD,
    "maybeboard": MAYBE,
    "maybe": MAYBE,
    "maybe board": MAYBE,
    "considering": MAYBE,
    "tokens": SKIP,
    "token": SKIP,
    "about": SKIP,
}

# Type headings some sites put inside the main deck ("Creatures (24)").
TYPE_HEADINGS = {
    "creature", "creatures", "instant", "instants", "sorcery", "sorceries", "artifact", "artifacts",
    "enchantment", "enchantments", "planeswalker", "planeswalkers", "land", "lands", "battle",
    "battles", "spells", "other", "others", "nonland", "nonlands",
}

_HEADER = re.compile(r"^(?:/{2,}|#+)?\s*([A-Za-z][A-Za-z ]*)(?:\(\d+\))?\s*:?\s*(.*)$")
_COUNT = re.compile(r"^(\d+)\s*[xX]?\s+(.+)$")
_TRAIL_COUNT = re.compile(r"^(.+?)\s+[xX](\d+)$")
_SET = re.compile(r"\s+[\(\[]([A-Za-z0-9]{2,8})[\)\]](?:\s+([A-Za-z0-9\-\u2605\u2606]+))?$")
_MARKS = re.compile(r"\s+\*[A-Za-z]+\*")
_CARET = re.compile(r"\s*\^[^^]*\^")
_BRACKET = re.compile(r"\s*\[([^\]]*)\]\s*$")


@dataclass
class Entry:
    name: str
    count: int = 1
    section: str = MAIN
    set_code: str | None = None
    number: str | None = None
    line: int = 0


@dataclass
class ParsedDeck:
    entries: list[Entry] = field(default_factory=list)
    unread: list[tuple[int, str]] = field(default_factory=list)  # (line number, text)
    used_headers: bool = False

    def section(self, name: str) -> list[Entry]:
        return [e for e in self.entries if e.section == name]

    def count(self, name: str) -> int:
        return sum(e.count for e in self.section(name))


def _header(line: str) -> tuple[str, str] | None:
    """Return (section, rest of line) if the line is a section header."""
    m = _HEADER.match(line)
    if not m:
        return None
    word = m.group(1).strip().lower()
    rest = m.group(2).strip()
    if word in SECTION_WORDS:
        # "Sideboard" alone, "Sideboard:", "// Sideboard", or "Commander: 1 Atraxa"
        if rest and not (line.strip().endswith(":") or ":" in line):
            return None
        return SECTION_WORDS[word], rest
    if word in TYPE_HEADINGS and not rest:
        return MAIN, ""
    return None


def _card_line(text: str) -> Entry | None:
    section = None
    text = _CARET.sub("", text).strip()
    while True:  # trailing [Category] tags from Archidekt, or [SET]
        m = _BRACKET.search(text)
        if not m:
            break
        tag = m.group(1).split("{")[0].split(",")[0].strip().lower()
        if tag in SECTION_WORDS and SECTION_WORDS[tag] != SKIP:
            section = SECTION_WORDS[tag]
        text = text[: m.start()].rstrip()
    if "*CMDR*" in text.upper():
        section = COMMANDER
    text = _MARKS.sub("", text).strip()
    count = 1
    m = _COUNT.match(text)
    if m:
        count, text = int(m.group(1)), m.group(2).strip()
    else:
        m = _TRAIL_COUNT.match(text)
        if m:
            text, count = m.group(1).strip(), int(m.group(2))
    set_code = number = None
    m = _SET.search(text)
    if m:
        set_code, number = m.group(1).upper(), m.group(2)
        text = text[: m.start()].strip()
    if not text or count <= 0 or not re.search(r"[A-Za-z]", text):
        return None
    entry = Entry(name=text, count=count, set_code=set_code, number=number)
    if section:
        entry.section = section
    return entry


def parse_deck(text: str, fmt: str = "commander") -> ParsedDeck:
    deck = ParsedDeck()
    section = MAIN
    blocks: list[list[Entry]] = [[]]
    for no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip().replace("\u2019", "'")
        if not line:
            if blocks[-1]:
                blocks.append([])
            continue
        if line.lower().startswith("sb:"):
            entry = _card_line(line[3:])
            if entry:
                entry.section, entry.line = SIDEBOARD, no
                deck.entries.append(entry)
            else:
                deck.unread.append((no, raw.strip()))
            continue
        head = _header(line)
        if head:
            section, rest = head
            deck.used_headers = True
            if not rest:
                continue
            line = rest
        if section == SKIP:
            continue
        if line.startswith(("//", "#")):
            continue  # a comment
        entry = _card_line(line)
        if entry is None:
            deck.unread.append((no, raw.strip()))
            continue
        if entry.section == MAIN:
            entry.section = section
        entry.line = no
        deck.entries.append(entry)
        blocks[-1].append(entry)

    if not deck.used_headers:
        _guess_sections([b for b in blocks if b], fmt)
    return deck


def _guess_sections(blocks: list[list[Entry]], fmt: str) -> None:
    """Without headers, a short block set apart by a blank line is the
    sideboard (60-card formats) or the commander (Commander)."""
    if len(blocks) < 2:
        return
    sizes = [sum(e.count for e in b if e.section == MAIN) for b in blocks]
    total = sum(sizes)
    if fmt == "commander":
        for i in (-1, 0):
            if 1 <= sizes[i] <= 2 and total - sizes[i] >= 90:
                for e in blocks[i]:
                    if e.section == MAIN:
                        e.section = COMMANDER
                return
    elif 1 <= sizes[-1] <= 15 and total - sizes[-1] >= 40:
        for e in blocks[-1]:
            if e.section == MAIN:
                e.section = SIDEBOARD
