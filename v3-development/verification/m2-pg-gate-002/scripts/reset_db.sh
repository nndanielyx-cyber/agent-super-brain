#!/bin/bash
# 测试库重置（仅 m2gate2 测试库，非生产）：清空业务表，保证每轮重跑幂等
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 -q << 'SQL'
TRUNCATE m2.transactional_outbox, m2.upload_intent, m2.evidence_reference,
         m2.idempotency_record, m2.task_projection, m2.event_record, m2.task_record CASCADE;
SQL
echo "RESET_OK"
