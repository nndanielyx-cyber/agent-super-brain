#!/usr/bin/env bash
# H-S2 failure-injection drills. Each scenario uses an isolated database and a
# clean role state; nothing touches 5433/5435, frozen baselines or the main m2s2 DB.
#   role_preexist : a pre-existing m2_app2 role makes 000004 UP fail closed.
#   ledger_preexist : a pre-existing S2 ledger table makes 000004 UP fail closed.
#   proof_tamper  : after UP, alter a role comment proof -> DOWN fails closed,
#                   roles + ledger + grants retained (schema kept).
#   script        : forced migrate failure in a COPY of run_s2.sh must exit 1.
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MIG="$ROOT/migrations"
EVID="${S2_EVID_DIR:-$ROOT/evidence}"
mkdir -p "$EVID"
PGH=127.0.0.1 PGP=5436 PGU=m2_admin
BASE="postgresql://${PGU}@${PGH}:${PGP}"
RESULT=PASS FAILS=0
die() { echo "FAIL_DRILL_FAIL: $1" >&2; exit 1; }
admin() { psql -h "$PGH" -p "$PGP" -U "$PGU" -d postgres -v ON_ERROR_STOP=1 -tAc "$1"; }
q() { psql -h "$PGH" -p "$PGP" -U "$PGU" -d "$1" -v ON_ERROR_STOP=1 -tAc "$2" 2>/dev/null; }
ok() { echo "$1" | tee -a "$EVID/fail-drill-summary.log"; }

reset_roles() { # remove S2 drill roles across all S2 databases before dropping
  # Roles are cluster-wide; any grant in any m2s2* database creates a dependency.
  # Revoke all grants and drop owned objects in every S2 database first, then drop
  # the roles. Never touches m2_admin or non-S2 databases/instances.
  local db
  for db in $(psql -h "$PGH" -p "$PGP" -U "$PGU" -d postgres -tAc \
      "SELECT datname FROM pg_database WHERE datname LIKE 'm2s2%'"); do
    psql -h "$PGH" -p "$PGP" -U "$PGU" -d "$db" -v ON_ERROR_STOP=0 -q \
      -c 'REASSIGN OWNED BY m2_app2, m2_evil2 TO m2_admin;' \
      -c 'DROP OWNED BY m2_app2, m2_evil2;' >/dev/null 2>&1 || true
  done
  psql -h "$PGH" -p "$PGP" -U "$PGU" -d postgres -v ON_ERROR_STOP=0 -q \
    -c 'DROP ROLE IF EXISTS m2_app2;' -c 'DROP ROLE IF EXISTS m2_evil2;' >/dev/null 2>&1 || true
}

role_preexist() {
  local db=m2s2_drill_rolepre log="$EVID/fail-drill-role-preexist.log"; : > "$log"
  {
    echo "=== H-S2 INJECTION 1/4: pre-existing m2_app2 role -> UP fail closed ==="
    echo "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
    admin "DROP DATABASE IF EXISTS $db"; reset_roles
    admin "CREATE ROLE m2_app2 LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE"
    admin "CREATE DATABASE $db"
    migrate -path "$MIG" -database "$BASE/$db?sslmode=disable" up > "$EVID/drill1-up.log" 2>&1; local rc=$?
    echo "UP_RC=$rc"
    grep -q 'pre-existing m2_app2/m2_evil2 role detected' "$EVID/drill1-up.log" || die "UP did not fail closed on pre-existing role"
    [ "$rc" -ne 0 ] || die "UP rc should be nonzero"
    echo "VERSION=$(q "$db" "SELECT version||' dirty='||dirty FROM schema_migrations")"
    echo "ROLE_STILL_PRESENT=$(admin "SELECT count(*) FROM pg_roles WHERE rolname='m2_app2'")"
    [ "$(admin "SELECT count(*) FROM pg_roles WHERE rolname='m2_app2'")" = "1" ] || die "pre-existing role was modified/dropped"
    echo "ROLE_PREEXIST_DRILL=PASS"
  } 2>&1 | tee -a "$log"
  [ "${PIPESTATUS[0]}" -eq 0 ] || die "role_preexist drill failed"
  ok "ROLE_PREEXIST_DRILL=PASS  log=$log"
}

