#!/usr/bin/env bash
# Cluster-level cleanup for S2 drill artifacts: remove ALL m2s2* databases and the
# two S2-owned roles (m2_app2/m2_evil2). Never touches m2_admin, m2s1*, GATE-001
# (5433), the architect verify instance (5435), or any production resource.
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"
PGH=127.0.0.1 PGP=5436 PGU=m2_admin
P() { psql -h "$PGH" -p "$PGP" -U "$PGU" -d postgres -v ON_ERROR_STOP=0 -tAc "$1" 2>/dev/null; }
for db in $(P "SELECT datname FROM pg_database WHERE datname LIKE 'm2s2%'"); do
  P "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='$db' AND pid<>pg_backend_pid();" >/dev/null
  psql -h "$PGH" -p "$PGP" -U "$PGU" -d postgres -v ON_ERROR_STOP=0 -q -c "DROP DATABASE IF EXISTS $db;" >/dev/null 2>&1
done
# Drop roles (no remaining deps once all m2s2* db are gone).
P 'DROP ROLE IF EXISTS m2_app2;' >/dev/null
P 'DROP ROLE IF EXISTS m2_evil2;' >/dev/null
echo "cleanup_done roles_remaining=$(P "SELECT count(*) FROM pg_roles WHERE rolname IN ('m2_app2','m2_evil2')") dbs_remaining=$(P "SELECT count(*) FROM pg_database WHERE datname LIKE 'm2s2%'")"
