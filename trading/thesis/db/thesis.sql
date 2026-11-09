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

-- Fase 5: auditoría de cada cambio de estado (quién y por qué)
CREATE TABLE IF NOT EXISTS thesis.events (
    id           bigserial PRIMARY KEY,
    thesis_id    bigint NOT NULL REFERENCES thesis.theses(id),
    at           timestamptz NOT NULL DEFAULT now(),
    from_status  text NOT NULL,
    to_status    text NOT NULL,
    actor        text NOT NULL,                     -- guard | reviewer:<modelo> | humano:<usuario> | caducidad
    detail       jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS events_thesis_idx ON thesis.events (thesis_id, id);
ALTER TABLE thesis.reviews ADD COLUMN IF NOT EXISTS details jsonb NOT NULL DEFAULT '{}';

ALTER TABLE thesis.events ADD COLUMN IF NOT EXISTS db_role text NOT NULL DEFAULT current_user;   -- no se falsea
ALTER TABLE thesis.confirmations ADD COLUMN IF NOT EXISTS db_role text NOT NULL DEFAULT current_user;
-- "una revisión en curso": evita dos revisiones simultáneas (y repetir hasta obtener el veredicto deseado)
ALTER TABLE thesis.theses ADD COLUMN IF NOT EXISTS review_started_at timestamptz;
-- una sola tesis activa por par, también ante dos procesos a la vez
CREATE UNIQUE INDEX IF NOT EXISTS theses_one_active_per_symbol ON thesis.theses (symbol)
    WHERE status IN ('under_review', 'pending_confirmation', 'approved');

-- El ciclo de vida también lo impone la base de datos: solo se crean borradores, el contenido no cambia nunca, no se
-- salta ningún paso, no hay pending_confirmation sin un "approve" del revisor ni approved sin confirmación humana y
-- sin caducar. Quién puede escribir una confirmación lo deciden los permisos (db/roles.sql), no este código.
-- search_path fijo: sin él, quien llama podría redefinir operadores (<>, =) en public y burlar las comprobaciones
CREATE OR REPLACE FUNCTION thesis.check_transition() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'draft' THEN
            RAISE EXCEPTION 'una tesis solo puede crearse como borrador, no como %', NEW.status;
        END IF;
        IF NEW.expires_at > now() + interval '48 hours' THEN   -- el TTL máximo de config.py
            RAISE EXCEPTION 'una tesis no puede caducar a más de 48 h';
        END IF;
        NEW.created_at := now();
        NEW.review_started_at := NULL;
        RETURN NEW;
    END IF;
    -- todo es contenido congelado salvo el estado y la reserva de revisión (también columnas futuras)
    IF to_jsonb(NEW) - 'status' - 'review_started_at' IS DISTINCT FROM to_jsonb(OLD) - 'status' - 'review_started_at' THEN
        RAISE EXCEPTION 'el contenido de una tesis no se puede modificar: propón una nueva';
    END IF;
    IF NEW.status = OLD.status THEN
        RETURN NEW;
    END IF;
    IF (OLD.status, NEW.status) NOT IN (
        ('draft', 'guard_rejected'), ('draft', 'under_review'), ('draft', 'expired'),
        ('under_review', 'review_rejected'), ('under_review', 'pending_confirmation'), ('under_review', 'expired'),
        ('pending_confirmation', 'approved'), ('pending_confirmation', 'rejected'),
        ('pending_confirmation', 'expired'), ('approved', 'executed'), ('approved', 'expired')) THEN
        RAISE EXCEPTION 'transición no permitida: % -> %', OLD.status, NEW.status;
    END IF;
    IF NEW.status = 'pending_confirmation' AND NOT EXISTS (
        SELECT 1 FROM thesis.reviews r WHERE r.thesis_id = NEW.id AND r.verdict = 'approve') THEN
        RAISE EXCEPTION 'pending_confirmation exige un approve del revisor independiente';
    END IF;
    IF NEW.status = 'approved' THEN
        IF NOT EXISTS (SELECT 1 FROM thesis.confirmations c WHERE c.thesis_id = NEW.id AND c.decision = 'approve') THEN
            RAISE EXCEPTION 'aprobar exige una confirmación humana';
        END IF;
        IF NEW.expires_at <= now() THEN
            RAISE EXCEPTION 'la tesis ha caducado: no se puede aprobar';
        END IF;
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS theses_lifecycle ON thesis.theses;
CREATE TRIGGER theses_lifecycle BEFORE INSERT OR UPDATE ON thesis.theses
    FOR EACH ROW EXECUTE FUNCTION thesis.check_transition();

-- Auditoría escrita por la base de datos, no por la aplicación: todo cambio de estado deja rastro, incluso un
-- UPDATE hecho a mano. SECURITY DEFINER: nadie más necesita (ni tiene, con db/roles.sql) permiso para escribir aquí.
CREATE OR REPLACE FUNCTION thesis.audit_transition() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF TG_RELID <> 'thesis.theses'::regclass THEN   -- no reutilizable desde otra tabla para falsear eventos
        RAISE EXCEPTION 'audit_transition solo audita thesis.theses';
    END IF;
    INSERT INTO thesis.events (thesis_id, from_status, to_status, actor, detail, db_role)
    VALUES (NEW.id, OLD.status, NEW.status,
            coalesce(nullif(current_setting('app.thesis_actor', true), ''), 'desconocido'),
            coalesce(nullif(current_setting('app.thesis_detail', true), '')::jsonb, '{}'::jsonb),
            session_user);
    RETURN NULL;
END $$;
DROP TRIGGER IF EXISTS theses_audit ON thesis.theses;
CREATE TRIGGER theses_audit AFTER UPDATE OF status ON thesis.theses
    FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status) EXECUTE FUNCTION thesis.audit_transition();
REVOKE EXECUTE ON FUNCTION thesis.audit_transition() FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION thesis.check_transition() FROM PUBLIC;

-- Solo una tesis aprobada (por ti) puede abrir una posición paper (fase 6)
CREATE OR REPLACE FUNCTION thesis.check_position() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM thesis.theses t WHERE t.id = NEW.thesis_id AND t.status = 'approved') THEN
        RAISE EXCEPTION 'solo una tesis aprobada puede abrir una posición paper';
    END IF;
    RETURN NEW;
END $$;
REVOKE EXECUTE ON FUNCTION thesis.check_position() FROM PUBLIC;
DROP TRIGGER IF EXISTS paper_positions_need_approval ON thesis.paper_positions;
CREATE TRIGGER paper_positions_need_approval BEFORE INSERT ON thesis.paper_positions
    FOR EACH ROW EXECUTE FUNCTION thesis.check_position();
