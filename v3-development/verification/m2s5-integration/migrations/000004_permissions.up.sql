-- M2.1 S2 migration 000004 UP: role model, least privilege and controlled write boundary.
-- Preconditions: S1 versions 1-3 already applied (schema m2 + 8 tables + 3 functions).
-- Production-style permission model (plan 3.2 / 3.3): m2_app2 has NO direct DML on
-- any business table; it reaches writes ONLY through the 3 controlled functions,
-- which are SECURITY DEFINER with a fixed search_path and a controlled owner.
-- audit_log is administrator-only (no SELECT for app/outsider/PUBLIC).
--
-- Ownership proof (plan: all role/grant changes need reversible evidence):
--   a private ledger public.m2s2_owned_objects is CREATED here (never IF NOT EXISTS);
--   version 0 binds the ledger table's own OID + nonce to its comment;
--   versions 1/2 bind each created role's name + nonce to COMMENT ON ROLE.
-- Any pre-existing role or ledger table makes UP fail closed (no adoption).
DO $s2_up$
DECLARE
    v_ledger_nonce text;
    v_app_nonce text;
    v_evil_nonce text;
    v_fn_count integer;
BEGIN
    -- Guard 0: S1 baseline must be present.
    IF to_regnamespace('m2') IS NULL THEN
        RAISE EXCEPTION 'H-S2-000004: schema m2 missing; S1 must be applied first';
    END IF;
    SELECT count(*) INTO v_fn_count
      FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE n.nspname = 'm2'
       AND p.proname IN ('write_task_event','create_task_tx','orphan_cleanup_decision');
    IF v_fn_count <> 3 THEN
        RAISE EXCEPTION 'H-S2-000004: expected 3 controlled functions, found %; fail closed', v_fn_count;
    END IF;

    -- Guard 1: roles must not pre-exist (no adoption of foreign cluster objects).
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname IN ('m2_app2','m2_evil2')) THEN
        RAISE EXCEPTION 'H-S2-000004: pre-existing m2_app2/m2_evil2 role detected; fail closed, no adoption';
    END IF;

    -- Guard 2: S2 ledger table must not pre-exist.
    IF to_regclass('public.m2s2_owned_objects') IS NOT NULL THEN
        RAISE EXCEPTION 'H-S2-000004: pre-existing public.m2s2_owned_objects detected; fail closed, no adoption';
    END IF;

    -- Create S2-owned ledger (same proven pattern as S1 R4).
    CREATE TABLE public.m2s2_owned_objects (
        version integer PRIMARY KEY,
        object_kind text NOT NULL,
        object_identity text NOT NULL,
        marker text,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    v_ledger_nonce := md5(clock_timestamp()::text || txid_current()::text || random()::text);
    EXECUTE format('COMMENT ON TABLE public.m2s2_owned_objects IS %L',
                   'm2-s2-ledger-owned:000004:' || v_ledger_nonce);
    INSERT INTO public.m2s2_owned_objects (version, object_kind, object_identity, marker)
    VALUES (0, 'ledger', 'public.m2s2_owned_objects'::regclass::oid::text, v_ledger_nonce);

    -- Create roles: login only for the local test cluster; no super/createdb/createrole.
    CREATE ROLE m2_app2 LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
    CREATE ROLE m2_evil2 LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
    v_app_nonce := md5(clock_timestamp()::text || txid_current()::text || random()::text || 'app');
    v_evil_nonce := md5(clock_timestamp()::text || txid_current()::text || random()::text || 'evil');
    EXECUTE format('COMMENT ON ROLE m2_app2 IS %L', 'm2-s2-role-owned:000004:' || v_app_nonce);
    EXECUTE format('COMMENT ON ROLE m2_evil2 IS %L', 'm2-s2-role-owned:000004:' || v_evil_nonce);
    INSERT INTO public.m2s2_owned_objects (version, object_kind, object_identity, marker)
    VALUES (1, 'role', 'm2_app2', v_app_nonce),
           (2, 'role', 'm2_evil2', v_evil_nonce);

    -- Controlled owner: functions are already owned by m2_admin (S1 executor).
    ALTER FUNCTION m2.write_task_event(text, uuid, text, text, text, text, jsonb, text, integer) OWNER TO m2_admin;
    ALTER FUNCTION m2.create_task_tx(uuid, text, text, text, text) OWNER TO m2_admin;
    ALTER FUNCTION m2.orphan_cleanup_decision(text) OWNER TO m2_admin;

    -- Four-fold SECURITY DEFINER protection (plan 3.2): fixed search_path first.
    -- NOTE: these ALTERs change prosecdef/proconfig/proowner only; prosrc is untouched,
    -- so the S1 function-body PARITY baseline (md5(prosrc)) remains identical.
    ALTER FUNCTION m2.write_task_event(text, uuid, text, text, text, text, jsonb, text, integer)
        SECURITY DEFINER SET search_path = pg_catalog, m2;
    ALTER FUNCTION m2.create_task_tx(uuid, text, text, text, text)
        SECURITY DEFINER SET search_path = pg_catalog, m2;
    ALTER FUNCTION m2.orphan_cleanup_decision(text)
        SECURITY DEFINER SET search_path = pg_catalog, m2;

    -- Revoke PUBLIC defaults first (no implicit grants to future objects).
    REVOKE ALL ON ALL TABLES IN SCHEMA m2 FROM PUBLIC;
    REVOKE ALL ON ALL FUNCTIONS IN SCHEMA m2 FROM PUBLIC;
    REVOKE ALL ON ALL SEQUENCES IN SCHEMA m2 FROM PUBLIC;
    ALTER DEFAULT PRIVILEGES FOR ROLE m2_admin IN SCHEMA m2 REVOKE ALL ON TABLES FROM PUBLIC;
    ALTER DEFAULT PRIVILEGES FOR ROLE m2_admin IN SCHEMA m2 REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
    ALTER DEFAULT PRIVILEGES FOR ROLE m2_admin IN SCHEMA m2 REVOKE ALL ON TABLES FROM m2_app2;
    ALTER DEFAULT PRIVILEGES FOR ROLE m2_admin IN SCHEMA m2 REVOKE EXECUTE ON FUNCTIONS FROM m2_app2;

    -- Explicit per-role baseline: nobody but admin gets table access.
    REVOKE ALL ON ALL TABLES IN SCHEMA m2 FROM m2_app2, m2_evil2;
    REVOKE ALL ON ALL FUNCTIONS IN SCHEMA m2 FROM m2_app2, m2_evil2;
    REVOKE ALL ON SCHEMA m2 FROM PUBLIC, m2_app2, m2_evil2;

    -- Precise grants: app may reach schema and EXECUTE the 3 controlled functions ONLY.
    -- No table DML is granted anywhere -- writes flow through SECURITY DEFINER functions.
    GRANT USAGE ON SCHEMA m2 TO m2_app2;
    GRANT EXECUTE ON FUNCTION m2.write_task_event(text, uuid, text, text, text, text, jsonb, text, integer) TO m2_app2;
    GRANT EXECUTE ON FUNCTION m2.create_task_tx(uuid, text, text, text, text) TO m2_app2;
    GRANT EXECUTE ON FUNCTION m2.orphan_cleanup_decision(text) TO m2_app2;
    -- audit_log: administrator only. (No GRANT to m2_app2/m2_evil2/PUBLIC above.)

    RAISE NOTICE '000004 UP: roles created with ownership proof; SECURITY DEFINER + fixed search_path applied; PUBLIC EXECUTE revoked; app has function-EXECUTE only; audit_log isolated';
END
$s2_up$;
