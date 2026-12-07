-- M2.1 S1 migration 000001 UP: create the m2 schema.
-- Idempotent/conditional: IF NOT EXISTS, never drops or replaces any pre-existing object.
-- Owner is the migration executor (local test role). No role grants are performed here;
-- permission model is S2 scope.
CREATE SCHEMA IF NOT EXISTS m2;
