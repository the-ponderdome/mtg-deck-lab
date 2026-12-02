"""Start the site: `uv run mtg-deck-lab`. Host and port come from MTG_HOST and MTG_PORT."""

import sys

from waitress import serve

from . import config
from .web import create_app


def main() -> int:
    app = create_app()
    if not config.db_path().exists():
        print(f"No card database at {config.db_path()}. Run `uv run mtg-refresh` first.", file=sys.stderr)
    print(f"Let Me Check That Deck on http://{config.host()}:{config.port()}")
    serve(app, host=config.host(), port=config.port(), threads=8)
    return 0


if __name__ == "__main__":
    sys.exit(main())
