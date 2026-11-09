import sys
import os
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from data import historical_db


@pytest.fixture
def isolated_db(monkeypatch):
    """Apunta historical_db a un esquema temporal de PostgreSQL para no tocar el esquema `financia` real."""
    schema = f"financia_test_{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(historical_db, "SCHEMA", schema)
    historical_db.init_db()
    yield historical_db
    conn = historical_db.get_connection()
    with conn.cursor() as cur:
        cur.execute(f'DROP SCHEMA "{schema}" CASCADE')
    conn.commit()
    conn.close()
