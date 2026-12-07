-- M2.1 S1 migration 000001 UP: create the m2 schema.
-- Owner is the migration executor (local test role). No role grants are performed here;
-- permission model is S2 scope.
--
-- H-S1-001-R3/R4: ownership is proven by an OUT-OF-BAND LEDGER written in the
-- same transaction as CREATE SCHEMA. The ledger lives outside m2 (public) and
-- stores actual object OIDs. A comment alone is never an ownership proof.
--
-- H-S1-001-R4: the ledger table itself needs a creation proof. A pre-existing
-- ledger table is NEVER adopted or reused -- UP fails closed. When this
-- migration creates the table it writes a version=0 creation proof holding
-- the table's own OID and a nonce that is bound bidirectionally to the table
-- comment. DOWN only drops the table when that proof still holds.
DO $ownership$
DECLARE
    v_nonce text;
BEGIN
    IF to_regclass('public.m2s1_owned_objects') IS NOT NULL THEN
        RAISE EXCEPTION 'H-S1-001-R4: pre-existing public.m2s1_owned_objects detected; fail closed, no adoption';
    END IF;

    IF to_regnamespace('m2') IS NOT NULL THEN
        RAISE NOTICE '000001 UP: schema m2 pre-exists; no ledger written, comment preserved';
        RETURN;
    END IF;

    CREATE SCHEMA m2;

    CREATE TABLE public.m2s1_owned_objects (
        version integer PRIMARY KEY,
        object_kind text NOT NULL,
        object_oid oid NOT NULL,
        marker text,
        created_at timestamptz NOT NULL DEFAULT now()
    );

    v_nonce := md5(clock_timestamp()::text || txid_current()::text || random()::text);
    EXECUTE format('COMMENT ON TABLE public.m2s1_owned_objects IS %L',
                   'm2-s1-ledger-owned:000001:' || v_nonce);
    INSERT INTO public.m2s1_owned_objects (version, object_kind, object_oid, marker)
    VALUES (0, 'ledger', 'public.m2s1_owned_objects'::regclass::oid, v_nonce);

    INSERT INTO public.m2s1_owned_objects (version, object_kind, object_oid, marker)
    VALUES (1, 'schema', 'm2'::regnamespace::oid, 'm2-s1-migration-owned:000001');

    COMMENT ON SCHEMA m2 IS 'm2-s1-migration-owned:000001';
    RAISE NOTICE '000001 UP: created schema m2 and ledger; table creation proof bound by OID and nonce';
END
$ownership$;
