-- M2.1 S1 migration 000001 DOWN: remove ONLY the schema created by this version.
-- RESTRICT (not CASCADE): refuses to drop if any object still exists inside.
-- Therefore pre-existing objects are never silently removed; a non-empty schema
-- makes the rollback fail closed. For data-bearing environments use backup
-- restore or a reviewed forward-fix migration instead (plan 4.2).
DROP SCHEMA IF EXISTS m2 RESTRICT;
