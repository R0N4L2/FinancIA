import pandas as pd
import pytest


def _yfinance_style_df():
    idx = pd.date_range("2024-01-01", periods=3, freq="D", tz="UTC")
    return pd.DataFrame(
        {"Open": [1.0, 2.0, 3.0], "High": [1.5, 2.5, 3.5], "Low": [0.5, 1.5, 2.5],
         "Close": [1.2, 2.2, 3.2], "Volume": [100, 200, 300]},
        index=idx,
    )


def _ccxt_style_df():
    base_ms = int(pd.Timestamp("2024-01-01", tz="UTC").timestamp() * 1000)
    day_ms = 24 * 60 * 60 * 1000
    return pd.DataFrame({
        "timestamp": [base_ms, base_ms + day_ms, base_ms + 2 * day_ms],
        "open": [1.0, 2.0, 3.0], "high": [1.5, 2.5, 3.5], "low": [0.5, 1.5, 2.5],
        "close": [1.2, 2.2, 3.2], "volume": [100, 200, 300],
    })


def test_schema_creates_tables(isolated_db):
    conn = isolated_db.get_connection()
    with conn.cursor() as cur:
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s",
                    (isolated_db.SCHEMA,))
        tables = {r[0] for r in cur.fetchall()}
    conn.close()
    assert {"ohlcv", "predictions", "kpis"} <= tables


