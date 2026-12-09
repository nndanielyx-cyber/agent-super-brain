#!/usr/bin/env bash
# S4 supplement for DS-RV-S4-001 R1 (dual-baseline RPO) + R3 (permission基线 on restored instance).
# Runs against the rerun-03 restored instance on 5439 (/tmp/asb-pg-s4-restore), promoted & read-write.
# Append-only: writes ONLY evidence/rerun-04/ ; never modifies rerun-01/02/03 or prior evidence.
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"
PGH=127.0.0.1 RPG=5439
ARCH=/tmp/asb-pg-s4-archive
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
EVID="$ROOT/evidence/rerun-04"
mkdir -p "$EVID"

RURL="postgresql://m2_admin@${PGH}:${RPG}/m2s4?sslmode=disable"
FULL="${S4_SUPP_LOG:-$EVID/verify-r1r3.log}"
: > "$FULL"
RESULT=PASS FAILS=0
log(){ echo "$@" | tee -a "$FULL"; }
step(){ log ""; log "=== $* ==="; }
check(){ local d="$1" a="$2" e="$3"; if [ "$a" = "$e" ]; then log "  PASS: $d"; else log "  FAIL: $d (actual=[$a] expected=[$e])"; FAILS=$((FAILS+1)); RESULT=FAIL; fi; }
rsql(){ psql "$RURL" -v ON_ERROR_STOP=1 -tAc "$1" 2>/dev/null | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'; }
applsql(){ psql "postgresql://m2_app2@${PGH}:${RPG}/m2s4?sslmode=disable" -v ON_ERROR_STOP=1 -tAc "$1" 2>&1; }

log "=== S4 SUPPLEMENT (DS-RV-S4-001 R1+R3) META ==="
log "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
log "TARGET_INSTANCE=$PGH:$RPG (restored from rerun-03, promoted)"

# ---- preconditions ----
step "PRE: restored instance is up and out of recovery"
check "pg_is_in_recovery = f" "$(rsql 'SELECT pg_is_in_recovery()')" "f"
check "event data present (rerun-03 terminal)" "$(rsql 'SELECT count(*)>=3 FROM m2.event_record')" "t"

# ---- R3: 3 controlled functions survive restore ----
step "R3-a: 3 controlled functions survive restore"
fn=$(rsql "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.proname IN ('create_task_tx','write_task_event','orphan_cleanup_decision')")
log "controlled_functions=$fn"
check "3 controlled functions present" "$fn" "3"
# also verify they are EXECUTE-granted to m2_app2 (not just present)
grants=$(rsql "SELECT count(*) FROM information_schema.role_routine_grants WHERE grantee='m2_app2' AND routine_schema='m2' AND routine_name IN ('create_task_tx','write_task_event','orphan_cleanup_decision') AND privilege_type='EXECUTE'")
log "app2_EXECUTE_grants_on_functions=$grants"
check "app2 has EXECUTE on 3 functions" "$grants" "3"
# verify SECURITY DEFINER + fixed search_path survived (defense layers)
prosec=$(rsql "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.proname IN ('create_task_tx','write_task_event','orphan_cleanup_decision') AND p.prosecdef=true AND p.proconfig::text LIKE '%search_path=pg_catalog%m2%'")
log "secdef_fixed_searchpath_functions=$prosec"
check "SECURITY DEFINER + fixed search_path intact" "$prosec" "3"

# ---- R3: audit_log isolation on restored instance ----
step "R3-b: audit_log isolation on restored instance"
priv=$(rsql "SELECT has_table_privilege('m2_app2','m2.audit_log'::regclass,'SELECT')")
log "app2_has_SELECT_on_audit_log=$priv"
check "app2 cannot SELECT audit_log" "$priv" "f"
evil=$(rsql "SELECT has_table_privilege('m2_evil2','m2.audit_log'::regclass,'SELECT')")
log "evil2_has_SELECT_on_audit_log=$evil"
check "evil2 cannot SELECT audit_log" "$evil" "f"
pub=$(rsql "SELECT has_table_privilege('public','m2.audit_log'::regclass,'SELECT')")
log "PUBLIC_has_SELECT_on_audit_log=$pub"
check "PUBLIC cannot SELECT audit_log" "$pub" "f"
# direct access attempt as app must be denied
denied=$(applsql "SELECT count(*) FROM m2.audit_log" | grep -ci 'permission denied' || true)
log "app2_direct_audit_log_select_denied=$denied"
check "app2 direct audit_log SELECT denied" "$denied" "1"
# app still denied direct business table read (control)
evdenied=$(applsql "SELECT count(*) FROM m2.event_record" | grep -ci 'permission denied' || true)
log "app2_direct_event_record_select_denied=$evdenied"
check "app2 direct event_record SELECT denied" "$evdenied" "1"

# ---- R1: dual-baseline RPO computation ----
step "R1: dual-baseline RPO (archive WAL last committed txn)"
# From rerun-03 log (append-only source): forced-archive baseline T0 and disaster T_CRASH.
SRC="$ROOT/evidence/rerun-03/s4-run-full.log"
T0=$(grep 'BASELINE_EVENTS=' "$SRC" | tail -1 | sed 's/.*T0_EPOCH=//;s/[^0-9].*//')
TCRASH=$(grep 'T_CRASH_EPOCH=' "$SRC" | tail -1 | sed 's/.*T_CRASH_EPOCH=//;s/[^0-9].*//')
log "T0_EPOCH=$T0 T_CRASH_EPOCH=$TCRASH"
RPO_A_SEC=$(( TCRASH - T0 ))
log "baseline-A (forced archive point T0): RPO_A_SEC=$RPO_A_SEC ($(python3 -c "print(f'{$RPO_A_SEC/60:.2f}')")min)"

# baseline-B: last successfully archived COMMIT timestamp from archive WAL, before disaster.
# Extract all COMMIT timestamps from archived segments, pick the max that is <= T_CRASH.
LAST_TX_TS=""
LAST_EPOCH=0
for seg in "$ARCH"/0000000100000000000000*; do
  case "$seg" in *.backup) continue;; esac
  [ -f "$seg" ] || continue
  while IFS= read -r line; do
    ts=$(echo "$line" | sed -n 's/.*desc: COMMIT \([0-9-]* [0-9:.]*\) CST.*/\1/p')
    [ -n "$ts" ] || continue
    ep=$(python3 -c "import datetime;print(int(datetime.datetime.strptime('$ts','%Y-%m-%d %H:%M:%S.%f').timestamp()))" 2>/dev/null || echo 0)
    if [ "$ep" -le "$TCRASH" ] && [ "$ep" -gt 0 ]; then
      if [ -z "$LAST_TX_TS" ] || [ "$ep" -gt "$LAST_EPOCH" ]; then LAST_TX_TS="$ts"; LAST_EPOCH=$ep; fi
    fi
  done < <(pg_waldump "$seg" 2>/dev/null | grep -i COMMIT)
