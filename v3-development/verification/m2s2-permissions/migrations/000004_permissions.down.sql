-- M2.1 S2 migration 000004 DOWN: fully reversible rollback of role/grant changes.
-- Proof-first (same discipline as S1 R4): verify the ledger table's own creation
-- proof and both role proofs BEFORE dropping any role. A tampered/missing proof
-- fails closed and retains objects. Only objects this version created are removed.
-- Function bodies (prosrc) are never rewritten: security attributes are reset to
-- the S1 baseline (SECURITY INVOKER, no forced search_path), owner unchanged.
DO $s2_down$
DECLARE
    v_version integer;
    v_dirty boolean;
    v_ledger_proof integer;
    v_app_proof integer;
    v_evil_proof integer;
BEGIN
    -- Guard: golang-migrate executes DOWN with version = N-1 and dirty = true.
    SELECT version, dirty INTO v_version, v_dirty FROM schema_migrations;
    IF v_version <> 3 OR v_dirty IS NOT TRUE THEN
        RAISE EXCEPTION 'H-S2-000004: DOWN refused - expected rollback guard (version=3 dirty=true), got version=% dirty=%', v_version, v_dirty;
    END IF;

    IF to_regclass('public.m2s2_owned_objects') IS NULL THEN
        RAISE NOTICE '000004 DOWN: SKIP - no S2 ledger table; foreign objects retained';
        RETURN;
    END IF;

    -- STEP 1: prove the ledger table itself before trusting any record in it.
    SELECT count(*) INTO v_ledger_proof
      FROM public.m2s2_owned_objects l
     WHERE l.version = 0
       AND l.object_kind = 'ledger'
       AND l.object_identity = 'public.m2s2_owned_objects'::regclass::oid::text
       AND ('m2-s2-ledger-owned:000004:' || l.marker) = obj_description('public.m2s2_owned_objects'::regclass, 'pg_class');
    IF v_ledger_proof <> 1 THEN
        RAISE EXCEPTION 'H-S2-000004: ledger creation proof missing or tampered (proof=%); fail closed - roles and grants retained', v_ledger_proof;
    END IF;

    -- STEP 2: prove both roles were created by this version (comment <-> ledger nonce).
    -- Roles are shared catalog objects: their COMMENT is read via shobj_description
    -- on pg_authid (obj_description(...,'pg_roles') returns NULL and must NOT be used).
    SELECT count(*) INTO v_app_proof
      FROM public.m2s2_owned_objects l
     WHERE l.version = 1 AND l.object_kind = 'role' AND l.object_identity = 'm2_app2'
       AND ('m2-s2-role-owned:000004:' || l.marker) = shobj_description('m2_app2'::regrole, 'pg_authid');
    SELECT count(*) INTO v_evil_proof
      FROM public.m2s2_owned_objects l
     WHERE l.version = 2 AND l.object_kind = 'role' AND l.object_identity = 'm2_evil2'
       AND ('m2-s2-role-owned:000004:' || l.marker) = shobj_description('m2_evil2'::regrole, 'pg_authid');
    IF v_app_proof <> 1 OR v_evil_proof <> 1 THEN
        RAISE EXCEPTION 'H-S2-000004: role proof mismatch (app=%, evil=%); fail closed - roles and grants retained', v_app_proof, v_evil_proof;
    END IF;

    -- STEP 3: revert function security attributes to the S1 baseline. prosrc untouched.
    ALTER FUNCTION m2.write_task_event(text, uuid, text, text, text, text, jsonb, text, integer)
        SECURITY INVOKER RESET search_path;
    ALTER FUNCTION m2.create_task_tx(uuid, text, text, text, text)
        SECURITY INVOKER RESET search_path;
    ALTER FUNCTION m2.orphan_cleanup_decision(text)
        SECURITY INVOKER RESET search_path;

    -- STEP 4: revoke precise grants and restore S1 default privilege state.
    REVOKE EXECUTE ON FUNCTION m2.write_task_event(text, uuid, text, text, text, text, jsonb, text, integer) FROM m2_app2;
    REVOKE EXECUTE ON FUNCTION m2.create_task_tx(uuid, text, text, text, text) FROM m2_app2;
    REVOKE EXECUTE ON FUNCTION m2.orphan_cleanup_decision(text) FROM m2_app2;
    REVOKE USAGE ON SCHEMA m2 FROM m2_app2;
    REVOKE ALL ON ALL TABLES IN SCHEMA m2 FROM m2_app2, m2_evil2;
    REVOKE ALL ON ALL FUNCTIONS IN SCHEMA m2 FROM m2_app2, m2_evil2;

    ALTER DEFAULT PRIVILEGES FOR ROLE m2_admin IN SCHEMA m2 REVOKE ALL ON TABLES FROM PUBLIC;
    ALTER DEFAULT PRIVILEGES FOR ROLE m2_admin IN SCHEMA m2 REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
    ALTER DEFAULT PRIVILEGES FOR ROLE m2_admin IN SCHEMA m2 REVOKE ALL ON TABLES FROM m2_app2;
    ALTER DEFAULT PRIVILEGES FOR ROLE m2_admin IN SCHEMA m2 REVOKE EXECUTE ON FUNCTIONS FROM m2_app2;

    -- S1 baseline: functions created by S1 had default PUBLIC EXECUTE. Restore it.
    GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA m2 TO PUBLIC;
    GRANT USAGE ON SCHEMA m2 TO PUBLIC;
    REVOKE ALL ON ALL TABLES IN SCHEMA m2 FROM PUBLIC;

    -- STEP 5: drop only the roles this version created (proof verified above).
    DROP ROLE m2_app2;
    DROP ROLE m2_evil2;

    -- STEP 6: clear ledger and drop the S2-owned ledger table (proof verified).
    DELETE FROM public.m2s2_owned_objects;
    DROP TABLE public.m2s2_owned_objects;
    RAISE NOTICE '000004 DOWN: reverted function security to S1 baseline, revoked grants, dropped owned roles and ledger; all proofs verified';
END
$s2_down$;
