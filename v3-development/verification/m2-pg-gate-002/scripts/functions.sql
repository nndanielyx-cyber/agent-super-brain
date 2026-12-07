-- M2-PG-GATE-002 修正版事务函数
-- H-PG-001：create_task_tx 改写 scope='create'（落入 uq_idem_create 保护域），
--   异常处理按约束名区分：幂等冲突恢复 vs 任务 ID 冲突（不得混同）。
-- H-PG-003：新增 write_task_event_faulty 故障注入函数（项 1b 部分写入后整体回滚验证）。

CREATE OR REPLACE FUNCTION m2.write_task_event(
    p_interface text, p_task_id uuid, p_actor text, p_idem_key text,
    p_fingerprint text, p_event_type text, p_prev jsonb, p_new text, p_expected_seq integer
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    v_existing m2.idempotency_record;
    v_last integer;
    v_op uuid := gen_random_uuid();
    v_seq integer;
    v_event uuid := gen_random_uuid();
BEGIN
    -- 步骤 5：幂等键预检（契约 9.1）
    SELECT * INTO v_existing FROM m2.idempotency_record
     WHERE scope='task' AND interface_name=p_interface AND task_id=p_task_id AND actor_id=p_actor AND idempotency_key=p_idem_key;
    IF FOUND THEN
        IF v_existing.request_fingerprint = p_fingerprint THEN
            RETURN jsonb_build_object('replayed', true, 'operation_id', v_existing.operation_id,
                                      'response', v_existing.response_snapshot);
        END IF;
        RETURN jsonb_build_object('replayed', false, 'error', 'IDEMPOTENCY_KEY_REUSED');
    END IF;

    -- 步骤 7：任务行锁（FOR UPDATE）
    SELECT last_task_seq INTO v_last FROM m2.task_record WHERE task_id=p_task_id FOR UPDATE;

    -- 步骤 8：锁内二次核验（H-D6-001）
    SELECT * INTO v_existing FROM m2.idempotency_record
     WHERE scope='task' AND interface_name=p_interface AND task_id=p_task_id AND actor_id=p_actor AND idempotency_key=p_idem_key;
    IF FOUND THEN
        IF v_existing.request_fingerprint = p_fingerprint THEN
            RETURN jsonb_build_object('replayed', true, 'operation_id', v_existing.operation_id,
                                      'response', v_existing.response_snapshot);
        END IF;
        RETURN jsonb_build_object('replayed', false, 'error', 'IDEMPOTENCY_KEY_REUSED');
    END IF;

    -- 步骤 10：expected_task_seq 校验（锁内）
    IF v_last <> p_expected_seq THEN
        RAISE EXCEPTION 'TASK_SEQUENCE_CONFLICT expected=% actual=%', p_expected_seq, v_last;
    END IF;
    v_seq := v_last + 1;

    -- 步骤 12-15：事件、投影、幂等、Outbox 同一事务
    INSERT INTO m2.event_record(event_id, task_id, task_seq, event_type, previous_status, new_status, actor_id, request_fingerprint)
    VALUES (v_event, p_task_id, v_seq, p_event_type, p_prev, p_new, p_actor, p_fingerprint);
    UPDATE m2.task_record SET last_task_seq=v_seq, current_status=p_new WHERE task_id=p_task_id;
    INSERT INTO m2.task_projection(task_id, current_status, applied_seq)
    VALUES (p_task_id, p_new, v_seq)
    ON CONFLICT (task_id) DO UPDATE SET current_status=EXCLUDED.current_status, applied_seq=EXCLUDED.applied_seq, updated_at=now();
    INSERT INTO m2.idempotency_record(operation_id, interface_name, task_id, scope, actor_id, idempotency_key,
        request_fingerprint, operation_status, resulting_event_ids, resulting_task_seq, response_snapshot, completed_at)
    VALUES (v_op, p_interface, p_task_id, 'task', p_actor, p_idem_key, p_fingerprint, 'COMPLETED',
        ARRAY[v_event], v_seq, jsonb_build_object('task_id', p_task_id, 'task_seq', v_seq, 'event_id', v_event, 'status', p_new), now());
    INSERT INTO m2.transactional_outbox(event_id, task_id, payload)
    VALUES (v_event, p_task_id, jsonb_build_object('event_type', p_event_type, 'task_seq', v_seq));
    RETURN jsonb_build_object('replayed', false, 'operation_id', v_op, 'event_id', v_event,
                              'task_seq', v_seq, 'status', p_new);
END $$;

-- create_task 专属创建事务（契约 9.2 + H-PG-001 修复）
CREATE OR REPLACE FUNCTION m2.create_task_tx(
    p_task_id uuid, p_title text, p_actor text, p_idem_key text, p_fingerprint text
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    v_existing m2.idempotency_record;
    v_op uuid := gen_random_uuid();
    v_event uuid := gen_random_uuid();
BEGIN
    -- 幂等预检：创建作用域固定 scope='create'，不看 task_id（创建请求 task_id 由调用方提供，
    -- 两个不同 task_id 同创建幂等键必须命中同一幂等记录——这是 H-PG-001 的核心语义）
    SELECT * INTO v_existing FROM m2.idempotency_record
     WHERE scope='create' AND interface_name='create_task' AND actor_id=p_actor AND idempotency_key=p_idem_key;
    IF FOUND THEN
        IF v_existing.request_fingerprint = p_fingerprint THEN
            RETURN jsonb_build_object('replayed', true, 'operation_id', v_existing.operation_id,
                                      'response', v_existing.response_snapshot);
        END IF;
        RETURN jsonb_build_object('replayed', false, 'error', 'IDEMPOTENCY_KEY_REUSED');
    END IF;

    BEGIN
        INSERT INTO m2.task_record(task_id, title, current_status, last_task_seq, created_by)
        VALUES (p_task_id, p_title, 'CREATED', 1, p_actor);
        INSERT INTO m2.event_record(event_id, task_id, task_seq, event_type, previous_status, new_status, actor_id, request_fingerprint)
        VALUES (v_event, p_task_id, 1, 'TASK_CREATED', NULL::jsonb, 'CREATED', p_actor, p_fingerprint);
        INSERT INTO m2.task_projection(task_id, current_status, applied_seq) VALUES (p_task_id, 'CREATED', 1);
        INSERT INTO m2.idempotency_record(operation_id, interface_name, task_id, scope, actor_id, idempotency_key,
            request_fingerprint, operation_status, resulting_event_ids, resulting_task_seq, response_snapshot, completed_at)
        VALUES (v_op, 'create_task', p_task_id, 'create', p_actor, p_idem_key, p_fingerprint, 'COMPLETED',
            ARRAY[v_event], 1, jsonb_build_object('task_id', p_task_id, 'event_id', v_event, 'status', 'CREATED'), now());
        INSERT INTO m2.transactional_outbox(event_id, task_id, payload)
        VALUES (v_event, p_task_id, jsonb_build_object('event_type','TASK_CREATED','task_seq',1));
    EXCEPTION WHEN unique_violation THEN
        -- H-PG-001：按约束名区分冲突来源，不得把任务 ID 冲突混同为幂等恢复
        IF SQLERRM LIKE '%uq_idem_create%' THEN
            -- 并发同创建幂等键：整体回滚内层事务块，重读幂等记录，按指纹恢复或拒绝（契约 9.2）
            SELECT * INTO v_existing FROM m2.idempotency_record
             WHERE scope='create' AND interface_name='create_task' AND actor_id=p_actor AND idempotency_key=p_idem_key;
            IF FOUND AND v_existing.request_fingerprint = p_fingerprint THEN
                RETURN jsonb_build_object('replayed', true, 'operation_id', v_existing.operation_id,
                                          'response', v_existing.response_snapshot);
            END IF;
            RETURN jsonb_build_object('replayed', false, 'error', 'IDEMPOTENCY_KEY_REUSED');
        ELSIF SQLERRM LIKE '%task_record_pkey%' THEN
            -- 任务 ID 冲突：不是幂等恢复场景，明确报错（fail closed，不得恢复伪造响应）
            RETURN jsonb_build_object('replayed', false, 'error', 'TASK_ID_CONFLICT');
        ELSE
            RAISE;
        END IF;
    END;
    RETURN jsonb_build_object('replayed', false, 'operation_id', v_op, 'event_id', v_event,
                              'task_id', p_task_id, 'status', 'CREATED');
END $$;

-- 项 1b 故障注入（H-PG-003）：依次写入事件→任务→投影→幂等记录，最后在 Outbox 阶段主动失败，
-- 验证统一事务整体回滚、所有关联表无残留。
CREATE OR REPLACE FUNCTION m2.write_task_event_faulty(
    p_interface text, p_task_id uuid, p_actor text, p_idem_key text,
    p_fingerprint text, p_event_type text, p_prev jsonb, p_new text, p_expected_seq integer
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    v_last integer; v_seq integer;
    v_event uuid := gen_random_uuid(); v_op uuid := gen_random_uuid();
BEGIN
    SELECT last_task_seq INTO v_last FROM m2.task_record WHERE task_id=p_task_id FOR UPDATE;
    IF v_last <> p_expected_seq THEN
        RAISE EXCEPTION 'TASK_SEQUENCE_CONFLICT expected=% actual=%', p_expected_seq, v_last;
    END IF;
    v_seq := v_last + 1;
    INSERT INTO m2.event_record(event_id, task_id, task_seq, event_type, previous_status, new_status, actor_id, request_fingerprint)
    VALUES (v_event, p_task_id, v_seq, p_event_type, p_prev, p_new, p_actor, p_fingerprint);
    UPDATE m2.task_record SET last_task_seq=v_seq, current_status=p_new WHERE task_id=p_task_id;
    INSERT INTO m2.task_projection(task_id, current_status, applied_seq) VALUES (p_task_id, p_new, v_seq)
    ON CONFLICT (task_id) DO UPDATE SET current_status=EXCLUDED.current_status, applied_seq=EXCLUDED.applied_seq, updated_at=now();
    INSERT INTO m2.idempotency_record(operation_id, interface_name, task_id, scope, actor_id, idempotency_key,
        request_fingerprint, operation_status, resulting_event_ids, resulting_task_seq, response_snapshot, completed_at)
    VALUES (v_op, p_interface, p_task_id, 'task', p_actor, p_idem_key, p_fingerprint, 'COMPLETED',
        ARRAY[v_event], v_seq, jsonb_build_object('injected', true), now());
    -- 故障注入点：Outbox 写入阶段强制失败（模拟约束错误/存储故障）
    RAISE EXCEPTION 'FAULT_INJECTED_AT_OUTBOX_STAGE gate=1b';
END $$;

-- 项 13b：orphan 清理判定（双条件：无已提交引用 且 无有效登记操作；H-D6-004）
CREATE OR REPLACE FUNCTION m2.orphan_cleanup_decision(p_object_uri text)
RETURNS text LANGUAGE sql STABLE AS $$
SELECT CASE
    WHEN EXISTS (SELECT 1 FROM m2.evidence_reference e WHERE e.object_uri = p_object_uri)
        THEN 'KEEP_HAS_COMMITTED_REF'
    WHEN EXISTS (SELECT 1 FROM m2.upload_intent u
                 WHERE u.object_uri = p_object_uri
                   AND u.status IN ('UPLOADING','REGISTERED','UNCONFIRMED'))
        THEN 'KEEP_ACTIVE_OR_UNCONFIRMED_INTENT'
    ELSE 'CLEANABLE'
END
$$;
