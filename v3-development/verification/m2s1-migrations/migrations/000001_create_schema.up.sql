-- M2.1 S1 migration 000001 UP: create the m2 schema.
-- Idempotent/conditional: IF NOT EXISTS, never drops or replaces any pre-existing object.
-- Owner is the migration executor (local test role). No role grants are performed here;
-- permission model is S2 scope.
--
-- H-S1-001-R1: record ownership on the schema object itself. The marker is set
-- ONLY when the schema has no pre-existing comment, so a reused/pre-existing
-- schema is never relabelled and can never be dropped by this version's DOWN.
CREATE SCHEMA IF NOT EXISTS m2;
DO $ownership$
BEGIN
    IF obj_description('m2'::regnamespace, 'pg_namespace') IS NULL THEN
        COMMENT ON SCHEMA m2 IS 'm2-s1-migration-owned:000001';
    END IF;
END
$ownership$;
