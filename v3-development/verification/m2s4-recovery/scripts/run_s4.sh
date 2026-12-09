#!/usr/bin/env bash
# S4 STEP 2-10: full recovery drill on the independent 5438 instance.
# Writes baseline data via controlled functions -> basebackup -> more writes ->
# simulated disk loss -> PITR restore on 5439 -> consistency + permission checks ->
# RPO/RTO wall-clock measurement -> projection rebuild -> crash recovery.
# Append-only evidence; every step captures its own exit code. Never touches 5433/5435/5437.
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"
PGH=127.0.0.1 PGP=5438 PGU=m2_admin RPG=5439
DATA=/tmp/asb-pg-s4
ARCH=/tmp/asb-pg-s4-archive
BASE=/tmp/asb-pg-s4-base
REST=/tmp/asb-pg-s4-restore
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
EVID="${S4_EVID_DIR:-$ROOT/evidence}"
URL="postgresql://m2_admin@${PGH}:${PGP}/m2s4?sslmode=disable"
APPURL="postgresql://m2_app2@${PGH}:${PGP}/m2s4?sslmode=disable"
PY="S4_DB=m2s4 S4_PG_PORT=$PGP python3 $ROOT/lib/m2_client_s4.py"
mkdir -p "$EVID"

FULL="$EVID/s4-run-full.log"
: > "$FULL"
RESULT=PASS FAILS=0
log(){ echo "$@" | tee -a "$FULL"; }
step(){ log ""; log "=== $* ==="; }
check(){ local d="$1" a="$2" e="$3"; if [ "$a" = "$e" ]; then log "  PASS: $d"; else log "  FAIL: $d (actual=[$a] expected=[$e])"; FAILS=$((FAILS+1)); RESULT=FAIL; fi; }
sql(){ psql "$URL" -v ON_ERROR_STOP=1 -tAc "$1" 2>/dev/null | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'; }

log "=== S4 RUN META ==="
log "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
log "TARGET_RPO_MIN=5 TARGET_RTO_MIN=30"
log "SRC_INSTANCE=$PGH:$PGP RESTORE_INSTANCE=$PGH:$RPG"

# ------------------------------------------------------------------ STEP 2
T1=11111111-1111-1111-1111-111111111101
T2=22222222-2222-2222-2222-222222222202
step "STEP 2: baseline writes via controlled functions (T0)"
o1=$(eval "$PY create_task '$T1' 's4 baseline one' 'agent-s4' 's4-ck-create-1' 'S4-FP-CREATE-1'" 2>&1)
echo "$o1" > "$EVID/s4-01-create1.json"
log "create1 out=$o1"
o2=$(eval "$PY write_event 'submit_task' '$T1' 'agent-s4' 's4-ck-write-1' 'S4-FP-WRITE-1' 'TASK_SUBMITTED' '{}' 'SUBMITTED' 1" 2>&1)
echo "$o2" > "$EVID/s4-02-write1.json"
log "write1 out=$o2"
o3=$(eval "$PY create_task '$T2' 's4 baseline two' 'agent-s4' 's4-ck-create-2' 'S4-FP-CREATE-2'" 2>&1)
echo "$o3" > "$EVID/s4-03-create2.json"
log "create2 out=$o3"
# Force a WAL switch so baseline is definitely archived; record T0 right after.
psql "$URL" -v ON_ERROR_STOP=1 -q -c "SELECT pg_switch_wal();" >/dev/null 2>&1
BASELINE_CNT=$(sql "SELECT count(*) FROM m2.event_record")
T0_EPOCH=$(date +%s)
log "BASELINE_EVENTS=$BASELINE_CNT T0_EPOCH=$T0_EPOCH"
check "baseline events >= 3" "$([ "$BASELINE_CNT" -ge 3 ] && echo true || echo false)" "true"

# ------------------------------------------------------------------ STEP 3
step "STEP 3: online basebackup as PITR anchor"
pg_basebackup -h "$PGH" -p "$PGP" -U "$PGU" -D "$BASE" -Fp -X stream -R > "$EVID/s4-04-basebackup.log" 2>&1
brc=$?
log "basebackup rc=$brc"
[ $brc -eq 0 ] || { log "  FAIL: basebackup rc"; RESULT=FAIL; }
check "backup_label present" "$([ -f "$BASE/backup_label" ] && echo true || echo false)" "true"

# ------------------------------------------------------------------ STEP 4
step "STEP 4: post-backup writes + simulated mistake, then crash"
T3=33333333-3333-3333-3333-333333333303
o4=$(eval "$PY create_task '$T3' 's4 after backup' 'agent-s4' 's4-ck-create-3' 'S4-FP-CREATE-3'" 2>&1)
echo "$o4" > "$EVID/s4-05-create3.json"
log "create3 out=$o4"
# Safe point = last good state before disaster; PITR target must be > backup consistency
# point and < disaster. Sleep 2s so target second is strictly before DELETE second.
T_SAFE_TIMESTAMP=$(date '+%Y-%m-%d %H:%M:%S+08')
T_SAFE_EPOCH=$(date +%s)
sleep 2
# deliberate destructive change that PITR must undo
sql "DELETE FROM m2.event_record WHERE task_id='$T1';" >/dev/null 2>&1
AFTER_CNT=$(sql "SELECT count(*) FROM m2.event_record")
T_CRASH_EPOCH=$(date +%s)
log "T_SAFE_TIMESTAMP=$T_SAFE_TIMESTAMP T_SAFE_EPOCH=$T_SAFE_EPOCH"
log "AFTER_EVENTS=$AFTER_CNT T_CRASH_EPOCH=$T_CRASH_EPOCH (destructive DELETE executed)"
# stop source cleanly to snapshot state (real crash tested in STEP 10)
pg_ctl -D "$DATA" -m immediate stop >> "$FULL" 2>&1
log "source instance stopped rc=$?"

# ------------------------------------------------------------------ STEP 5
step "STEP 5: prepare PITR restore instance on 5439"
if [ -d "$REST" ]; then rm -rf "$REST"; fi
cp -a "$BASE" "$REST"
# recovery target = safe point captured after backup-consistency and before DELETE
TARGET_TS="$T_SAFE_TIMESTAMP"
log "RECOVERY_TARGET=$TARGET_TS (safe point, after basebackup consistency, before DELETE)"
cat >> "$REST/postgresql.conf" <<EOF
port = $RPG
restore_command = 'cp $ARCH/%f %p'
recovery_target_time = '$TARGET_TS'
recovery_target_action = 'promote'
EOF
# pg_basebackup -R leaves standby.signal; keeping it alongside recovery.signal makes
# the node an infinite standby waiting for WAL instead of promoting at target time.
rm -f "$REST/standby.signal"
: > "$EVID/s4-06-pitr-recovery.log"
pg_ctl -D "$REST" -l "$EVID/s4-06-pitr-recovery.log" start >> "$FULL" 2>&1
log "restore start rc=$?"
# wait for promote (recovery.signal removed) up to 60s
for i in $(seq 1 60); do
  if ! pg_isready -h "$PGH" -p "$RPG" >/dev/null 2>&1; then sleep 1; continue; fi
  if [ ! -f "$REST/recovery.signal" ]; then break; fi
  sleep 1
done
READY_EPOCH=$(date +%s)
promoted=$([ ! -f "$REST/recovery.signal" ] && echo true || echo false)
log "RESTORE_READY promoted=$promoted rc_pg_isready=$(pg_isready -h $PGH -p $RPG >/dev/null 2>&1; echo $?) T_READY_EPOCH=$READY_EPOCH"
check "PITR promoted within 60s" "$promoted" "true"
tail -25 "$EVID/s4-06-pitr-recovery.log"

# ------------------------------------------------------------------ STEP 6
step "STEP 6: consistency + permission checks on restored instance"
RURL="postgresql://m2_admin@${PGH}:${RPG}/m2s4?sslmode=disable"
rsql(){ psql "$RURL" -v ON_ERROR_STOP=1 -tAc "$1" 2>/dev/null | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'; }
# hard gate: restored node must have promoted out of recovery (read-write)
in_recovery=$(rsql "SELECT pg_is_in_recovery()")
log "pg_is_in_recovery=$in_recovery (must be false for a usable restore)"
# psql -tAc renders boolean false as 'f'
check "restored node promoted to read-write" "$in_recovery" "f"
rest_events=$(rsql "SELECT count(*) FROM m2.event_record")
t1_events=$(rsql "SELECT count(*) FROM m2.event_record WHERE task_id='$T1'")
log "restored_events=$rest_events baseline_events=$BASELINE_CNT t1_events=$t1_events"
check "baseline DELETE undone by PITR (T1 events back)" "$([ "$t1_events" -ge 2 ] && echo true || echo false)" "true"
# permission baseline: app role still has no direct table access
app_direct=$(psql "postgresql://m2_app2@${PGH}:${RPG}/m2s4?sslmode=disable" -tAc "SELECT count(*) FROM m2.event_record" 2>&1 | grep -ci 'permission denied' || true)
log "app_direct_table_select_denied=$app_direct"
check "app role denied direct table read after restore" "$app_direct" "1"
# controlled function callable
fn=$(rsql "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.proname IN ('create_task_tx','write_task_event','orphan_cleanup_decision')")
check "3 controlled functions survive restore" "$fn" "3"

# ------------------------------------------------------------------ STEP 7
step "STEP 7: RPO / RTO wall-clock measurement"
# RPO: last archived baseline txn was at T0 (forced switch); destructive crash at T_CRASH.
# Data loss window = T_CRASH - T0. If > 5min the archive_timeout guarantee failed.
RPO_SEC=$((T_CRASH_EPOCH - T0_EPOCH))
RTO_SEC=$((READY_EPOCH - T_CRASH_EPOCH))
RPO_MIN=$(python3 -c "print(f'{$RPO_SEC/60:.2f}')")
RTO_MIN=$(python3 -c "print(f'{$RTO_SEC/60:.2f}')")
log "RPO_SEC=$RPO_SEC RPO_MIN=$RPO_MIN (target <=5)"
log "RTO_SEC=$RTO_SEC RTO_MIN=$RTO_MIN (target <=30)"
check "RPO <= 5 min" "$([ "$RPO_SEC" -le 300 ] && echo true || echo false)" "true"
check "RTO <= 30 min" "$([ "$RTO_SEC" -le 1800 ] && echo true || echo false)" "true"

# ------------------------------------------------------------------ STEP 8
step "STEP 8: projection rebuild on restored instance"
before_seq=$(rsql "SELECT coalesce(max(applied_seq),0) FROM m2.task_projection")
# corrupt one task's projection, then rebuild from event tail (same pattern as S3 STEP 9)
rsql "UPDATE m2.task_projection SET current_status='CORRUPT', applied_seq=0 WHERE task_id='$T1';" >/dev/null 2>&1
corrupt_seq=$(rsql "SELECT applied_seq FROM m2.task_projection WHERE task_id='$T1'")
rsql "INSERT INTO m2.task_projection(task_id,current_status,applied_seq,updated_at) SELECT task_id,new_status,task_seq,now() FROM (SELECT task_id,new_status,task_seq,row_number() OVER (PARTITION BY task_id ORDER BY task_seq DESC) rn FROM m2.event_record WHERE task_id='$T1') e WHERE rn=1 ON CONFLICT(task_id) DO UPDATE SET current_status=EXCLUDED.current_status, applied_seq=EXCLUDED.applied_seq, updated_at=EXCLUDED.updated_at;" >/dev/null 2>&1
after_seq=$(rsql "SELECT applied_seq FROM m2.task_projection WHERE task_id='$T1'")
max_evt=$(rsql "SELECT max(task_seq) FROM m2.event_record WHERE task_id='$T1'")
log "projection before=$before_seq corrupted=$corrupt_seq rebuilt=$after_seq max_event_seq_t1=$max_evt"
check "projection rebuilt to event tail" "$after_seq" "$max_evt"
check "projection differs from corrupted state" "$([ "$after_seq" != "$corrupt_seq" ] && echo true || echo false)" "true"

# ------------------------------------------------------------------ STEP 9
step "STEP 9: crash recovery on restored instance (kill -9 + restart)"
pid=$(head -1 "$REST/postmaster.pid" 2>/dev/null | tr -d ' ')
log "postmaster pid=$pid (from postmaster.pid)"
if [ -n "$pid" ]; then kill -9 "$pid" 2>/dev/null; fi
sleep 2
# clear stale pid then restart
rm -f "$REST/postmaster.pid"
pg_ctl -D "$REST" -l "$EVID/s4-07-crash-restart.log" start >> "$FULL" 2>&1
crc=$?
log "crash restart rc=$crc"
check "instance up after crash" "$(pg_isready -h $PGH -p $RPG >/dev/null 2>&1 && echo true || echo false)" "true"
post_crash=$(rsql "SELECT count(*) FROM m2.event_record")
log "post_crash_events=$post_crash"
check "committed data survived crash" "$([ "$post_crash" -ge "$BASELINE_CNT" ] && echo true || echo false)" "true"

# ------------------------------------------------------------------ STEP 10
step "STEP 10: final summary"
log "FAILS=$FAILS RESULT=$RESULT"
log "S4_DRYRUN_RESULT=$RESULT"
# stop restore instance to leave clean state
pg_ctl -D "$REST" -m fast stop >> "$FULL" 2>&1 || true
echo "$RESULT"
