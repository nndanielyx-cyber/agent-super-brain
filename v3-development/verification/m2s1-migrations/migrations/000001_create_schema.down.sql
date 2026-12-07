-- M2.1 S1 migration 000001 DOWN: remove ONLY the schema created by this version.
-- H-S1-001-R2: ownership is proven by the marker written in 000001 UP's CREATE
-- branch only. Both kinds of pre-existing schema (foreign comment OR no
-- comment) are skipped and logged separately. RESTRICT (not CASCADE) still
-- refuses to drop if any object remains inside. For data-bearing environments
-- use backup restore or a reviewed forward-fix migration (plan 4.2).
DO $ownership$
DECLARE
    c text;
BEGIN
    c := obj_description('m2'::regnamespace, 'pg_namespace');
    IF c = 'm2-s1-migration-owned:000001' THEN
        DROP SCHEMA m2 RESTRICT;
        RAISE NOTICE '000001 DOWN: dropped schema m2 created by this version';
    ELSIF c IS NULL THEN
        RAISE NOTICE '000001 DOWN: SKIP - pre-existing schema m2 has no comment (H-S1-001-R2); retained';
    ELSE
        RAISE NOTICE '000001 DOWN: SKIP - pre-existing schema m2 has foreign comment [%] (H-S1-001-R2); retained', c;
    END IF;
END
$ownership$;
