import os
import tempfile
from pathlib import Path

import pytest

# Tests never reach EDHREC or Commander Spellbook (the cache tests fake the network),
# and never read the real cache.
os.environ["MTG_OFFLINE"] = "1"
os.environ["MTG_DATA_DIR"] = tempfile.mkdtemp(prefix="mtg-test-")

from mtgdecklab import db
from mtgdecklab.refresh import build_db

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def db_path(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("data") / "cards.db"
    build_db(FIXTURES / "oracle-cards.jsonl", FIXTURES / "oracle-tags.jsonl", path, "test")
    return path


@pytest.fixture()
def con(db_path):
    c = db.connect(db_path)
    yield c
    c.close()
