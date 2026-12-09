-- M2.1 S1 migration 000002 DOWN: remove ONLY the 8 tables created by this version.
-- H-S1-001-R1: golang-migrate invokes DOWN only for an ACTIVE version. Assert
-- that fact in SQL so a hand-run/out-of-order rollback cannot delete objects
-- whose ownership is unverifiable. Reverse dependency order; no CASCADE.
-- Rules/indexes/sequences attached to those tables go with them; any foreign
-- dependency makes the drop fail closed (plan 4.2).
DO $ownership$
BEGIN
    -- golang-migrate marks (1, dirty=true) before running this DOWN body.
    IF NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = 1 AND dirty) THEN
        RAISE EXCEPTION 'H-S1-001-R1: 000002 DOWN refused - no rollback mark from version 2';
    END IF;
END
$ownership$;
DROP TABLE IF EXISTS m2.audit_log;
DROP TABLE IF EXISTS m2.upload_intent;
DROP TABLE IF EXISTS m2.evidence_reference;
DROP TABLE IF EXISTS m2.transactional_outbox;
DROP TABLE IF EXISTS m2.idempotency_record;
DROP TABLE IF EXISTS m2.task_projection;
DROP TABLE IF EXISTS m2.event_record;
DROP TABLE IF EXISTS m2.task_record;
