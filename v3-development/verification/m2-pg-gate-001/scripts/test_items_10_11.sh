#!/bin/zsh
# M2 门禁 —— 项 10（备份与时间点恢复 PITR）、项 11（主节点 fencing 演练）
set -u
GATE=/tmp/asb-github/v3-development/verification/m2-pg-gate-001
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
export PGDATA=/tmp/asb-pg-gate-001
PRIMARY=5433
P() { psql -h 127.0.0.1 -p $PRIMARY -U m2_admin -d m2gate -v ON_ERROR_STOP=1 "$@"; }
L=$GATE/logs
mkdir -p /tmp/pg-gate-archive

echo "=== 配置归档 + wal_log_hints 并重启 ===" | tee $L/item-10.log
P -c "ALTER SYSTEM SET archive_mode='on'" -c "ALTER SYSTEM SET archive_command='test ! -f /tmp/pg-gate-archive/%f && cp %p /tmp/pg-gate-archive/%f'" -c "ALTER SYSTEM SET wal_log_hints='on'" >> $L/item-10.log 2>&1
pg_ctl -D $PGDATA restart -o "-p $PRIMARY" -l /tmp/asb-pg-gate-001-pg.log >> $L/item-10.log 2>&1 && echo CONFIG_OK
P -tAc "SHOW archive_mode; SHOW wal_log_hints" >> $L/item-10.log 2>&1

echo "=== ITEM 10: 备份与时间点恢复（PITR）===" | tee -a $L/item-10.log
P << 'SQL' >> $L/item-10.log 2>&1
CREATE TABLE IF NOT EXISTS m2.pitr_marker(ts timestamptz, tag text);
INSERT INTO m2.pitr_marker(ts, tag) VALUES (now(), 'BEFORE_BACKUP');
SELECT pg_switch_wal();
SQL
rm -rf /tmp/pg-gate-bk && pg_basebackup -h 127.0.0.1 -p $PRIMARY -U m2_admin -D /tmp/pg-gate-bk -Fp -Xs -P >> $L/item-10.log 2>&1 && echo BACKUP_OK
# 基线后：写入 marker A（目标恢复点）→ 切 WAL 归档 → 写入 marker B（不应出现在恢复点）
P << 'SQL' >> $L/item-10.log 2>&1
INSERT INTO m2.pitr_marker(ts, tag) VALUES (now(), 'MARKER_A_KEEP');
SELECT pg_switch_wal();
SQL
sleep 2
TARGET_TS=$(P -tAc "SELECT clock_timestamp() + interval '0.5 seconds'")
P << 'SQL' >> $L/item-10.log 2>&1
INSERT INTO m2.pitr_marker(ts, tag) VALUES (now(), 'MARKER_B_EXCLUDE');
SELECT pg_switch_wal();
SQL
sleep 3
echo "TARGET_TS=$TARGET_TS" | tee -a $L/item-10.log
# 建恢复集群
rm -rf /tmp/pg-gate-pitr && cp -a /tmp/pg-gate-bk /tmp/pg-gate-pitr
touch /tmp/pg-gate-pitr/recovery.signal
cat >> /tmp/pg-gate-pitr/postgresql.auto.conf << CONF
restore_command = 'cp /tmp/pg-gate-archive/%f %p'
recovery_target_time = '$TARGET_TS'
recovery_target_action = 'promote'
CONF
pg_ctl -D /tmp/pg-gate-pitr -o "-p 5434" -l $L/pitr-recovery.log start >> $L/item-10.log 2>&1 && echo PITR_STARTED
sleep 3
psql -h 127.0.0.1 -p 5434 -U m2_admin -d m2gate -tAc "SELECT tag FROM m2.pitr_marker ORDER BY ts" > $L/pitr-result.txt 2>&1
cat $L/pitr-result.txt | tee -a $L/item-10.log
psql -h 127.0.0.1 -p 5434 -U m2_admin -d m2gate -tAc "SELECT count(*) FROM m2.event_record" >> $L/item-10.log 2>&1
grep -q "MARKER_A_KEEP" $L/pitr-result.txt && ! grep -q "MARKER_B_EXCLUDE" $L/pitr-result.txt && \
  psql -h 127.0.0.1 -p 5434 -U m2_admin -d m2gate -tAc "SELECT count(*) FROM m2.event_record" | grep -qv "^0$" && \
  echo "ITEM10: PASS (PITR restored to target time: A kept, B excluded, event history intact)" | tee -a $L/item-10.log || \
  echo "ITEM10: FAIL" | tee -a $L/item-10.log
pg_ctl -D /tmp/pg-gate-pitr stop >> $L/item-10.log 2>&1

