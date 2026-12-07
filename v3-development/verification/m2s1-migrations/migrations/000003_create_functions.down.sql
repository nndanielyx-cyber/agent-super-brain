-- M2.1 S1 migration 000003 DOWN: drop ONLY the three functions created by this version.
-- write_task_event_faulty was never deployed by this migration, so it is not dropped here.
DROP FUNCTION IF EXISTS m2.orphan_cleanup_decision(text);
DROP FUNCTION IF EXISTS m2.create_task_tx(uuid, text, text, text, text);
DROP FUNCTION IF EXISTS m2.write_task_event(text, uuid, text, text, text, text, jsonb, text, integer);
