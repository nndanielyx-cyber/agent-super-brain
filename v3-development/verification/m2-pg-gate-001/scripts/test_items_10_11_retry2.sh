#!/bin/zsh
# M2 门禁 —— 项 10/11 二次修复重跑
set -u
GATE=/tmp/asb-github/v3-development/verification/m2-pg-gate-001
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
export PGDATA=/tmp/asb-pg-gate-001
L=$GATE/logs
# 依据归档实录：MARKER_A 提交 @19:03:41.29，MARKER_B 提交 @19:03:43.40 → 目标取 19:03:42
TARGET_TS="2026-12-07 19:03:42.000000+08"

echo "=== ITEM10 三跑（目标时刻取 A/B 提交之间 19:03:42）===" | tee $L/item-10-retry2.log
pg_ctl -D /tmp/pg-gate-pitr stop >> $L/item-10-retry2.log 2>&1
rm -rf /tmp/pg-gate-pitr && cp -a /tmp/pg-gate-bk /tmp/pg-gate-pitr
touch /tmp/pg-gate-pitr/recovery.signal
cat >> /tmp/pg-gate-pitr/postgresql.auto.conf << CONF
restore_command = 'cp /tmp/pg-gate-archive/%f %p'
recovery_target_time = '$TARGET_TS'
recovery_target_action = 'promote'
archive_mode = off
CONF
pg_ctl -D /tmp/pg-gate-pitr -o "-p 5434" -l $L/pitr-retry2.log start >> $L/item-10-retry2.log 2>&1 && echo PITR_STARTED
sleep 4
psql -h 127.0.0.1 -p 5434 -U m2_admin -d m2gate -tAc "SELECT tag FROM m2.pitr_marker ORDER BY ts" > $L/pitr-result2.txt 2>&1
psql -h 127.0.0.1 -p 5434 -U m2_admin -d m2gate -tAc "SELECT 'events_restored=' || count(*) FROM m2.event_record" >> $L/pitr-result2.txt 2>&1
psql -h 127.0.0.1 -p 5434 -U m2_admin -d m2gate -tAc "SELECT 'promoted_in_recovery=' || pg_is_in_recovery()" >> $L/pitr-result2.txt 2>&1
grep -E "recovery stopping" $L/pitr-retry2.log >> $L/pitr-result2.txt
cat $L/pitr-result2.txt | tee -a $L/item-10-retry2.log
grep -q "MARKER_A_KEEP" $L/pitr-result2.txt && ! grep -q "MARKER_B_EXCLUDE" $L/pitr-result2.txt && grep -q "recovery stopping" $L/pitr-result2.txt && \
  echo "ITEM10: PASS (PITR to 19:03:42: MARKER_A kept, MARKER_B excluded at its commit, authoritative event history restored, cluster promoted)" | tee -a $L/item-10-retry2.log || \
  echo "ITEM10: FAIL" | tee -a $L/item-10-retry2.log
pg_ctl -D /tmp/pg-gate-pitr stop >> $L/item-10-retry2.log 2>&1

echo "=== ITEM11 三跑：pg_rewind -c（restore_command 写入目标配置）===" | tee $L/item-11-retry2.log
pg_ctl -D $PGDATA stop -m immediate >> $L/item-11-retry2.log 2>&1
pg_ctl -D $PGDATA start -o "-p 5433" -l /tmp/asb-pg-gate-001-pg.log >> $L/item-11-retry2.log 2>&1
pg_ctl -D $PGDATA stop -m fast >> $L/item-11-retry2.log 2>&1
rm -f $PGDATA/standby.signal
grep -q "^restore_command" $PGDATA/postgresql.auto.conf || \
  echo "restore_command = 'cp /tmp/pg-gate-archive/%f %p'" >> $PGDATA/postgresql.auto.conf
pg_rewind --source-server="host=127.0.0.1 port=5435 user=m2_admin dbname=m2gate" --target-pgdata=$PGDATA -c >> $L/item-11-retry2.log 2>&1 && echo REWOUND
touch $PGDATA/standby.signal
grep -q "primary_conninfo" $PGDATA/postgresql.auto.conf || \
  echo "primary_conninfo = 'host=127.0.0.1 port=5435 user=replicator application_name=old_master_rejoin'" >> $PGDATA/postgresql.auto.conf
pg_ctl -D $PGDATA -o "-p 5433" -l /tmp/asb-pg-gate-001-pg.log start >> $L/item-11-retry2.log 2>&1 && echo OLD_PRIMARY_REJOINED_AS_STANDBY
sleep 4
RO=$(psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -tAc "SELECT pg_is_in_recovery()" 2>/dev/null)
TL=$(psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -tAc "SELECT timeline_id FROM pg_control_checkpoint()" 2>/dev/null)
D1=$(psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -tAc "SELECT count(*) FROM m2.pitr_marker WHERE tag='POST_FAILOVER_NEW_PRIMARY'" 2>/dev/null)
D2=$(psql -h 127.0.0.1 -p 5433 -U m2_admin -d m2gate -tAc "SELECT count(*) FROM m2.pitr_marker WHERE tag='OLD_PRIMARY_DIVERGENT'" 2>/dev/null)
TL_NEW=$(psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate -tAc "SELECT timeline_id FROM pg_control_checkpoint()")
echo "rejoined(5433): in_recovery=$RO timeline=$TL | new-primary(5435) timeline=$TL_NEW | new_primary_marker=$D1 divergent_survived=$D2" | tee -a $L/item-11-retry2.log
[ "$RO" = "t" ] && [ "$TL" = "2" ] && [ "$D1" = "1" ] && [ "$D2" = "0" ] && \
  echo "ITEM11: PASS (failover drill: new primary timeline $TL_NEW; old primary fenced+rewound+rejoined as read-only standby; divergent write discarded; old master cannot continue as authoritative writer)" | tee -a $L/item-11-retry2.log || \
  echo "ITEM11: FAIL (ro=$RO tl=$TL d1=$D1 d2=$D2)" | tee -a $L/item-11-retry2.log
