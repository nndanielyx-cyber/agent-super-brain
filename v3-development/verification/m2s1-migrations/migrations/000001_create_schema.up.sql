-- M2.1 S1 migration 000001 UP: create the m2 schema.
-- Owner is the migration executor (local test role). No role grants are performed here;
-- permission model is S2 scope.
--
-- H-S1-001-R3: ownership is proven by an OUT-OF-BAND LEDGER record written in
-- the same transaction as CREATE SCHEMA. The ledger lives outside m2 (public),
-- stores the actual object OID, and is only written by the branch that really
-- creates the schema. A comment is still written for human readability but is
-- NOT the ownership proof: a pre-existing schema whose comment happens to
-- equal the marker is never given a ledger record, so DOWN cannot delete it.
DO $ownership$
BEGIN
    IF to_regnamespace('m2') IS NULL THEN
        CREATE SCHEMA m2;

        CREATE TABLE IF NOT EXISTS public.m2s1_owned_objects (
            version integer PRIMARY KEY,
            object_kind text NOT NULL,
            object_oid oid NOT NULL,
            marker text,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        IF EXISTS (SELECT 1 FROM public.m2s1_owned_objects WHERE version = 1) THEN
            RAISE EXCEPTION 'H-S1-001-R3: ownership ledger already has version 1 record; fail closed';
        END IF;
        INSERT INTO public.m2s1_owned_objects (version, object_kind, object_oid, marker)
        VALUES (1, 'schema', 'm2'::regnamespace::oid, 'm2-s1-migration-owned:000001');

        COMMENT ON SCHEMA m2 IS 'm2-s1-migration-owned:000001';
        RAISE NOTICE '000001 UP: created schema m2; ownership recorded by OID in public.m2s1_owned_objects';
    ELSE
        RAISE NOTICE '000001 UP: schema m2 pre-exists; no ledger record written, comment preserved';
    END IF;
END
$ownership$;
