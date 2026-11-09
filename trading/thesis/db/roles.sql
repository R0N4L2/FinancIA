-- Roles del agente de tesis: que la confirmación humana no la pueda falsificar nadie que corra como tu usuario
-- (un script, cron o un agente de IA con terminal). Lo ejecutas TÚ, como superusuario:
--
--   sudo -u postgres psql -d trader_ia -v app_user=ronald < db/roles.sql   (con <: postgres no puede leer tu carpeta)
--   sudo -u postgres psql -c "\password thesis_human"      (eliges una contraseña; no la guardes en .env)
--
-- Después, los cambios de esquema también van como superusuario (el dueño ya no es tu usuario):
--   cat db/thesis.sql db/roles.sql | sudo -u postgres psql -d trader_ia -v app_user=ronald
--
-- Resultado:
--   thesis_owner (sin login)   dueño del esquema thesis: solo él puede alterar tablas o desactivar triggers
--   tu usuario (app_user)      el agente: lee, crea tesis, investigaciones, revisiones y cambia estados; NO puede
--                              escribir confirmaciones, ni auditoría, ni borrar, ni alterar el esquema
--   thesis_human (contraseña)  tú al aprobar: escribe confirmaciones y cambia el estado; nada más
\set ON_ERROR_STOP on

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'thesis_owner') THEN
        CREATE ROLE thesis_owner NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'thesis_human') THEN
        CREATE ROLE thesis_human LOGIN NOINHERIT;
    END IF;
END $$;
-- la sesión de aprobación nunca resuelve nombres en esquemas que controle tu usuario (public, "$user")
ALTER ROLE thesis_human SET search_path = pg_catalog, pg_temp;
CREATE SCHEMA IF NOT EXISTS thesis_human AUTHORIZATION thesis_owner;   -- ocupa el "$user" de thesis_human
REVOKE ALL ON SCHEMA thesis_human FROM PUBLIC;

-- El esquema, sus tablas (con sus secuencias e índices) y sus funciones pasan a thesis_owner
ALTER SCHEMA thesis OWNER TO thesis_owner;
DO $$ DECLARE r record; BEGIN
    FOR r IN SELECT c.oid::regclass AS rel, c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'thesis' AND c.relkind IN ('r', 'v') LOOP
        EXECUTE format('ALTER %s %s OWNER TO thesis_owner', CASE r.relkind WHEN 'v' THEN 'VIEW' ELSE 'TABLE' END, r.rel);
    END LOOP;
    FOR r IN SELECT p.oid::regprocedure AS fn FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
             WHERE n.nspname = 'thesis' LOOP
        EXECUTE format('ALTER FUNCTION %s OWNER TO thesis_owner', r.fn);
    END LOOP;
END $$;

-- Permisos desde cero
REVOKE ALL ON SCHEMA thesis FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA thesis FROM PUBLIC, :"app_user", thesis_human;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA thesis FROM PUBLIC, :"app_user", thesis_human;
GRANT USAGE ON SCHEMA thesis TO :"app_user", thesis_human;
GRANT SELECT ON ALL TABLES IN SCHEMA thesis TO :"app_user", thesis_human;

-- El agente: sin DELETE, sin TRUNCATE, sin confirmaciones, sin auditoría (la escribe el trigger) y sin poder
-- reescribir un dictamen del revisor (solo INSERT en reviews)
GRANT INSERT, UPDATE ON thesis.theses, thesis.research, thesis.paper_positions TO :"app_user";
GRANT INSERT ON thesis.reviews TO :"app_user";
GRANT USAGE ON SEQUENCE thesis.theses_id_seq, thesis.research_id_seq, thesis.reviews_id_seq,
                        thesis.paper_positions_id_seq TO :"app_user";

-- Tú al aprobar: confirmaciones y cambio de estado (el trigger impide tocar el contenido de la tesis)
GRANT INSERT ON thesis.confirmations TO thesis_human;
GRANT USAGE ON SEQUENCE thesis.confirmations_id_seq TO thesis_human;
GRANT UPDATE (status) ON thesis.theses TO thesis_human;
-- La sesión de aprobación no lee nada que sea de tu usuario (p. ej. market.ohlcv): una política o una vista ahí
-- ejecutaría código suyo con los permisos de thesis_human. El precio se calcula antes, en la conexión normal.
DO $$ BEGIN
    IF to_regnamespace('market') IS NOT NULL THEN
        EXECUTE 'REVOKE ALL ON SCHEMA market FROM thesis_human';
        EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA market FROM thesis_human';
    END IF;
END $$;

-- Comprobación: si algo no cuadra, el script falla en vez de dar una falsa sensación de seguridad
SELECT set_config('roles.app_user', :'app_user', false);
DO $$
DECLARE app text := current_setting('roles.app_user');
BEGIN
    IF pg_has_role(app, 'thesis_owner', 'MEMBER') THEN
        RAISE EXCEPTION '% es miembro de thesis_owner', app;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE n.nspname = 'thesis' AND c.relowner <> 'thesis_owner'::regrole)
       OR EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                  WHERE n.nspname = 'thesis' AND p.proowner <> 'thesis_owner'::regrole)
       OR pg_get_userbyid((SELECT nspowner FROM pg_namespace WHERE nspname = 'thesis')) <> 'thesis_owner' THEN
        RAISE EXCEPTION 'hay objetos de thesis que no son de thesis_owner';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
               WHERE n.nspname = 'thesis' AND p.proconfig IS NULL) THEN
        RAISE EXCEPTION 'hay funciones de thesis sin search_path fijo';
    END IF;
    IF has_table_privilege(app, 'thesis.confirmations', 'INSERT, UPDATE, DELETE')
       OR has_table_privilege(app, 'thesis.events', 'INSERT, UPDATE, DELETE')
       OR has_table_privilege(app, 'thesis.reviews', 'UPDATE, DELETE')
       OR has_table_privilege(app, 'thesis.theses', 'DELETE, TRUNCATE') THEN
        RAISE EXCEPTION '% conserva permisos que no debe tener', app;
    END IF;
    RAISE NOTICE 'OK: thesis protegido; % no puede confirmar por ti', app;
END $$;