ledger_preexist() {
  local db=m2s2_drill_ledgerpre log="$EVID/fail-drill-ledger-preexist.log"; : > "$log"
  {
    echo "=== H-S2 INJECTION 2/4: pre-existing S2 ledger table -> UP fail closed ==="
    echo "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
    admin "DROP DATABASE IF EXISTS $db"; reset_roles
    admin "CREATE DATABASE $db"
    psql -h "$PGH" -p "$PGP" -U "$PGU" -d "$db" -v ON_ERROR_STOP=1 -q \
      -c 'CREATE TABLE public.m2s2_owned_objects(version integer primary key, object_kind text, object_identity text, marker text, created_at timestamptz default now());' || die "setup ledger"
    local struct_before rows_before
    struct_before=$(q "$db" "SELECT string_agg(column_name||':'||data_type,',' ORDER BY ordinal_position) FROM information_schema.columns WHERE table_schema='public' AND table_name='m2s2_owned_objects'")
    rows_before=$(q "$db" "SELECT count(*) FROM public.m2s2_owned_objects")
    migrate -path "$MIG" -database "$BASE/$db?sslmode=disable" up > "$EVID/drill2-up.log" 2>&1; local rc=$?
    echo "UP_RC=$rc"
    grep -q 'pre-existing public.m2s2_owned_objects detected' "$EVID/drill2-up.log" || die "UP did not fail closed on pre-existing ledger"
    [ "$rc" -ne 0 ] || die "UP rc should be nonzero"
    local struct_after rows_after
    struct_after=$(q "$db" "SELECT string_agg(column_name||':'||data_type,',' ORDER BY ordinal_position) FROM information_schema.columns WHERE table_schema='public' AND table_name='m2s2_owned_objects'")
    rows_after=$(q "$db" "SELECT count(*) FROM public.m2s2_owned_objects")
    echo "LEDGER_STRUCT_UNCHANGED=$([ "$struct_after" = "$struct_before" ] && echo yes || echo no)"
    echo "LEDGER_ROWS_BEFORE_AFTER=$rows_before/$rows_after"
    [ "$struct_after" = "$struct_before" ] || die "pre-existing ledger structure changed"
    [ "$rows_after" = "$rows_before" ] || die "pre-existing ledger contents changed"
    echo "LEDGER_PREEXIST_DRILL=PASS"
  } 2>&1 | tee -a "$log"
  [ "${PIPESTATUS[0]}" -eq 0 ] || die "ledger_preexist drill failed"
  ok "LEDGER_PREEXIST_DRILL=PASS  log=$log"
}

