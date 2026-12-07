-- M2.1 S1 migration 000001 DOWN: remove ONLY the schema created by this version.
-- H-S1-001-R3: ownership proof is the ledger OID written by 000001 UP's CREATE
-- branch, with the marker as a secondary consistency check. A comment alone
-- never authorises a drop, so a historical schema carrying the same marker is
-- retained. RESTRICT (not CASCADE) still refuses to drop a non-empty schema.
DO $ownership$
DECLARE
    v_oid oid;
    v_marker text;
    v_current oid;
    v_comment text;
BEGIN
    IF to_regclass('public.m2s1_owned_objects') IS NULL THEN
        RAISE NOTICE '000001 DOWN: SKIP - no ownership ledger table (H-S1-001-R3); foreign schema retained';
        RETURN;
    END IF;

    SELECT object_oid, marker INTO v_oid, v_marker
      FROM public.m2s1_owned_objects
     WHERE version = 1 AND object_kind = 'schema';

    IF NOT FOUND THEN
        RAISE NOTICE '000001 DOWN: SKIP - no ledger record for version 1 (H-S1-001-R3); foreign schema retained';
        RETURN;
    END IF;

    v_current := to_regnamespace('m2')::oid;
    IF v_current IS NULL THEN
        RAISE NOTICE '000001 DOWN: SKIP - schema m2 no longer exists; stale ledger record cleared';
        DELETE FROM public.m2s1_owned_objects WHERE version = 1;
        RETURN;
    END IF;

    IF v_current <> v_oid THEN
        RAISE NOTICE '000001 DOWN: SKIP - schema OID % differs from ledger OID % (H-S1-001-R3); foreign schema retained', v_current, v_oid;
        RETURN;
    END IF;

    v_comment := obj_description('m2'::regnamespace, 'pg_namespace');
    IF v_comment IS DISTINCT FROM v_marker THEN
        RAISE EXCEPTION 'H-S1-001-R3: ownership OID matches but marker changed [% -> %]; fail closed', v_marker, v_comment;
    END IF;

    DROP SCHEMA m2 RESTRICT;
    DELETE FROM public.m2s1_owned_objects WHERE version = 1;
    IF NOT EXISTS (SELECT 1 FROM public.m2s1_owned_objects) THEN
        DROP TABLE public.m2s1_owned_objects;
    END IF;
    RAISE NOTICE '000001 DOWN: dropped schema m2 verified by ledger OID and marker';
END
$ownership$;
