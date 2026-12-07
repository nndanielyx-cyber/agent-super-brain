-- M2.1 S1 migration 000001 DOWN: remove ONLY the schema created by this version.
-- H-S1-001-R3: schema ownership is proven by the ledger OID, with the marker
-- as a secondary consistency check. A comment alone never authorises a drop.
-- H-S1-001-R4 (ordering fix): the ledger table's OWN creation proof is verified
-- FIRST. No version=1 record is trusted until the ledger itself is proven to
-- belong to this migration. If the version=0 proof is missing or tampered with,
-- DOWN fails closed: schema retained, ledger table retained, no DROP executed.
-- RESTRICT (not CASCADE) still refuses to drop a non-empty schema.
DO $ownership$
DECLARE
    v_ledger_comment text;
    v_proof integer;
    v_oid oid;
    v_marker text;
    v_current oid;
    v_comment text;
BEGIN
    IF to_regclass('public.m2s1_owned_objects') IS NULL THEN
        RAISE NOTICE '000001 DOWN: SKIP - no ownership ledger table; foreign object retained';
        RETURN;
    END IF;

    -- STEP 1 (H-S1-001-R4): prove the LEDGER TABLE before trusting any record in it.
    -- A historical/foreign table carries no ledger comment prefix; it is retained
    -- untouched and no version=1 row inside it is ever consulted.
    v_ledger_comment := obj_description('public.m2s1_owned_objects'::regclass, 'pg_class');
    IF v_ledger_comment IS NULL
       OR left(v_ledger_comment, length('m2-s1-ledger-owned:000001:')) <> 'm2-s1-ledger-owned:000001:' THEN
        RAISE NOTICE '000001 DOWN: SKIP - ledger table is foreign/historical (comment [%]); retained, no version=1 record trusted', v_ledger_comment;
        RETURN;
    END IF;

    -- The table claims to be ours: the version=0 proof must still bind the table
    -- OID and its nonce bidirectionally to that comment. Missing or altered proof
    -- fails closed BEFORE any schema decision is made.
    SELECT count(*) INTO v_proof
      FROM public.m2s1_owned_objects l
     WHERE l.version = 0
       AND l.object_kind = 'ledger'
       AND l.object_oid = 'public.m2s1_owned_objects'::regclass::oid
       AND ('m2-s1-ledger-owned:000001:' || l.marker) = v_ledger_comment;
    IF v_proof <> 1 THEN
        RAISE EXCEPTION 'H-S1-001-R4: ledger creation proof missing or tampered (proof=%); fail closed - schema and ledger retained, no DROP SCHEMA', v_proof;
    END IF;
    -- From this point the ledger is proven trustworthy; version=1 may be read.

    -- STEP 2 (H-S1-001-R3): schema ownership by ledger OID + marker.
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

    -- STEP 3: both proofs hold -- only now drop the owned schema and ledger.
    DROP SCHEMA m2 RESTRICT;
    DELETE FROM public.m2s1_owned_objects WHERE version = 1;
    DROP TABLE public.m2s1_owned_objects;
    RAISE NOTICE '000001 DOWN: dropped owned schema and ledger; ledger proof verified before any version=1 trust';
END
$ownership$;
