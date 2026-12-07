-- M2.1 S1 migration 000001 DOWN: remove ONLY the schema created by this version.
-- H-S1-001-R1: ownership is proven by the marker written in 000001 UP. A
-- pre-existing or unmarked schema is skipped, never dropped. RESTRICT (not
-- CASCADE) still refuses to drop if any object remains inside. For data-bearing
-- environments use backup restore or a reviewed forward-fix migration (plan 4.2).
DO $ownership$
BEGIN
    IF obj_description('m2'::regnamespace, 'pg_namespace') = 'm2-s1-migration-owned:000001' THEN
        DROP SCHEMA m2 RESTRICT;
    ELSE
        RAISE NOTICE 'SKIP 000001 DOWN: schema m2 is pre-existing/unmarked; foreign object retained';
    END IF;
END
$ownership$;