proof_tamper() {
  local db=m2s2_drill_tamper log="$EVID/fail-drill-proof-tamper.log"; : > "$log"
  {
    echo "=== H-S2 INJECTION 3/4: tamper role proof -> DOWN fail closed ==="
    echo "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
    admin "DROP DATABASE IF EXISTS $db"; reset_roles
    admin "CREATE DATABASE $db"
    migrate -path "$MIG" -database "$BASE/$db?sslmode=disable" up > "$EVID/drill3-up.log" 2>&1 || die "setup UP failed"
    echo "PROOF_BEFORE=$(psql -h $PGH -p $PGP -U $PGU -d $db -tAc "SELECT shobj_description('m2_app2'::regrole,'pg_authid')")"
    # Tamper the shared role comment (proof) after UP.
    psql -h "$PGH" -p "$PGP" -U "$PGU" -d "$db" -v ON_ERROR_STOP=1 -q \
      -c "COMMENT ON ROLE m2_app2 IS 'tampered-proof';" || die "tamper step"
    echo "PROOF_AFTER=$(psql -h $PGH -p $PGP -U $PGU -d $db -tAc "SELECT shobj_description('m2_app2'::regrole,'pg_authid')")"
    migrate -path "$MIG" -database "$BASE/$db?sslmode=disable" down 1 > "$EVID/drill3-down.log" 2>&1; local rc=$?
    echo "DOWN_RC=$rc"
    grep -q 'role proof mismatch' "$EVID/drill3-down.log" || die "DOWN did not fail closed on tampered role proof"
    [ "$rc" -ne 0 ] || die "DOWN rc should be nonzero"
    echo "ROLE_APP_RETAINED=$(admin "SELECT count(*) FROM pg_roles WHERE rolname='m2_app2'")"
    echo "ROLE_EVIL_RETAINED=$(admin "SELECT count(*) FROM pg_roles WHERE rolname='m2_evil2'")"
    echo "LEDGER_RETAINED=$(q "$db" "SELECT count(*) FROM public.m2s2_owned_objects")"
    echo "VERSION_AFTER=$(q "$db" "SELECT version||' dirty='||dirty FROM schema_migrations")"
    [ "$(admin "SELECT count(*) FROM pg_roles WHERE rolname='m2_app2'")" = "1" ] || die "app role dropped despite tampered proof"
    [ "$(admin "SELECT count(*) FROM pg_roles WHERE rolname='m2_evil2'")" = "1" ] || die "evil role dropped despite tampered proof"
    [ "$(q "$db" "SELECT count(*) FROM public.m2s2_owned_objects")" = "3" ] || die "ledger dropped despite tampered proof"
    echo "PROOF_TAMPER_DRILL=PASS"
  } 2>&1 | tee -a "$log"
  [ "${PIPESTATUS[0]}" -eq 0 ] || die "proof_tamper drill failed"
  ok "PROOF_TAMPER_DRILL=PASS  log=$log"
}

script_closure() {
  local log="$EVID/fail-drill-script.log"; : > "$log"
  local inj="/tmp/.run_s2_inject.sh"
  sed 's|^migrate -path "\$MIG" -database "\$DBURL" up > "$EVID/02-migrate-up.log" 2>&1|false -path "$MIG" -database "$DBURL" up > "$EVID/02-migrate-up.log" 2>&1|' \
    "$ROOT/scripts/run_s2.sh" > "$inj"; chmod +x "$inj"
  grep -q '^false -path' "$inj" || die "failed to inject step failure"
  {
    echo "=== H-S2 INJECTION 4/4: forced migrate failure -> FAIL + exit 1 ==="
    echo "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
    (cd /tmp && S2_EVID_DIR=/tmp/s2-fail-drill-evidence bash "$inj") 2>&1 | tail -20
    echo "INJECTED_RUN_RC=${PIPESTATUS[0]}"
  } > "$log" 2>&1
  rm -f "$inj"
  grep -q 'S2_DRYRUN_RESULT=FAIL' "$log" || die "injected run did not print S2_DRYRUN_RESULT=FAIL"
  echo "SCRIPT_CLOSURE_DRILL=PASS" | tee -a "$log"
  ok "SCRIPT_CLOSURE_DRILL=PASS  log=$log"
}

all() { : > "$EVID/fail-drill-summary.log"; role_preexist; ledger_preexist; proof_tamper; script_closure;
        echo "ALL_DRILLS=PASS" | tee -a "$EVID/fail-drill-summary.log"; }
case "${1:-all}" in
  role_preexist) role_preexist ;;
  ledger_preexist) ledger_preexist ;;
  proof_tamper) proof_tamper ;;
  script) script_closure ;;
  all) all ;;
  *) die "usage: $0 {role_preexist|ledger_preexist|proof_tamper|script|all}" ;;
esac
