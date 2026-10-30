-- Base de datos central de trader-ia.
-- market:    histórico de precios y contexto de mercado (para predecir y reentrenar)
-- model:     registro de modelos, predicciones y decisiones de la IA (para medir si aciertan)
-- risk:      VaR, CVaR, volatilidad, correlaciones, beta y drawdown, calculados en SQL
-- portfolio: pesos de cartera y riesgo de la cartera completa
-- bot_baseline / bot_ai: tablas propias de Freqtrade para cada bot del A/B

CREATE SCHEMA IF NOT EXISTS market;
CREATE SCHEMA IF NOT EXISTS model;
CREATE SCHEMA IF NOT EXISTS risk;
CREATE SCHEMA IF NOT EXISTS portfolio;
CREATE SCHEMA IF NOT EXISTS bot_baseline;
CREATE SCHEMA IF NOT EXISTS bot_ai;

-- ───────────────────────────── market ─────────────────────────────

CREATE TABLE IF NOT EXISTS market.ohlcv (
    symbol    text        NOT NULL,
    timeframe text        NOT NULL,
    ts        timestamptz NOT NULL,
    open      double precision NOT NULL,
    high      double precision NOT NULL,
    low       double precision NOT NULL,
    close     double precision NOT NULL,
    volume    double precision NOT NULL,
    PRIMARY KEY (symbol, timeframe, ts)
);
CREATE INDEX IF NOT EXISTS ohlcv_ts_brin ON market.ohlcv USING brin (ts);

CREATE TABLE IF NOT EXISTS market.funding_rates (
    symbol text NOT NULL, ts timestamptz NOT NULL, rate double precision NOT NULL,
    PRIMARY KEY (symbol, ts)
);

CREATE TABLE IF NOT EXISTS market.fear_greed (
    ts date PRIMARY KEY, value int NOT NULL, label text NOT NULL
);

-- Retornos logarítmicos por vela: base de casi todos los cálculos de riesgo
CREATE OR REPLACE VIEW market.returns AS
SELECT symbol, timeframe, ts, close,
       ln(close / lag(close) OVER w) AS log_ret
FROM market.ohlcv
WINDOW w AS (PARTITION BY symbol, timeframe ORDER BY ts);

-- ───────────────────────────── model ──────────────────────────────

-- Cada entrenamiento o reentrenamiento queda registrado con su periodo y sus métricas
CREATE TABLE IF NOT EXISTS model.runs (
    run_id      bigserial PRIMARY KEY,
    model_name  text NOT NULL,
    version     text NOT NULL,
    trained_at  timestamptz NOT NULL DEFAULT now(),
    train_start timestamptz,
    train_end   timestamptz,
    params      jsonb,
    metrics     jsonb
);

-- Predicciones de los modelos (LightGBM, GARCH, ...) para compararlas luego con lo que pasó
CREATE TABLE IF NOT EXISTS model.predictions (
    run_id           bigint REFERENCES model.runs,
    model_name       text        NOT NULL,
    symbol           text        NOT NULL,
    timeframe        text        NOT NULL,
    ts               timestamptz NOT NULL,   -- vela sobre la que se predice
    horizon          int         NOT NULL,   -- nº de velas hacia delante
    predicted_return double precision,
    prob_up          double precision,
    created_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (model_name, symbol, timeframe, ts, horizon)
);

-- Precisión real de cada predicción, cruzando con el precio que llegó después
CREATE OR REPLACE VIEW model.prediction_accuracy AS
SELECT p.model_name, p.symbol, p.timeframe, p.ts, p.horizon, p.predicted_return, p.prob_up,
       ln(f.close / o.close) AS realized_return,
       sign(p.predicted_return) = sign(ln(f.close / o.close)) AS direction_hit
FROM model.predictions p
JOIN market.ohlcv o ON o.symbol = p.symbol AND o.timeframe = p.timeframe AND o.ts = p.ts
JOIN LATERAL (
    SELECT close FROM market.ohlcv f
    WHERE f.symbol = p.symbol AND f.timeframe = p.timeframe AND f.ts > p.ts
    ORDER BY f.ts OFFSET p.horizon - 1 LIMIT 1
) f ON true;

-- Previsiones de volatilidad (GARCH) calculadas en Python
CREATE TABLE IF NOT EXISTS model.volatility_forecasts (
    model_name text NOT NULL, symbol text NOT NULL, ts timestamptz NOT NULL,
    sigma_daily double precision NOT NULL,
    PRIMARY KEY (model_name, symbol, ts)
);

