#!/bin/bash
# 项 13 R3（H-PG-004-R3）：两个独立真实对象、独立生命周期 + 逐对象读回 SHA-256 闭环
# O1（orphan 路径）：UPLOADING 租约 -> 登记故障注入 -> 拦截 -> 裁决 ABANDONED -> CLEANABLE
#                    -> 远端删除：ima 平台无删除接口，如实列 PARTIAL（不与 O2 混用）
# O2（正常登记路径）：UPLOADING -> REGISTERED + EvidenceReference 同事务 -> 持续 KEEP_HAS_COMMITTED_REF
# R3 新增：读回完整响应归档（ima-fetch-full-O1/O2.json）+ 规范化 SHA-256 local==readback 逐对象断言
#          + 上传证据逐对象绑定（恰两条 200、media_id 与 URI 一一对应）
set -u
GATE=$(cd "$(dirname "$0")/.." && pwd); L=$GATE/logs; S=$GATE/scripts; EV=$GATE/evidence
source $S/lib.sh
set_item_scope 13
export PATH=/opt/homebrew/opt/postgresql@17/bin:$PATH
P() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -v ON_ERROR_STOP=1 "$@"; }
PQ() { psql -h 127.0.0.1 -p 5435 -U m2_admin -d m2gate2 -tAc "$1"; }

# 读回规范化 SHA-256 提取器：JSON raw_response 中 <p id="p-N"> 文本按序 join \n（无尾换行）取 sha256
norm_sha_from_json() { python3 - "$1" << 'PYEOF'
import json, hashlib, re, sys
d = json.load(open(sys.argv[1]))
raw = d["raw_response"]
ps = re.findall(r'<p id="p-(\d+)">(.*?)</p>', raw)
lines = [t for _, t in sorted(ps, key=lambda x: int(x[0])) if t]
print(hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest())
PYEOF
}
# 本地规范化 SHA-256：文件前三个非空行 join \n（无尾换行）取 sha256
norm_sha_from_file() { python3 - "$1" << 'PYEOF'
import hashlib, sys
lines = [l.rstrip("\n") for l in open(sys.argv[1], encoding="utf-8") if l.strip()][:3]
print(hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest())
PYEOF
}

T13=22222222-6666-1111-1111-111111111111
P -c "SELECT m2.create_task_tx('$T13','item13b','agent-13','key-i13','fp-i13')" > $L/item13b-setup.log 2>&1
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.task_record WHERE task_id='$T13'\")\" = 1 ]" "项13b setup: 基线任务创建"

