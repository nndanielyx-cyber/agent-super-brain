-- M2.1 S1 migration 000002 DOWN: remove ONLY the 8 tables created by this version.
-- Reverse dependency order; no CASCADE. Rules/indexes/sequences attached to those
-- tables are removed with them. If any pre-existing object depends on them the
-- drop fails closed instead of silently cascading (plan 4.2).
DROP TABLE IF EXISTS m2.audit_log;
DROP TABLE IF EXISTS m2.upload_intent;
DROP TABLE IF EXISTS m2.evidence_reference;
DROP TABLE IF EXISTS m2.transactional_outbox;
DROP TABLE IF EXISTS m2.idempotency_record;
DROP TABLE IF EXISTS m2.task_projection;
DROP TABLE IF EXISTS m2.event_record;
DROP TABLE IF EXISTS m2.task_record;