-- Cada decisión del filtro de IA antes de una compra: base del A/B y de la comparativa de modelos
CREATE TABLE IF NOT EXISTS model.ai_decisions (
    id          bigserial PRIMARY KEY,
    ts          timestamptz NOT NULL DEFAULT now(),
    bot         text NOT NULL,
    symbol      text NOT NULL,
    model_name  text NOT NULL,
    allowed     boolean NOT NULL,
    confidence  double precision,
    latency_ms  int,
    ram_mb      int,
    reason      text,           -- incluye 'timeout' o 'error': en esos casos no se compra
    trade_id    int
);

-- Veredictos del comité de agentes de Claude (capa lenta, cada 4h)
CREATE TABLE IF NOT EXISTS model.committee_views (
    ts           timestamptz NOT NULL DEFAULT now(),
    symbol       text NOT NULL,
    action       text NOT NULL,
    confidence   double precision,
    regime       text,
    rationale    text,
    source       text NOT NULL DEFAULT 'claude',   -- 'claude' o el modelo local (p. ej. 'airllm:Qwen3-8B')
    PRIMARY KEY (ts, symbol, source)
);

-- ───────────────────────────── risk ───────────────────────────────

-- Retornos diarios de los últimos N días
CREATE OR REPLACE FUNCTION risk.daily_returns(p_days int DEFAULT 365)
RETURNS TABLE (symbol text, ts timestamptz, log_ret double precision)
LANGUAGE sql STABLE AS $$
    SELECT r.symbol, r.ts, r.log_ret
    FROM market.returns r
    WHERE r.timeframe = '1d' AND r.log_ret IS NOT NULL
      AND r.ts >= now() - make_interval(days => p_days)
$$;

-- VaR y CVaR por activo (pérdida a 1 día, en % positivo), histórico y paramétrico
CREATE OR REPLACE FUNCTION risk.var_report(p_days int DEFAULT 365)
RETURNS TABLE (symbol text, n int, vol_daily double precision, vol_annual double precision,
               var95_hist double precision, var99_hist double precision,
               cvar95_hist double precision, cvar99_hist double precision,
               var95_param double precision, var99_param double precision)
LANGUAGE sql STABLE AS $$
    WITH r AS (SELECT * FROM risk.daily_returns(p_days)),
    q AS (
        SELECT symbol,
               count(*)::int AS n, avg(log_ret) AS mu, stddev_samp(log_ret) AS sd,
               percentile_cont(0.05) WITHIN GROUP (ORDER BY log_ret) AS q05,
               percentile_cont(0.01) WITHIN GROUP (ORDER BY log_ret) AS q01
        FROM r GROUP BY symbol
    )
    SELECT q.symbol, q.n, q.sd, q.sd * sqrt(365),
           -q.q05, -q.q01,
           -(SELECT avg(log_ret) FROM r WHERE r.symbol = q.symbol AND r.log_ret <= q.q05),
           -(SELECT avg(log_ret) FROM r WHERE r.symbol = q.symbol AND r.log_ret <= q.q01),
           -(q.mu - 1.6448536 * q.sd), -(q.mu - 2.3263479 * q.sd)
    FROM q
$$;

-- Volatilidad móvil de 30 días y drawdown desde máximos
CREATE OR REPLACE VIEW risk.rolling_daily AS
SELECT symbol, ts, close, log_ret,
       stddev_samp(log_ret) OVER (PARTITION BY symbol ORDER BY ts ROWS 29 PRECEDING) * sqrt(365) AS vol30_annual,
       close / max(close) OVER (PARTITION BY symbol ORDER BY ts) - 1 AS drawdown
FROM market.returns WHERE timeframe = '1d';

-- Correlación entre pares y beta frente a BTC
CREATE OR REPLACE FUNCTION risk.correlations(p_days int DEFAULT 90)
RETURNS TABLE (symbol_a text, symbol_b text, corr double precision, beta_a_on_b double precision)
LANGUAGE sql STABLE AS $$
    WITH r AS (SELECT * FROM risk.daily_returns(p_days))
    SELECT a.symbol, b.symbol, corr(a.log_ret, b.log_ret), regr_slope(a.log_ret, b.log_ret)
    FROM r a JOIN r b ON a.ts = b.ts AND a.symbol < b.symbol
    GROUP BY a.symbol, b.symbol
$$;

-- Monte Carlo VaR (simulado en Python, guardado aquí)
CREATE TABLE IF NOT EXISTS risk.mc_var (
    ts timestamptz NOT NULL DEFAULT now(), scope text NOT NULL,   -- símbolo o 'portfolio:<método>'
    horizon_days int NOT NULL, simulations int NOT NULL,
    var95 double precision, var99 double precision, cvar95 double precision,
    PRIMARY KEY (ts, scope, horizon_days)
);

