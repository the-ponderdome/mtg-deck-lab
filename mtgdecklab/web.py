"""The website: card search, card pages and the deck checker."""

import re
from urllib.parse import urlencode

from flask import Flask, abort, g, jsonify, render_template, request
from markupsafe import Markup, escape

from . import config, db
from .art import Gallery, card_art, deck_art
from .deck.analyze import FORMATS, ROLE_LABELS, analyze
from .deck.feedback import deck_synergy
from .deck.load import load_deck
from .util import CARD_TYPES, COLOR_NAMES, DECK_FORMATS, SHOWN_FORMATS

SYMBOL_URL = "https://svgs.scryfall.io/card-symbols/{}.svg"
_SYMBOL = re.compile(r"\{([^}]+)\}")
MV_CHOICES = ["0", "1", "2", "3", "4", "5", "6", "7+"]
TYPE_CHOICES = CARD_TYPES + ["Legendary"]
MAX_DECK_TEXT = 50_000


def create_app(db_path=None) -> Flask:
    app = Flask(__name__)
    app.config["DB_PATH"] = db_path or config.db_path()
    app.config["MAX_CONTENT_LENGTH"] = 512 * 1024
    gallery = Gallery(app.config["DB_PATH"])
    gallery.scenes()  # look the scenic art up now, not on the first visit

    def con():
        if "con" not in g:
            g.con = db.connect(app.config["DB_PATH"])
        return g.con

    @app.teardown_appcontext
    def close(_exc):
        c = g.pop("con", None)
        if c is not None:
            c.close()

    @app.errorhandler(db.NoDatabase)
    def no_db(_err):
        return render_template("nodata.html", path=app.config["DB_PATH"]), 503

    @app.template_filter("symbols")
    def symbols(text):
        """Swap {W}, {2}, {T} and friends for Scryfall's symbol pictures."""
        if not text:
            return ""
        out = []
        pos = 0
        for m in _SYMBOL.finditer(text):
            out.append(escape(text[pos : m.start()]))
            sym = m.group(1)
            name = sym.replace("/", "").upper()
            out.append(Markup('<img class="sym" src="{}" alt="{{{}}}">').format(SYMBOL_URL.format(name), sym))
            pos = m.end()
        out.append(escape(text[pos:]))
        return Markup("").join(out)

    @app.template_filter("rules")
    def rules(text):
        paras = [symbols(p) for p in (text or "").split("\n") if p.strip()]
        return Markup("").join(Markup("<p>{}</p>").format(p) for p in paras)

    @app.template_filter("frame")
    def frame(colors):
        """CSS for a card-frame accent in these colors: one or two mana colors, gold for more, grey for none."""
        cs = [c for c in "WUBRG" if c in (colors or "")]
        if not cs:
            return "var(--mana-c)"
        if len(cs) > 2:
            return "var(--mana-m)"
        a, b = cs[0].lower(), cs[-1].lower()
        return f"linear-gradient(90deg, var(--mana-{a}), var(--mana-{b}))"

    @app.context_processor
    def globals_():
        return {
            "DECK_FORMATS": DECK_FORMATS,
            "SHOWN_FORMATS": SHOWN_FORMATS,
            "COLOR_NAMES": COLOR_NAMES,
            "ROLE_LABELS": ROLE_LABELS,
        }

    def read_query() -> db.SearchQuery:
        a = request.args
        fmt = a.get("f", "")
        mode = a.get("cm", "any")
        try:
            page = max(1, int(a.get("page", "1")))
        except ValueError:
            page = 1
        return db.SearchQuery(
            name=a.get("q", "").strip()[:200],
            text=a.get("text", "").strip()[:200],
            colors="".join(c for c in a.getlist("c") if c in "WUBRGC"),
            color_mode=mode if mode in ("any", "exact", "within") else "any",
            type=a.get("t", "") if a.get("t", "") in TYPE_CHOICES else "",
            mv=a.get("mv", "") if a.get("mv", "") in MV_CHOICES else "",
            format=fmt if fmt in SHOWN_FORMATS else "",
            page=page,
        )

    def more_url(q: db.SearchQuery) -> str:
        args = [("q", q.name), ("text", q.text), ("cm", q.color_mode), ("t", q.type), ("mv", q.mv), ("f", q.format)]
        args += [("c", c) for c in q.colors]
        args.append(("page", str(q.page + 1)))
        return "/results?" + urlencode([(k, v) for k, v in args if v])

    @app.get("/")
    def search_page():
        q = read_query()
        result = db.search(con(), q)
        return render_template(
            "search.html",
            q=q,
            result=result,
            more_url=more_url(q),
            types=TYPE_CHOICES,
            mvs=MV_CHOICES,
            meta=db.meta(con()),
            art=gallery.pick(),
        )

    @app.get("/results")
    def results_fragment():
        q = read_query()
        result = db.search(con(), q)
        return render_template("_results.html", q=q, result=result, more_url=more_url(q))

    @app.get("/card/<oracle_id>")
    def card_page(oracle_id):
        card = db.card_by_oracle_id(con(), oracle_id)
        if card is None:
            abort(404)
        own = card_art(card)
        return render_template("card.html", card=card, art=own or gallery.pick(), card_backdrop=own is not None)

    @app.get("/api/names")
    def api_names():
        prefix = request.args.get("q", "").strip()[:100]
        if len(prefix) < 2:
            return jsonify([])
        return jsonify(db.name_complete(con(), prefix))

    @app.route("/deck", methods=["GET", "POST"])
    def deck_page():
        form = request.form if request.method == "POST" else request.args
        fmt = form.get("format", "commander")
        if fmt not in FORMATS:
            fmt = "commander"
        text = form.get("deck", "")[:MAX_DECK_TEXT]
        commander = form.get("commander", "").strip()[:300]
        report = synergy = None
        art = None
        if text.strip():
            deck = load_deck(con(), text, fmt, commander if fmt == "commander" else "")
            report = analyze(deck)
            synergy = deck_synergy(con(), deck)
            art = deck_art(gallery, deck, report)
        return render_template(
            "deck.html", fmt=fmt, text=text, commander=commander, report=report, synergy=synergy,
            art=art or gallery.pick(),
        )

    @app.errorhandler(404)
    def not_found(_err):
        page = render_template("message.html", title="Not found", message="That page does not exist.", art=gallery.pick())
        return page, 404

    return app
