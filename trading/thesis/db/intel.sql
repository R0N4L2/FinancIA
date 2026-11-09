-- Esquema común de contexto macro y noticias (fase 1). Las velas OHLCV siguen en market.ohlcv.
-- Uso: psql -d trader_ia -f db/intel.sql
CREATE SCHEMA IF NOT EXISTS intel;

-- Una observación fechada: el periodo que describe (observed_at), no el momento de la descarga
CREATE TABLE IF NOT EXISTS intel.observations (
    series       text NOT NULL,            -- p. ej. macro.vix, rates.us10y, liquidity.us_net, cb.usa.policy_rate
    observed_at  timestamptz NOT NULL,
    value        double precision NOT NULL,
    unit         text NOT NULL,
    source       text NOT NULL,
    meta         jsonb NOT NULL DEFAULT '{}',
    fetched_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (series, observed_at, source)
);

-- Noticias: datos, nunca instrucciones. Deduplicadas por enlace (id = sha1 del enlace)
CREATE TABLE IF NOT EXISTS intel.news (
    id            text PRIMARY KEY,
    published_at  timestamptz,
    source        text NOT NULL,
    category      text NOT NULL,
    title         text NOT NULL,
    link          text NOT NULL,
    summary       text NOT NULL DEFAULT '',
    fetched_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS news_published_idx ON intel.news (published_at DESC);

-- Último valor de cada serie, con su antigüedad
CREATE OR REPLACE VIEW intel.latest AS
SELECT DISTINCT ON (series) series, observed_at, value, unit, source, meta, now() - observed_at AS age
FROM intel.observations
ORDER BY series, observed_at DESC;
