-- M2.1 S1 migration 000001 UP: create the m2 schema.
-- Owner is the migration executor (local test role). No role grants are performed here;
-- permission model is S2 scope.
--
-- H-S1-001-R2: ownership is proven by ACTUAL CREATION, not by a missing comment.
-- The marker is written only inside the branch that executes CREATE SCHEMA.
-- A pre-existing schema is left byte-for-byte untouched: its comment is
-- preserved whether it is a foreign string or NULL, so neither kind of
-- pre-existing schema can ever be relabelled or removed by this version's DOWN.
DO $ownership$
BEGIN
    IF to_regnamespace('m2') IS NULL THEN
        CREATE SCHEMA m2;
        COMMENT ON SCHEMA m2 IS 'm2-s1-migration-owned:000001';
        RAISE NOTICE '000001 UP: created schema m2; ownership marker written';
    ELSE
        RAISE NOTICE '000001 UP: schema m2 pre-exists; no ownership marker written, comment preserved';
    END IF;
END
$ownership$;
