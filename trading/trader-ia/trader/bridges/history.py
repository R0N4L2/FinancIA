"""Puente FinancIA -> trader-ia: el histórico diario de hasta 10 años de FinancIA (esquema `financia`
del mismo PostgreSQL) alimenta market.ohlcv, así el VaR, GARCH y los pesos de cartera usan más historia.

La copia la hace la función SQL market.import_financia_history (db/schema.sql): solo inserta las velas
que falten, nunca pisa las de Freqtrade. Uso: uv run python -m trader.bridges.history
"""
from ..db import connect
from ..jobs import SYMBOLS


def import_history(conn, symbols: list[str]) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT market.import_financia_history(%s)", (symbols,))
        return cur.fetchone()[0]


def main() -> None:
    conn = connect()
    if conn is None:
        raise SystemExit("PostgreSQL no disponible")
    with conn:
        n = import_history(conn, SYMBOLS)
    print(f"{n} velas diarias nuevas desde FinancIA")


if __name__ == "__main__":
    main()