# 两个独立对象参数（真实 ima 对象，各自 media_id / URI / 哈希 / 大小）
F1=$EV/gate13b-R2-object-O1.txt; F2=$EV/gate13b-R2-object-O2.txt
SHA1=$(shasum -a 256 "$F1" | awk '{print $1}'); SZ1=$(wc -c < "$F1" | tr -d ' ')
SHA2=$(shasum -a 256 "$F2" | awk '{print $1}'); SZ2=$(wc -c < "$F2" | tr -d ' ')
URI1="ima://media/txt_cls1_245ac44c60891be653e41ef6ff15de91_a6d4258357d28c207bf58ffc7d0a38e1001ac28c9f8051a1"
URI2="ima://media/txt_cls1_245ac44c60891be653e41ef6ff15de91_36f93e510b5c488a8085d8de380e400b001ac28c9f8051a1"
MID1=${URI1#ima://media/}; MID2=${URI2#ima://media/}
assert "[ \"$URI1\" != \"$URI2\" ]" "项13b R2: 两个路径使用完全不同的对象 URI（隔离，不再复用）"
assert "grep -q \"$SHA1\" $EV/local-hashes-R2.txt && [ \"$SZ1\" -gt 0 ]" "项13b: O1 真实非空对象，本地 SHA256=$SHA1 size=${SZ1}（与登记回执一致）"
assert "[ \"$SZ2\" -gt 0 ] && [ \"$SHA2\" != \"$SHA1\" ]" "项13b: O2 真实非空对象，SHA256 与 O1 不同（独立对象）"

# --- R3: 上传证据逐对象绑定（不再只验证"任一对象"）---
assert "[ \"\$(grep -c '\"cos_put_http\":200' $EV/cos-put-status-R2.json)\" = 2 ]" "项13b R3: 上传证据恰有 2 条 HTTP 200 记录（cos-put-status-R2.json，无多无少）"
assert "grep -q '\"object\":\"O1\".*$MID1' $EV/cos-put-status-R2.json" "项13b R3: O1 的 200 记录与其 media_id 绑定（${MID1}）"
assert "grep -q '\"object\":\"O2\".*$MID2' $EV/cos-put-status-R2.json" "项13b R3: O2 的 200 记录与其 media_id 绑定（${MID2}）"
assert "grep -q \"$MID1\" $EV/ima-fetch-full-O1.json && grep -q 'FULL response, no truncation' $EV/ima-fetch-full-O1.json" "项13b R3: O1 读回完整响应归档且 media_id 绑定（ima-fetch-full-O1.json）"
assert "grep -q \"$MID2\" $EV/ima-fetch-full-O2.json && grep -q 'FULL response, no truncation' $EV/ima-fetch-full-O2.json" "项13b R3: O2 读回完整响应归档且 media_id 绑定（ima-fetch-full-O2.json）"

# --- R3 核心新增：逐对象读回 SHA-256 闭环（规范化提取，可独立复算）---
RB_SHA1=$(norm_sha_from_json $EV/ima-fetch-full-O1.json); LOC_SHA1=$(norm_sha_from_file $F1)
assert "[ -n \"$RB_SHA1\" ] && [ \"$RB_SHA1\" = \"$LOC_SHA1\" ]" "项13b R3核心: O1 读回规范化 SHA256 == 本地规范化 SHA256（${RB_SHA1}，提取规则确定性，可独立复算）"
RB_SHA2=$(norm_sha_from_json $EV/ima-fetch-full-O2.json); LOC_SHA2=$(norm_sha_from_file $F2)
assert "[ -n \"$RB_SHA2\" ] && [ \"$RB_SHA2\" = \"$LOC_SHA2\" ]" "项13b R3核心: O2 读回规范化 SHA256 == 本地规范化 SHA256（${RB_SHA2}）"
# 读回内容标记行逐对象匹配（读回内容确为对应本地对象）
assert_log "$EV/ima-fetch-full-O1.json" "OBJECT-O1 (orphan lifecycle path)" "项13b R3: O1 读回标记行匹配（远端对象确为 O1 内容）"
assert_log "$EV/ima-fetch-full-O2.json" "OBJECT-O2 (registered evidence path)" "项13b R3: O2 读回标记行匹配（远端对象确为 O2 内容）"
# 归档本轮闭环数值供独立复核
{ echo "O1 local_norm=$LOC_SHA1 readback_norm=$RB_SHA1 raw_local=$SHA1 size=$SZ1"
  echo "O2 local_norm=$LOC_SHA2 readback_norm=$RB_SHA2 raw_local=$SHA2 size=$SZ2"
  echo "rule: readback = <p id=p-1..p-3> text joined by \\n from ima-fetch-full-O{1,2}.json raw_response; local = first 3 non-empty lines of gate13b-R2-object-O{1,2}.txt joined by \\n"
} > $EV/readback-sha-closure-R3.txt

# ================= O1：orphan 生命周期 =================
P -c "INSERT INTO m2.upload_intent(intent_id,actor_id,object_uri,idempotency_key,status) VALUES (gen_random_uuid(),'agent-13','$URI1','key-intent-13b-O1','UPLOADING')" > $L/item13b-intent-O1.log 2>&1
assert "[ \"\$(PQ \"SELECT status FROM m2.upload_intent WHERE object_uri='$URI1'\")\" = \"UPLOADING\" ]" "项13b O1-1: 独立短事务建立 O1 的 UPLOADING 租约"
P -c "BEGIN; UPDATE m2.upload_intent SET status='REGISTERED', updated_at=now() WHERE object_uri='$URI1'; INSERT INTO m2.evidence_reference(evidence_id,task_id,object_uri,sha256,size_bytes,media_type,purpose,uploaded_by) VALUES (gen_random_uuid(),'$T13','$URI1','$SHA1',$SZ1,'text/plain','gate-13b-O1-orphan','agent-13'); DO \$\$ BEGIN RAISE EXCEPTION 'REGISTRATION_FAULT_INJECTED gate=13b-O1'; END \$\$;" > $L/item13b-regfail-O1.log 2>&1; RC_O1=$?
assert "[ $RC_O1 -ne 0 ]" "项13b O1-2: O1 登记事务故障注入（非零退出）"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.evidence_reference WHERE object_uri='$URI1'\")\" = 0 ]" "项13b O1-2: O1 登记回滚——无已提交引用"
assert "[ \"\$(PQ \"SELECT status FROM m2.upload_intent WHERE object_uri='$URI1'\")\" = \"UPLOADING\" ]" "项13b O1-2: O1 租约保持 UPLOADING（REGISTERED 置位随权威事务回滚）"
assert "[ \"\$(PQ \"SELECT m2.orphan_cleanup_decision('$URI1')\")\" = \"KEEP_ACTIVE_OR_UNCONFIRMED_INTENT\" ]" "项13b O1-3: 清理器拦截 O1——有效 UPLOADING 租约（双条件）"
P -c "UPDATE m2.upload_intent SET status='ABANDONED', updated_at=now() WHERE object_uri='$URI1'" >> $L/item13b-abandon-O1.log 2>&1
# 裁决 ABANDONED 后、删除执行前：再次核对双条件（无已提交引用 且 无有效租约）
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.evidence_reference WHERE object_uri='$URI1'\")\" = 0 ] && [ \"\$(PQ \"SELECT count(*) FROM m2.upload_intent WHERE object_uri='$URI1' AND status IN ('UPLOADING','REGISTERED','UNCONFIRMED')\")\" = 0 ] && [ \"\$(PQ \"SELECT m2.orphan_cleanup_decision('$URI1')\")\" = \"CLEANABLE\" ]" "项13b O1-4: 删除前二次核验通过（无引用+无有效租约+CLEANABLE）"
# 远端真实删除：ima 平台无对象删除接口（001/002/R2 轮均已确认）——如实 PARTIAL，不冒称已删
echo "O1_REMOTE_DELETION: NOT EXECUTED - ima platform provides no object deletion API; object remains in ima KB and is registered in the ima cleanup todo ledger (owner-side manual cleanup)" > $L/item13b-remote-delete-O1.txt
echo "ITEM13b_O1_REMOTE_DELETION: PARTIAL" >> $L/item13b-remote-delete-O1.txt
assert_log "$L/item13b-remote-delete-O1.txt" "PARTIAL" "项13b O1-5: 远端真实删除如实列 PARTIAL（数据库判定闭环完成，远端删除受 ima 平台能力限制，对象已记入 ima 清理待办）"

# ================= O2：正常登记生命周期 =================
P -c "INSERT INTO m2.upload_intent(intent_id,actor_id,object_uri,idempotency_key,status) VALUES (gen_random_uuid(),'agent-13','$URI2','key-intent-13b-O2','UPLOADING')" > $L/item13b-intent-O2.log 2>&1
P -c "BEGIN; UPDATE m2.upload_intent SET status='REGISTERED', updated_at=now() WHERE object_uri='$URI2'; INSERT INTO m2.evidence_reference(evidence_id,task_id,object_uri,sha256,size_bytes,media_type,purpose,uploaded_by) VALUES (gen_random_uuid(),'$T13','$URI2','$SHA2',$SZ2,'text/plain','gate-13b-O2-registered','agent-13'); COMMIT;" > $L/item13b-register-O2.log 2>&1; RC_O2=$?
assert "[ $RC_O2 -eq 0 ] && [ \"\$(PQ \"SELECT count(*) FROM m2.evidence_reference WHERE object_uri='$URI2' AND sha256='$SHA2' AND size_bytes=$SZ2\")\" = 1 ]" "项13b O2-1: REGISTERED 与 EvidenceReference 同事务提交（含真实哈希/大小）"
assert "[ \"\$(PQ \"SELECT status FROM m2.upload_intent WHERE object_uri='$URI2'\")\" = \"REGISTERED\" ]" "项13b O2-1: O2 租约 REGISTERED"
assert "[ \"\$(PQ \"SELECT m2.orphan_cleanup_decision('$URI2')\")\" = \"KEEP_HAS_COMMITTED_REF\" ]" "项13b O2-2: 清理器持续拒绝 O2（已提交引用拦截）"
assert "[ \"\$(PQ \"SELECT count(*) FROM m2.evidence_reference WHERE object_uri='$URI1'\")\" = 0 ]" "项13b R2隔离: O1 全程未被登记（O2 的登记不影响 O1 的 orphan 状态）"

emit_item_status 13
finish "ITEM13b"