def test_normalize_df_yfinance_style(isolated_db):
    norm = isolated_db._normalize_df(_yfinance_style_df())
    assert list(norm.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(norm) == 3
    assert norm["ts"].iloc[0] == int(pd.Timestamp("2024-01-01", tz="UTC").timestamp() * 1000)


def test_normalize_df_ccxt_style(isolated_db):
    norm = isolated_db._normalize_df(_ccxt_style_df())
    assert list(norm.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(norm) == 3
    assert norm["ts"].iloc[0] == int(pd.Timestamp("2024-01-01", tz="UTC").timestamp() * 1000)


def test_upsert_ohlcv_is_idempotent(isolated_db):
    df = _ccxt_style_df()
    n1 = isolated_db.upsert_ohlcv(df, "crypto", "BTC/USDT", "1d", "binance")
    n2 = isolated_db.upsert_ohlcv(df, "crypto", "BTC/USDT", "1d", "binance")
    assert n1 == 3
    assert n2 == 3  # upsert reporta filas procesadas, no duplica

    result = isolated_db.query_ohlcv("crypto", "BTC/USDT", "1d")
    assert len(result) == 3  # sin duplicados pese a 2 corridas


def test_upsert_ohlcv_updates_existing_row(isolated_db):
    df = _ccxt_style_df()
    isolated_db.upsert_ohlcv(df, "crypto", "BTC/USDT", "1d", "binance")

    updated = df.copy()
    updated.loc[0, "close"] = 999.0
    isolated_db.upsert_ohlcv(updated, "crypto", "BTC/USDT", "1d", "binance")

    result = isolated_db.query_ohlcv("crypto", "BTC/USDT", "1d")
    assert result.iloc[0]["close"] == 999.0


def test_upsert_ohlcv_empty_df_returns_zero(isolated_db):
    assert isolated_db.upsert_ohlcv(pd.DataFrame(), "crypto", "BTC/USDT", "1d", "binance") == 0
    assert isolated_db.upsert_ohlcv(None, "crypto", "BTC/USDT", "1d", "binance") == 0


def test_get_last_ts(isolated_db):
    assert isolated_db.get_last_ts("crypto", "BTC/USDT", "1d") is None
    isolated_db.upsert_ohlcv(_ccxt_style_df(), "crypto", "BTC/USDT", "1d", "binance")
    last_ts = isolated_db.get_last_ts("crypto", "BTC/USDT", "1d")
    assert last_ts == int(pd.Timestamp("2024-01-03", tz="UTC").timestamp() * 1000)


def test_log_and_fill_prediction(isolated_db):
    created = pd.Timestamp("2024-01-01", tz="UTC")
    pred_id = isolated_db.log_prediction(
        asset_class="crypto", symbol="BTC/USDT", horizon_days=7,
        last_price=100.0, predicted_price=110.0, direction="bullish",
        expected_change_pct=10.0, model_mape_pct=2.5, created_at=created,
    )
    assert pred_id > 0

    pending = isolated_db.get_pending_predictions(as_of=pd.Timestamp("2024-01-09", tz="UTC"))
    assert len(pending) == 1
    assert pending.iloc[0]["target_date"] == "2024-01-08"

    isolated_db.fill_actual(pred_id, 108.0)
    pending_after = isolated_db.get_pending_predictions(as_of=pd.Timestamp("2024-01-09", tz="UTC"))
    assert pending_after.empty


def test_get_pending_predictions_excludes_future_target(isolated_db):
    isolated_db.log_prediction(
        asset_class="crypto", symbol="BTC/USDT", horizon_days=7,
        last_price=100.0, predicted_price=110.0, direction="bullish",
        expected_change_pct=10.0, model_mape_pct=2.5,
        created_at=pd.Timestamp("2024-01-01", tz="UTC"),
    )
    pending = isolated_db.get_pending_predictions(as_of=pd.Timestamp("2024-01-02", tz="UTC"))
    assert pending.empty  # target_date (2024-01-08) todavía no llegó


def test_predictions_kpis(isolated_db):
    created = pd.Timestamp("2024-01-01", tz="UTC")
    id1 = isolated_db.log_prediction(
        asset_class="crypto", symbol="BTC/USDT", horizon_days=7,
        last_price=100.0, predicted_price=110.0, direction="bullish",
        expected_change_pct=10.0, model_mape_pct=2.5, created_at=created,
    )
    id2 = isolated_db.log_prediction(
        asset_class="crypto", symbol="BTC/USDT", horizon_days=7,
        last_price=100.0, predicted_price=90.0, direction="bearish",
        expected_change_pct=-10.0, model_mape_pct=2.5, created_at=created,
    )
    isolated_db.fill_actual(id1, 108.0)  # subió -> acierta bullish, error = |110-108|/108
    isolated_db.fill_actual(id2, 108.0)  # subió -> falla bearish

    kpis = isolated_db.predictions_kpis(asset_class="crypto")
    assert len(kpis) == 1
    row = kpis.iloc[0]
    assert row["n_predictions"] == 2
    assert row["direction_accuracy_pct"] == 50.0
    assert row["avg_abs_pct_error"] == pytest.approx(
        ((abs(110 - 108) / 108 * 100) + (abs(90 - 108) / 108 * 100)) / 2, abs=0.01
    )


def test_get_predictions_returns_all_regardless_of_evaluation(isolated_db):
    created = pd.Timestamp("2024-01-01", tz="UTC")
    id1 = isolated_db.log_prediction(
        asset_class="crypto", symbol="BTC/USDT", horizon_days=7,
        last_price=100.0, predicted_price=110.0, direction="bullish",
        expected_change_pct=10.0, model_mape_pct=2.5, created_at=created,
    )
    isolated_db.log_prediction(
        asset_class="crypto", symbol="ETH/USDT", horizon_days=7,
        last_price=50.0, predicted_price=55.0, direction="bullish",
        expected_change_pct=10.0, model_mape_pct=2.5, created_at=created,
    )
    isolated_db.fill_actual(id1, 108.0)

    all_preds = isolated_db.get_predictions()
    assert len(all_preds) == 2

    btc_only = isolated_db.get_predictions(asset_class="crypto", symbol="BTC/USDT")
    assert len(btc_only) == 1
    assert btc_only.iloc[0]["actual_price"] == 108.0

    eth_only = isolated_db.get_predictions(symbol="ETH/USDT")
    assert len(eth_only) == 1
    assert pd.isna(eth_only.iloc[0]["actual_price"])


def test_predictions_kpis_empty_when_none_evaluated(isolated_db):
    isolated_db.log_prediction(
        asset_class="crypto", symbol="BTC/USDT", horizon_days=7,
        last_price=100.0, predicted_price=110.0, direction="bullish",
        expected_change_pct=10.0, model_mape_pct=2.5,
        created_at=pd.Timestamp("2024-01-01", tz="UTC"),
    )
    assert isolated_db.predictions_kpis().empty
