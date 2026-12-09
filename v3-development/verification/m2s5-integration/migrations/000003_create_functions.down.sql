-- M2.1 S1 migration 000003 DOWN: drop ONLY the three functions created by this version.
-- H-S1-001-R1: assert the active version before removing objects; ownership is
-- established by 000003 UP refusing to overwrite pre-existing same-signature
-- functions. write_task_event_faulty was never deployed here, so is not dropped.
DO $ownership$
BEGIN
    -- golang-migrate marks (N-1, dirty=true) in the same transaction BEFORE
    -- running the DOWN body; that mark is the ownership proof for this version.
    IF NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = 2 AND dirty) THEN
        RAISE EXCEPTION 'H-S1-001-R1: 000003 DOWN refused - no rollback mark from version 3';
    END IF;
END
$ownership$;
DROP FUNCTION IF EXISTS m2.orphan_cleanup_decision(text);
DROP FUNCTION IF EXISTS m2.create_task_tx(uuid, text, text, text, text);
DROP FUNCTION IF EXISTS m2.write_task_event(text, uuid, text, text, text, text, jsonb, text, integer);
