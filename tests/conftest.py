from pathlib import Path

import pytest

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
