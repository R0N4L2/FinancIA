import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from data import historical_db


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    """Apunta historical_db a un .db temporal para no tocar data/historical/financia.db real."""
    db_dir = tmp_path / "historical"
    monkeypatch.setattr(historical_db, "_DB_DIR", str(db_dir))
    monkeypatch.setattr(historical_db, "_DB_PATH", str(db_dir / "test.db"))
    historical_db.init_db()
    return historical_db