echo "=== ITEM 11: 主节点 fencing 演练（流复制→故障切换→旧主隔离）===" | tee $L/item-11.log
P -c "CREATE ROLE replicator WITH REPLICATION LOGIN" >> $L/item-11.log 2>&1
grep -q "127.0.0.1/32.*trust" $PGDATA/pg_hba.conf || echo "host replication replicator 127.0.0.1/32 trust" >> $PGDATA/pg_hba.conf
pg_ctl -D $PGDATA reload >> $L/item-11.log 2>&1
rm -rf /tmp/pg-gate-standby && pg_basebackup -h 127.0.0.1 -p $PRIMARY -U replicator -D /tmp/pg-gate-standby -Fp -Xs -P -R >> $L/item-11.log 2>&1 && echo STANDBY_BACKUP_OK
sed -i '' "s/port=[0-9]*/port=$PRIMARY/" /tmp/pg-gate-standby/postgresql.auto.conf
pg_ctl -D /tmp/pg-gate-standby -o "-p 5435" -l $L/standby.log start >> $L/item-11.log 2>&1 && echo STANDBY_STARTED
sleep 3
# 流复制验证：主写入 → 备可读
P -c "INSERT INTO m2.pitr_marker(ts, tag) VALUES (now(), 'STREAM_TEST')" >> $L/item-11.log 2>&1
sleep 2
S1=$(psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate -tAc "SELECT count(*) FROM m2.pitr_marker WHERE tag='STREAM_TEST'")
# 备库只读验证
psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate -c "INSERT INTO m2.pitr_marker(tag) VALUES ('SHOULD_FAIL')" >> $L/item-11.log 2>&1; R_RO=$?
[ "$S1" = "1" ] && [ $R_RO -ne 0 ] && echo "streaming replication verified; standby read-only enforced" | tee -a $L/item-11.log
# 故障切换：提升备库为新主
pg_ctl -D /tmp/pg-gate-standby promote >> $L/item-11.log 2>&1 && echo PROMOTED
sleep 2
TL_NEW=$(psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate -tAc "SELECT timeline_id FROM pg_control_checkpoint()")
TL_OLD=$(psql -h 127.0.0.1 -p $PRIMARY -U m2_admin -d m2gate -tAc "SELECT timeline_id FROM pg_control_checkpoint()")
echo "timeline new-primary(5435)=$TL_NEW old-primary($PRIMARY)=$TL_OLD" | tee -a $L/item-11.log
# 新主接受权威写入
psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate -c "INSERT INTO m2.pitr_marker(ts, tag) VALUES (now(), 'POST_FAILOVER_NEW_PRIMARY')" >> $L/item-11.log 2>&1 && echo "new primary accepts writes" | tee -a $L/item-11.log
# 旧主本地仍可写（分裂窗口，如实记录）
psql -h 127.0.0.1 -p $PRIMARY -U m2_admin -d m2gate -c "INSERT INTO m2.pitr_marker(ts, tag) VALUES (now(), 'OLD_PRIMARY_DIVERGENT')" >> $L/item-11.log 2>&1 && echo "old primary local write documented (pre-fence split-brain window)" | tee -a $L/item-11.log
# FENCE：停止旧主 → 拒绝一切写入
pg_ctl -D $PGDATA stop >> $L/item-11.log 2>&1 && echo "old primary FENCED (stopped)"
psql -h 127.0.0.1 -p $PRIMARY -U m2_admin -d m2gate -c "SELECT 1" >> $L/item-11.log 2>&1; R_FENCED=$?
[ $R_FENCED -ne 0 ] && echo "fenced old primary rejects all connections/writes" | tee -a $L/item-11.log
# 旧主回接：pg_rewind 对齐新主时间线 → 分裂写入被丢弃
pg_ctl -D $PGDATA start -o "-p $PRIMARY" -l /tmp/asb-pg-gate-001-pg.log >> $L/item-11.log 2>&1
pg_ctl -D $PGDATA stop -m fast >> $L/item-11.log 2>&1
pg_rewind --source-server="host=127.0.0.1 port=5435 user=m2_admin dbname=m2gate" --target-pgdata=$PGDATA >> $L/item-11.log 2>&1 && echo REWOUND
touch $PGDATA/standby.signal
cat >> $PGDATA/postgresql.auto.conf << CONF
primary_conninfo = 'host=127.0.0.1 port=5435 user=replicator application_name=old_master_rejoin'
CONF
pg_ctl -D $PGDATA -o "-p $PRIMARY" -l /tmp/asb-pg-gate-001-pg.log start >> $L/item-11.log 2>&1 && echo OLD_PRIMARY_REJOINED_AS_STANDBY
sleep 3
# 验证：旧主作为 standby 从新主复制；其本地分裂写入已被 rewind 丢弃
D1=$(psql -h 127.0.0.1 -p $PRIMARY -U m2_admin -d m2gate -tAc "SELECT count(*) FROM m2.pitr_marker WHERE tag='POST_FAILOVER_NEW_PRIMARY'")
D2=$(psql -h 127.0.0.1 -p $PRIMARY -U m2_admin -d m2gate -tAc "SELECT count(*) FROM m2.pitr_marker WHERE tag='OLD_PRIMARY_DIVERGENT'")
TL_NOW=$(psql -h 127.0.0.1 -p $PRIMARY -U m2_admin -d m2gate -tAc "SELECT timeline_id FROM pg_control_checkpoint()")
RO=$(psql -h 127.0.0.1 -p $PRIMARY -U m2_admin -d m2gate -tAc "SELECT pg_is_in_recovery()")
echo "rejoined-as-standby: in_recovery=$RO timeline=$TL_NOW new_primary_marker_seen=$D1 divergent_write_survived=$D2" | tee -a $L/item-11.log
[ "$RO" = "t" ] && [ "$D1" = "1" ] && [ "$D2" = "0" ] && \
  echo "ITEM11: PASS (failover promoted new primary on timeline $TL_NEW; old primary fenced; rejoin via pg_rewind discarded divergent writes; old master cannot continue as authoritative writer)" | tee -a $L/item-11.log || \
  echo "ITEM11: FAIL (ro=$RO tl=$TL_NOW d1=$D1 d2=$D2)" | tee -a $L/item-11.log
