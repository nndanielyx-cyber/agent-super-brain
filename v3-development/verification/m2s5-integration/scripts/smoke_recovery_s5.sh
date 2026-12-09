#!/usr/bin/env bash
# DS-RV-S5-001 R3 补证：S5 集成面下最小恢复冒烟（真实 PITR）。
# 独立实例 5442(源,开归档) -> basebackup -> TRUNCATE 灾难 -> PITR 恢复 5441 -> 一致性+权限核验。
# 全程复用 S4 已审做法：删 standby.signal / recovery_target_action=promote / boolean=f 判据。
# 边界：只碰 5442/5441 与 /tmp/asb-pg-s5-smoke*；不碰 5433/5435/5436/5437/5438/5439/5440。
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MIG="$ROOT/migrations"
EVID="${S5_EVID_DIR:-$ROOT/evidence}/run-03"
mkdir -p "$EVID"
PGH=127.0.0.1 PGP=5442 RPG=5441 PGU=m2_admin DB=m2s5
DATA=/tmp/asb-pg-s5-smoke-src
ARCH=/tmp/asb-pg-s5-smoke-archive
BASE=/tmp/asb-pg-s5-smoke-base
REST=/tmp/asb-pg-s5-smoke-restore
FULL="$EVID/s5-recovery-smoke.log"
: > "$FULL"
log(){ echo "$@" | tee -a "$FULL"; }
step(){ log ""; log "=== $* ==="; }
check(){ local d="$1" a="$2" e="$3"; if [ "$a" = "$e" ]; then log "  PASS: $d"; else log "  FAIL: $d (actual=[$a] expected=[$e])"; FAILS=$((FAILS+1)); RESULT=FAIL; fi; }
check_pred(){ local d="$1" t="$2"; if [ "$t" = "true" ]; then log "  PASS: $d"; else log "  FAIL: $d"; FAILS=$((FAILS+1)); RESULT=FAIL; fi; }
adm(){ psql "postgresql://$PGU@${PGH}:${PGP}/${DB}?sslmode=disable" -v ON_ERROR_STOP=1 -Atc "$1" 2>/dev/null | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'; }
rsql(){ psql "postgresql://$PGU@${PGH}:${RPG}/${DB}?sslmode=disable" -v ON_ERROR_STOP=1 -Atc "$1" 2>/dev/null | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'; }
RESULT=PASS FAILS=0
log "=== S5 RECOVERY SMOKE META (DS-RV-S5-001 R3) ==="
log "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
log "PG=$(pg_ctl --version) MIGRATE=$(migrate -version 2>&1)"
log "SRC=$PGP RESTORE=$RPG EVID=$EVID"
log "NOTE: S4 full drill @ commit 4d811df (rerun-03); this smoke verifies S5 integration surface recovery still works."

step "STEP 0: teardown smoke-owned artifacts only (5442/5441)"
for p in "$PGP" "$RPG"; do
  if pg_isready -h "$PGH" -p "$p" >/dev/null 2>&1; then
    dd=$( [ "$p" = "$PGP" ] && echo "$DATA" || echo "$REST" )
    pg_ctl -D "$dd" -m immediate stop >>"$FULL" 2>&1
  fi
done
for d in "$DATA" "$ARCH" "$BASE" "$REST"; do [ -d "$d" ] && rm -rf "$d"; done
mkdir -p "$ARCH"
log "teardown done"

step "STEP 1: initdb 5442 with WAL archiving + migrate foundation"
initdb -D "$DATA" -U "$PGU" -A trust --no-instructions >>"$FULL" 2>&1
cat >> "$DATA/postgresql.conf" <<EOF
listen_addresses = '127.0.0.1'
port = $PGP
wal_level = replica
archive_mode = on
archive_command = 'test ! -f $ARCH/%f && cp %p $ARCH/%f'
archive_timeout = 60
max_wal_senders = 10
EOF
pg_ctl -D "$DATA" -l "$EVID/smoke-src-postgres.log" start >>"$FULL" 2>&1
rc=$?; log "initdb+start rc=$rc"
[ $rc -eq 0 ] || { log "S5_RECOVERY_SMOKE_RESULT=FAIL"; exit 1; }
check "archive_mode=on" "$(psql -h $PGH -p $PGP -U $PGU -d postgres -tAc 'SHOW archive_mode')" "on"
psql -h "$PGH" -p "$PGP" -U "$PGU" -d postgres -v ON_ERROR_STOP=1 -q -c "CREATE DATABASE $DB;" >>"$FULL" 2>&1
bash "$ROOT/scripts/verify_checksum.sh" > "$EVID/smoke-checksum.log" 2>&1
ck=$(grep -c 'OK' "$EVID/smoke-checksum.log")
check "migration foundation 8/8 OK" "$ck" "8"
migrate -path "$MIG" -database "postgresql://$PGU@${PGH}:${PGP}/${DB}?sslmode=disable" up > "$EVID/smoke-migrate.log" 2>&1
check "migrate up rc=0" "$?" "0"

step "STEP 2: baseline writes (3 events via controlled function)"
T1=aaaa1111-2222-3333-4444-555555555501
adm "SELECT m2.create_task_tx('$T1','s5 smoke','agent-s5','ck-smoke-1','FP-SMOKE-1')" > "$EVID/smoke-create.log" 2>&1
adm "SELECT m2.write_task_event('submit_task','$T1','agent-s5','ck-smoke-2','FP-SMOKE-2','TASK_SUBMITTED','{}','SUBMITTED',1)" > "$EVID/smoke-write.log" 2>&1
base=$(adm "SELECT count(*) FROM m2.event_record")
log "baseline_events=$base"
check "baseline events = 2" "$base" "2"
# force WAL archive of baseline
adm "SELECT pg_switch_wal()" >/dev/null 2>&1
sleep 1
seg=$(ls "$ARCH"/0000000100000000000000* 2>/dev/null | grep -v backup | wc -l)
check_pred "WAL segments archived (>=1)" "$([ "$seg" -ge 1 ] && echo true || echo false)"

step "STEP 3: online basebackup as PITR anchor"
pg_basebackup -h "$PGH" -p "$PGP" -U "$PGU" -D "$BASE" -Fp -X stream -R > "$EVID/smoke-basebackup.log" 2>&1
check "basebackup rc=0" "$?" "0"
check_pred "backup_label present" "$([ -f "$BASE/backup_label" ] && echo true || echo false)"

step "STEP 4: safe point + destructive TRUNCATE (PITR must undo)"
# safe point after backup consistency; TRUNCATE is DDL, not blocked by event_no_delete rule
T_SAFE=$(python3 -c "import datetime;print((datetime.datetime.now()+datetime.timedelta(seconds=2)).strftime('%Y-%m-%d %H:%M:%S+08'))")
log "SAFE_POINT=$T_SAFE"
sleep 3
# CASCADE required: transactional_outbox has FK -> event_record (fail-closed on plain TRUNCATE)
adm "TRUNCATE m2.event_record CASCADE" >/dev/null 2>&1
after=$(adm "SELECT count(*) FROM m2.event_record")
log "events_after_truncate=$after"
check "destructive TRUNCATE CASCADE emptied events" "$after" "0"
adm "SELECT pg_switch_wal()" >/dev/null 2>&1
sleep 1
pg_ctl -D "$DATA" -m immediate stop >>"$FULL" 2>&1
log "source stopped (simulated disaster)"

step "STEP 5: prepare PITR restore instance 5441"
cp -a "$BASE" "$REST"
cat >> "$REST/postgresql.conf" <<EOF
port = $RPG
restore_command = 'cp $ARCH/%f %p'
recovery_target_time = '$T_SAFE'
recovery_target_action = 'promote'
EOF
# pg_basebackup -R leaves standby.signal; keeping it alongside recovery.signal = infinite standby (S4 lesson)
rm -f "$REST/standby.signal"
touch "$REST/recovery.signal"
: > "$EVID/smoke-pitr-recovery.log"
pg_ctl -D "$REST" -l "$EVID/smoke-pitr-recovery.log" start >>"$FULL" 2>&1
log "restore start rc=$?"
for i in $(seq 1 60); do
  if ! pg_isready -h "$PGH" -p "$RPG" >/dev/null 2>&1; then sleep 1; continue; fi
  if [ ! -f "$REST/recovery.signal" ]; then break; fi
  sleep 1
done
promoted=$([ ! -f "$REST/recovery.signal" ] && echo true || echo false)
check "PITR promoted within 60s" "$promoted" "true"
tail -15 "$EVID/smoke-pitr-recovery.log"

step "STEP 6: consistency + permission checks on restored instance"
in_recovery=$(rsql "SELECT pg_is_in_recovery()")
check "restored node promoted to read-write (boolean=f)" "$in_recovery" "f"
rest_events=$(rsql "SELECT count(*) FROM m2.event_record")
log "restored_events=$rest_events (baseline=$base)"
check "destructive TRUNCATE undone by PITR (events=2)" "$rest_events" "2"
fn=$(rsql "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND p.proname IN ('create_task_tx','write_task_event','orphan_cleanup_decision')")
check "3 controlled functions survive restore" "$fn" "3"
app_direct=$(psql "postgresql://m2_app2@${PGH}:${RPG}/${DB}?sslmode=disable" -tAc "SELECT count(*) FROM m2.event_record" 2>&1 | grep -ci 'permission denied' || true)
check "app role denied direct table read after restore" "$app_direct" "1"

step "STEP 7: reference S4 full drill evidence"
S4LOG="$ROOT/../m2s4-recovery/evidence/rerun-03/s4-run-full.log"
if [ -f "$S4LOG" ] && grep -q 'S4_DRYRUN_RESULT=PASS' "$S4LOG"; then
  check_pred "S4 full drill evidence present + PASS (commit 4d811df)" "true"
  grep -E 'RPO_SEC|RTO_SEC|S4_DRYRUN_RESULT' "$S4LOG" > "$EVID/s4-drill-reference.log" 2>&1
else
  log "  FAIL: S4 evidence missing"; FAILS=$((FAILS+1)); RESULT=FAIL
fi

# cleanup restore instance (keep source stopped; evidence in files)
pg_ctl -D "$REST" -m fast stop >>"$FULL" 2>&1 || true
log ""
log "S5_RECOVERY_SMOKE_RESULT=$RESULT"
log "S5_RECOVERY_SMOKE_CHECKS_FAILED=$FAILS"
log "S5_RECOVERY_SMOKE_COMPLETE"
if [ "$FAILS" -gt 0 ]; then exit 1; fi
exit 0
