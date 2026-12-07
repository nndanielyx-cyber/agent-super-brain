-- M2.1 S1 migration 000001 DOWN: remove ONLY the schema created by this version.
-- H-S1-001-R3: schema ownership is proven by the ledger OID, with the marker
-- as a secondary consistency check. A comment alone never authorises a drop.
-- H-S1-001-R4: the ledger table is dropped ONLY when its own creation proof
-- still holds (version=0 record: table OID + nonce bound to the table comment).
-- If that proof is absent or tampered with, the table is retained.
-- RESTRICT (not CASCADE) still refuses to drop a non-empty schema.
DO $ownership$
DECLARE
    v_oid oid;
    v_marker text;
    v_current oid;
    v_comment text;
    v_proof integer;
BEGIN
    IF to_regclass('public.m2s1_owned_objects') IS NULL THEN
        RAISE NOTICE '000001 DOWN: SKIP - no ownership ledger table; foreign object retained';
        RETURN;
    END IF;

    SELECT object_oid, marker INTO v_oid, v_marker
      FROM public.m2s1_owned_objects
     WHERE version = 1 AND object_kind = 'schema';

    IF NOT FOUND THEN
        RAISE NOTICE '000001 DOWN: SKIP - no version 1 schema record; foreign object retained';
        RETURN;
    END IF;

    v_current := to_regnamespace('m2')::oid;
    IF v_current IS NULL THEN
        RAISE NOTICE '000001 DOWN: SKIP - schema m2 no longer exists; stale record cleared, ledger retained';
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

    SELECT count(*) INTO v_proof
      FROM public.m2s1_owned_objects l
     WHERE l.version = 0
       AND l.object_kind = 'ledger'
       AND l.object_oid = 'public.m2s1_owned_objects'::regclass::oid
       AND 'm2-s1-ledger-owned:000001:' || l.marker = obj_description('public.m2s1_owned_objects'::regclass, 'pg_class');

    IF v_proof = 1 THEN
        DROP TABLE public.m2s1_owned_objects;
        RAISE NOTICE '000001 DOWN: dropped owned schema and ledger; both creation proofs verified';
    ELSE
        RAISE NOTICE '000001 DOWN: ledger creation proof absent/mismatch - ledger table RETAINED (H-S1-001-R4)';
    END IF;
END
$ownership$;
