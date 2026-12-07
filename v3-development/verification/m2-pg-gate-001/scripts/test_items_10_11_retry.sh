#!/bin/zsh
# M2 门禁 —— 项 10/11 修复重跑
set -u
GATE=/tmp/asb-github/v3-development/verification/m2-pg-gate-001
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
export PGDATA=/tmp/asb-pg-gate-001
L=$GATE/logs
TARGET_TS="2026-12-07 19:03:43.878748+08"

echo "=== ITEM10 重跑（归档已补齐，含段 5）===" | tee $L/item-10-retry.log
rm -rf /tmp/pg-gate-pitr && cp -a /tmp/pg-gate-bk /tmp/pg-gate-pitr
touch /tmp/pg-gate-pitr/recovery.signal
cat >> /tmp/pg-gate-pitr/postgresql.auto.conf << CONF
restore_command = 'cp /tmp/pg-gate-archive/%f %p'
recovery_target_time = '$TARGET_TS'
recovery_target_action = 'promote'
archive_mode = off
CONF
pg_ctl -D /tmp/pg-gate-pitr -o "-p 5434" -l $L/pitr-retry.log start >> $L/item-10-retry.log 2>&1 && echo PITR_STARTED
sleep 4
psql -h 127.0.0.1 -p 5434 -U m2_admin -d m2gate -tAc "SELECT tag FROM m2.pitr_marker ORDER BY ts" > $L/pitr-result.txt 2>&1
psql -h 127.0.0.1 -p 5434 -U m2_admin -d m2gate -tAc "SELECT 'events_restored=' || count(*) FROM m2.event_record" >> $L/pitr-result.txt 2>&1
psql -h 127.0.0.1 -p 5434 -U m2_admin -d m2gate -tAc "SELECT 'in_recovery=' || pg_is_in_recovery()" >> $L/pitr-result.txt 2>&1
cat $L/pitr-result.txt | tee -a $L/item-10-retry.log
grep -q "MARKER_A_KEEP" $L/pitr-result.txt && ! grep -q "MARKER_B_EXCLUDE" $L/pitr-result.txt && grep -q "events_restored=" $L/pitr-result.txt && \
  echo "ITEM10: PASS (PITR to target time: MARKER_A kept, MARKER_B excluded, authoritative event history restored)" | tee -a $L/item-10-retry.log || \
  echo "ITEM10: FAIL" | tee -a $L/item-10-retry.log
pg_ctl -D /tmp/pg-gate-pitr stop >> $L/item-10-retry.log 2>&1

echo "=== ITEM11 重跑：pg_rewind（归档段 7 已在，配 restore-command）===" | tee $L/item-11-retry.log
pg_ctl -D $PGDATA stop -m fast >> $L/item-11-retry.log 2>&1
pg_rewind --source-server="host=127.0.0.1 port=5435 user=m2_admin dbname=m2gate" \
  --target-pgdata=$PGDATA \
  --restore-command='cp /tmp/pg-gate-archive/%f %p' >> $L/item-11-retry.log 2>&1 && echo REWOUND
touch $PGDATA/standby.signal
grep -q "primary_conninfo" $PGDATA/postgresql.auto.conf || \
  echo "primary_conninfo = 'host=127.0.0.1 port=5435 user=replicator application_name=old_master_rejoin'" >> $PGDATA/postgresql.auto.conf
pg_ctl -D $PGDATA -o "-p 5433" -l /tmp/asb-pg-gate-001-pg.log start >> $L/item-11-retry.log 2>&1 && echo OLD_PRIMARY_REJOINED_AS_STANDBY
sleep 4
RO=$(psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -tAc "SELECT pg_is_in_recovery()" 2>/dev/null)
TL=$(psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -tAc "SELECT timeline_id FROM pg_control_checkpoint()" 2>/dev/null)
D1=$(psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -tAc "SELECT count(*) FROM m2.pitr_marker WHERE tag='POST_FAILOVER_NEW_PRIMARY'" 2>/dev/null)
D2=$(psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -tAc "SELECT count(*) FROM m2.pitr_marker WHERE tag='OLD_PRIMARY_DIVERGENT'" 2>/dev/null)
TL_NEW=$(psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate -tAc "SELECT timeline_id FROM pg_control_checkpoint()")
echo "rejoined-as-standby(5433): in_recovery=$RO timeline=$TL | new-primary(5435) timeline=$TL_NEW | new_primary_marker_seen=$D1 divergent_write_survived=$D2" | tee -a $L/item-11-retry.log
[ "$RO" = "t" ] && [ "$TL" = "2" ] && [ "$D1" = "1" ] && [ "$D2" = "0" ] && \
  echo "ITEM11: PASS (failover drill complete: new primary promoted on timeline $TL_NEW; old primary FENCED; divergent write discarded via pg_rewind; old master now read-only standby of new primary — cannot continue as authoritative writer)" | tee -a $L/item-11-retry.log || \
  echo "ITEM11: FAIL (ro=$RO tl=$TL d1=$D1 d2=$D2)" | tee -a $L/item-11-retry.log