-- ─────────────────────────── portfolio ────────────────────────────

-- Pesos objetivo por método (HRP, mínima varianza... calculados en Python)
CREATE TABLE IF NOT EXISTS portfolio.target_weights (
    ts timestamptz NOT NULL DEFAULT now(), method text NOT NULL, symbol text NOT NULL,
    weight double precision NOT NULL,
    PRIMARY KEY (ts, method, symbol)
);

-- Pesos por inverso de la volatilidad, directamente en SQL
CREATE OR REPLACE FUNCTION portfolio.inverse_vol_weights(p_days int DEFAULT 90)
RETURNS TABLE (symbol text, vol_daily double precision, weight double precision)
LANGUAGE sql STABLE AS $$
    WITH v AS (SELECT symbol, stddev_samp(log_ret) AS sd FROM risk.daily_returns(p_days) GROUP BY symbol)
    SELECT symbol, sd, (1 / sd) / sum(1 / sd) OVER () FROM v
$$;

-- VaR histórico de la cartera completa con unos pesos dados (tiene en cuenta la correlación)
CREATE OR REPLACE FUNCTION portfolio.var_hist(p_method text, p_days int DEFAULT 365)
RETURNS TABLE (method text, days int, var95 double precision, var99 double precision, cvar95 double precision)
LANGUAGE sql STABLE AS $$
    WITH w AS (
        SELECT symbol, weight FROM portfolio.target_weights
        WHERE method = p_method AND ts = (SELECT max(ts) FROM portfolio.target_weights WHERE method = p_method)
        UNION ALL
        SELECT symbol, weight FROM portfolio.inverse_vol_weights(90) WHERE p_method = 'inverse_vol'
    ),
    pr AS (
        SELECT r.ts, sum(w.weight * (exp(r.log_ret) - 1)) AS ret
        FROM risk.daily_returns(p_days) r JOIN w USING (symbol)
        GROUP BY r.ts
    ),
    q AS (
        SELECT percentile_cont(0.05) WITHIN GROUP (ORDER BY ret) AS q05,
               percentile_cont(0.01) WITHIN GROUP (ORDER BY ret) AS q01 FROM pr
    )
    SELECT p_method, p_days, -q.q05, -q.q01, -(SELECT avg(ret) FROM pr WHERE ret <= q.q05) FROM q
$$;

-- ─────────────────────── integración con FinancIA ───────────────────────
-- FinancIA guarda su histórico diario de hasta 10 años en el esquema `financia` de esta misma base.
-- Copia las velas diarias de cripto que falten en market.ohlcv (nunca pisa las de Freqtrade).
CREATE OR REPLACE FUNCTION market.import_financia_history(p_symbols text[])
RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE inserted bigint;
BEGIN
    IF to_regclass('financia.ohlcv') IS NULL THEN
        RETURN 0;
    END IF;
    INSERT INTO market.ohlcv (symbol, timeframe, ts, open, high, low, close, volume)
    SELECT symbol, '1d', to_timestamp(ts / 1000.0), open, high, low, close, volume
    FROM financia.ohlcv
    WHERE asset_class = 'crypto' AND timeframe = '1d' AND symbol = ANY(p_symbols)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS inserted = ROW_COUNT;
    RETURN inserted;
END $$;

-- ─────────────────── memoria de casos parecidos (pgvector) ───────────────────
-- Requiere la extensión vector (la activa un superusuario una vez:
--   sudo -u postgres psql -d trader_ia -c "CREATE EXTENSION IF NOT EXISTS vector")
CREATE SCHEMA IF NOT EXISTS memory;

-- Cada vela de 1h: sus 10 variables estandarizadas y el rendimiento de las 24h siguientes
CREATE TABLE IF NOT EXISTS memory.cases (
    symbol  text NOT NULL,
    ts      timestamptz NOT NULL,
    emb     vector(10) NOT NULL,
    fwd_ret double precision,          -- NULL mientras no han pasado 24h
    PRIMARY KEY (symbol, ts)
);

-- Media y desviación usadas para estandarizar (las mismas para los casos y para cada señal nueva)
CREATE TABLE IF NOT EXISTS memory.scaler (
    ts   timestamptz NOT NULL DEFAULT now() PRIMARY KEY,
    mean jsonb NOT NULL,
    std  jsonb NOT NULL
);
