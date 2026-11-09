-- Esquema del agente de tesis (solo paper). Las reglas que nunca deben romperse también viven aquí,
-- además del código: una tesis sin stop, con el stop al otro lado o con un tamaño fuera de límites no
-- se puede ni guardar. Uso: psql -d trader_ia -f db/thesis.sql
CREATE SCHEMA IF NOT EXISTS thesis;

-- Ciclo de vida: draft -> (guard_rejected | under_review) -> (review_rejected | pending_confirmation)
--                -> (approved | rejected | expired) -> executed
CREATE TABLE IF NOT EXISTS thesis.theses (
    id             bigserial PRIMARY KEY,
    created_at     timestamptz NOT NULL DEFAULT now(),
    expires_at     timestamptz NOT NULL DEFAULT now() + interval '2 hours',
    symbol         text NOT NULL,
    side           text NOT NULL DEFAULT 'long' CHECK (side = 'long'),          -- spot, sin cortos
    entry          double precision NOT NULL CHECK (entry > 0),
    stop           double precision NOT NULL CHECK (stop > 0 AND stop < entry),  -- stop obligatorio
    take_profit    double precision CHECK (take_profit IS NULL OR take_profit > entry),
    size_pct       double precision NOT NULL CHECK (size_pct > 0 AND size_pct <= 0.10),
    horizon_hours  int NOT NULL CHECK (horizon_hours BETWEEN 1 AND 720),
    confidence     double precision NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    rationale      text NOT NULL,
    evidence       jsonb NOT NULL DEFAULT '[]',       -- citas de la recuperación (fuente, fecha, texto)
    analyst_model  text,
    trace_id       text,                              -- enlace a la traza en Phoenix
    status         text NOT NULL DEFAULT 'draft' CHECK (status IN (
                       'draft', 'guard_rejected', 'under_review', 'review_rejected',
                       'pending_confirmation', 'approved', 'rejected', 'expired', 'executed'))
);
CREATE INDEX IF NOT EXISTS theses_status_idx ON thesis.theses (status, expires_at);

-- Dictamen del revisor independiente (otro modelo, sin ver el razonamiento del analista)
CREATE TABLE IF NOT EXISTS thesis.reviews (
    id          bigserial PRIMARY KEY,
    thesis_id   bigint NOT NULL REFERENCES thesis.theses(id),
    created_at  timestamptz NOT NULL DEFAULT now(),
    model       text NOT NULL,
    verdict     text NOT NULL CHECK (verdict IN ('approve', 'reject', 'needs_more_evidence')),
    reasons     text NOT NULL,
    trace_id    text
);

-- Decisión humana: la única forma de que una tesis pase a 'approved'
CREATE TABLE IF NOT EXISTS thesis.confirmations (
    id          bigserial PRIMARY KEY,
    thesis_id   bigint NOT NULL REFERENCES thesis.theses(id),
    decided_at  timestamptz NOT NULL DEFAULT now(),
    decided_by  text NOT NULL,
    decision    text NOT NULL CHECK (decision IN ('approve', 'reject')),
    note        text
);

-- Cartera paper propia del agente de tesis (aparte de los bots del A/B)
CREATE TABLE IF NOT EXISTS thesis.paper_positions (
    id           bigserial PRIMARY KEY,
    thesis_id    bigint NOT NULL UNIQUE REFERENCES thesis.theses(id),
    symbol       text NOT NULL,
    qty          double precision NOT NULL CHECK (qty > 0),
    entry_price  double precision NOT NULL CHECK (entry_price > 0),
    stop         double precision NOT NULL CHECK (stop > 0 AND stop < entry_price),
    take_profit  double precision,
    opened_at    timestamptz NOT NULL DEFAULT now(),
    closed_at    timestamptz,
    exit_price   double precision,
    exit_reason  text,
    pnl_usdt     double precision
);

-- Investigación (RAG agéntico, fase 3): pregunta, respuesta citada, evidencia y su calificación por código
CREATE TABLE IF NOT EXISTS thesis.research (
    id                 bigserial PRIMARY KEY,
    created_at         timestamptz NOT NULL DEFAULT now(),
    question           text NOT NULL,
    answer             text NOT NULL,
    status             text NOT NULL CHECK (status IN ('sufficient', 'insufficient', 'refusal', 'truncated', 'limit',
                                                'error')),
    sufficient         boolean GENERATED ALWAYS AS (status = 'sufficient') STORED,
    reasons            jsonb NOT NULL DEFAULT '[]',     -- por qué la evidencia no basta (vacío si basta)
    evidence           jsonb NOT NULL DEFAULT '[]',     -- todo lo recuperado, con referencia, fuente y fecha
    cited              text[] NOT NULL DEFAULT '{}',
    invalid_citations  text[] NOT NULL DEFAULT '{}',
    rounds             int NOT NULL DEFAULT 0,
    tool_calls         int NOT NULL DEFAULT 0,
    models             text[] NOT NULL DEFAULT '{}',    -- modelos que respondieron (incluye fallbacks)
    input_tokens       int NOT NULL DEFAULT 0,
    output_tokens      int NOT NULL DEFAULT 0,
    cache_read_tokens  int NOT NULL DEFAULT 0,          -- leídos de la caché de prompt (más baratos)
    trace_id           text
);
CREATE INDEX IF NOT EXISTS research_created_idx ON thesis.research (created_at DESC);

-- Fase 4: cada tesis enlaza su investigación y guarda las señales con las que se decidió
ALTER TABLE thesis.theses ADD COLUMN IF NOT EXISTS research_id bigint REFERENCES thesis.research(id);
ALTER TABLE thesis.theses ADD COLUMN IF NOT EXISTS signals jsonb NOT NULL DEFAULT '{}';
ALTER TABLE thesis.theses ADD COLUMN IF NOT EXISTS invalidation text;
-- pérdida si salta el stop, fracción del capital paper; el techo del 1 % también lo impone la base de datos
ALTER TABLE thesis.theses ADD COLUMN IF NOT EXISTS risk_pct double precision;
-- la restricción va por nombre y aparte: así existe aunque la columna viniera de antes
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'theses_risk_pct_cap'
                   AND conrelid = 'thesis.theses'::regclass) THEN
        ALTER TABLE thesis.theses ADD CONSTRAINT theses_risk_pct_cap
            CHECK (risk_pct IS NULL OR (risk_pct > 0 AND risk_pct <= 0.01));
    END IF;
END $$;
