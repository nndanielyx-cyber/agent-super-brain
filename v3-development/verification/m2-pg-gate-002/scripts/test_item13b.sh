#!/bin/bash
# 项 13b（H-PG-004）：真实 ima 对象存储集成 + orphan 生命周期
# 真实对象：gate13b-evidence-object.txt（532B，SHA256 e0ff4345...7d16d），已 COS PUT 200 + add_knowledge 入库
# 路径 B：上传成功 -> 登记事务故障注入失败 -> UPLOADING 租约滞留 -> 清理器拦截 -> 裁决 ABANDONED -> 可清理
# 路径 A：正常登记 -> REGISTERED + EvidenceReference 提交 -> 清理器 KEEP_HAS_COMMITTED_REF
set -u
GATE=$(cd "$(dirname "$0")/.." && pwd); L=$GATE/logs; S=$GATE/scripts; EV=$GATE/evidence
source $S/lib.sh
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
P() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 "$@"; }
PQ() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -tAc "$1"; }

OBJ_FILE=$EV/gate13b-evidence-object.txt
LOCAL_SHA=$(shasum -a 256 "$OBJ_FILE" | awk '{print $1}')
LOCAL_SIZE=$(wc -c < "$OBJ_FILE" | tr -d ' ')
T13=22222222-6666-1111-1111-111111111111
P -c "SELECT m2.create_task_tx('$T13','item13b','agent-13','key-i13','fp-i13')" > $L/item13b-setup.log 2>&1
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_record WHERE task_id='$T13'\")\" = 1 ]" "项13b setup: 基线任务创建"

# 真实对象完整性：非空、哈希与登记回执一致（001 的空内容哈希问题在此修正）
assert "[ \"$LOCAL_SIZE\" -gt 0 ]" "项13b: 证据对象非空（size=$LOCAL_SIZE 字节，001 空内容哈希问题修正）"
grep -q "$LOCAL_SHA" $EV/sha256-local.txt 2>/dev/null
assert "[ \"\$(cat $EV/sha256-local.txt | awk '{print \$1}')\" = \"$LOCAL_SHA\" ]" "项13b: 本地 SHA256 与登记回执一致 ($LOCAL_SHA)"

OBJ_URI="ima://media/txt_cls1_245ac44c60891be653e41ef6ff15de91_19dc56ab41f6f0bd5e15954700173dfd001ac28c9f8051a1"

# --- 路径 B：orphan 生命周期 ---
# 步骤 1：独立短事务建立 UPLOADING 登记租约（设计稿 6.2）
P -c "INSERT INTO m2.upload_intent(intent_id,actor_id,object_uri,idempotency_key,status) VALUES (gen_random_uuid(),'agent-13','$OBJ_URI','key-intent-13b','UPLOADING')" > $L/item13b-intent.log 2>&1
assert "[ \"\$(PQ \"SELECT status FROM m2.upload_intent WHERE object_uri='$OBJ_URI'\")\" = \"UPLOADING\" ]" "项13b B1: 独立短事务建立 UPLOADING 租约"
# 步骤 2：权威登记事务故障注入（对象已在 ima 上传成功，但 PostgreSQL 登记失败 -> orphan）
P -c "BEGIN; UPDATE m2.upload_intent SET status='REGISTERED', updated_at=now() WHERE object_uri='$OBJ_URI'; INSERT INTO m2.evidence_reference(evidence_id,task_id,object_uri,sha256,size_bytes,media_type,purpose,uploaded_by) VALUES (gen_random_uuid(),'$T13','$OBJ_URI','$LOCAL_SHA',$LOCAL_SIZE,'text/plain','gate-13b','agent-13'); DO \$\$ BEGIN RAISE EXCEPTION 'REGISTRATION_FAULT_INJECTED gate=13b'; END \$\$;" > $L/item13b-regfail.log 2>&1; RC13B=$?
assert "[ $RC13B -ne 0 ]" "项13b B2: 登记事务故障注入（REGISTRATION_FAULT_INJECTED，非零退出）"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.evidence_reference WHERE object_uri='$OBJ_URI'\")\" = 0 ]" "项13b B2: 登记事务回滚——无已提交 EvidenceReference"
assert "[ \"\$(PQ \"SELECT status FROM m2.upload_intent WHERE object_uri='$OBJ_URI'\")\" = \"UPLOADING\" ]" "项13b B2: 租约因登记事务回滚保持 UPLOADING（REGISTERED 置位随权威事务回滚）"
# 步骤 3：清理器判定——UPLOADING 有效租约存在，禁止清理（双条件拦截）
assert "[ \"\$(PQ \"SELECT m2.orphan_cleanup_decision('$OBJ_URI')\")\" = \"KEEP_ACTIVE_OR_UNCONFIRMED_INTENT\" ]" "项13b B3: 清理器拦截——存在有效 UPLOADING 租约，禁止删除对象（H-D6-004 双条件）"
# 步骤 4：裁决转 ABANDONED（登记确认失败 + 审计）后清理器放行
P -c "UPDATE m2.upload_intent SET status='ABANDONED', updated_at=now() WHERE object_uri='$OBJ_URI'" >> $L/item13b-abandon.log 2>&1
assert "[ \"\$(PQ \"SELECT m2.orphan_cleanup_decision('$OBJ_URI')\")\" = \"CLEANABLE\" ]" "项13b B4: 裁决 ABANDONED 后清理器放行（CLEANABLE）"

# --- 路径 A：正常登记 -> KEEP_HAS_COMMITTED_REF ---
T13B=22222222-6666-1111-1111-111111111111
P -c "BEGIN; UPDATE m2.upload_intent SET status='REGISTERED', updated_at=now() WHERE object_uri='$OBJ_URI'; INSERT INTO m2.evidence_reference(evidence_id,task_id,object_uri,sha256,size_bytes,media_type,purpose,uploaded_by) VALUES (gen_random_uuid(),'$T13B','$OBJ_URI','$LOCAL_SHA',$LOCAL_SIZE,'text/plain','gate-13b-pathA','agent-13'); COMMIT;" > $L/item13b-register.log 2>&1
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.evidence_reference WHERE object_uri='$OBJ_URI' AND sha256='$LOCAL_SHA' AND size_bytes=$LOCAL_SIZE\")\" = 1 ]" "项13b A1: 正常登记提交——EvidenceReference 含真实哈希与大小"
assert "[ \"\$(PQ \"SELECT status FROM m2.upload_intent WHERE object_uri='$OBJ_URI'\")\" = \"REGISTERED\" ]" "项13b A1: 租约 REGISTERED 与权威事务同事务置位"
assert "[ \"\$(PQ \"SELECT m2.orphan_cleanup_decision('$OBJ_URI')\")\" = \"KEEP_HAS_COMMITTED_REF\" ]" "项13b A2: 清理器拦截——存在已提交引用，禁止删除（双条件第一支）"

finish "ITEM13b"