done
log "LAST_ARCHIVED_COMMIT_TS=$LAST_TX_TS epoch=$LAST_EPOCH"
if [ -n "$LAST_TX_TS" ]; then
  RPO_B_SEC=$(( TCRASH - LAST_EPOCH ))
  log "baseline-B (last archived committed txn): RPO_B_SEC=$RPO_B_SEC ($(python3 -c "print(f'{$RPO_B_SEC/60:.2f}')")min)"
else
  log "  WARN: no archived COMMIT timestamp extracted; baseline-B unavailable"
  RPO_B_SEC=$RPO_A_SEC
fi
# external口径 = max(A,B), conservative
if [ "$RPO_B_SEC" -gt "$RPO_A_SEC" ]; then OUT_SEC=$RPO_B_SEC; else OUT_SEC=$RPO_A_SEC; fi
log "RPO_EXTERNAL_SEC=$OUT_SEC ($(python3 -c "print(f'{$OUT_SEC/60:.2f}')")min) = max(A,B)"
check "external RPO <= 5min" "$([ "$OUT_SEC" -le 300 ] && echo true || echo false)" "true"

# ---- final ----
step "FINAL"
log "FAILS=$FAILS RESULT=$RESULT"
log "S4_SUPPLEMENT_RESULT=$RESULT"
echo "$RESULT"
