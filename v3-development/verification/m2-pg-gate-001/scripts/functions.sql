-- 项 1/2/3/4/5/7/8：统一事务原子性、行锁并发、唯一序号、幂等唯一、指纹校验、投影一致性、Outbox 一致性
-- 通用写事务函数（契约 9.1：幂等预检→行锁→锁内二次核验→写入→提交）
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
     WHERE interface_name=p_interface AND task_id=p_task_id AND actor_id=p_actor AND idempotency_key=p_idem_key;
    IF FOUND THEN
        IF v_existing.request_fingerprint = p_fingerprint THEN
            RETURN jsonb_build_object('replayed', true, 'operation_id', v_existing.operation_id,
                                      'response', v_existing.response_snapshot);
        END IF;
        RETURN jsonb_build_object('replayed', false, 'error', 'IDEMPOTENCY_KEY_REUSED');
    END IF;

    -- 步骤 7：任务行锁（FOR UPDATE）
    SELECT last_task_seq INTO v_last FROM m2.task_record WHERE task_id=p_task_id FOR UPDATE;

    -- 步骤 8：锁内二次核验（H-D6-001：并发相同请求在等待行锁期间可能已提交）
    SELECT * INTO v_existing FROM m2.idempotency_record
     WHERE interface_name=p_interface AND task_id=p_task_id AND actor_id=p_actor AND idempotency_key=p_idem_key;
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
    INSERT INTO m2.idempotency_record(operation_id, interface_name, task_id, actor_id, idempotency_key,
        request_fingerprint, operation_status, resulting_event_ids, resulting_task_seq, response_snapshot, completed_at)
    VALUES (v_op, p_interface, p_task_id, p_actor, p_idem_key, p_fingerprint, 'COMPLETED',
        ARRAY[v_event], v_seq, jsonb_build_object('task_id', p_task_id, 'task_seq', v_seq, 'event_id', v_event, 'status', p_new), now());
    INSERT INTO m2.transactional_outbox(event_id, task_id, payload)
    VALUES (v_event, p_task_id, jsonb_build_object('event_type', p_event_type, 'task_seq', v_seq));
    RETURN jsonb_build_object('replayed', false, 'operation_id', v_op, 'event_id', v_event,
                              'task_seq', v_seq, 'status', p_new);
END $$;

-- create_task 专属创建事务（契约 9.2：唯一约束冲突→回滚→重读→指纹比对→恢复/拒绝）
CREATE OR REPLACE FUNCTION m2.create_task_tx(
    p_task_id uuid, p_title text, p_actor text, p_idem_key text, p_fingerprint text
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    v_existing m2.idempotency_record;
    v_op uuid := gen_random_uuid();
    v_event uuid := gen_random_uuid();
BEGIN
    SELECT * INTO v_existing FROM m2.idempotency_record
     WHERE interface_name='create_task' AND actor_id=p_actor AND idempotency_key=p_idem_key;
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
        INSERT INTO m2.idempotency_record(operation_id, interface_name, task_id, actor_id, idempotency_key,
            request_fingerprint, operation_status, resulting_event_ids, resulting_task_seq, response_snapshot, completed_at)
        VALUES (v_op, 'create_task', p_task_id, p_actor, p_idem_key, p_fingerprint, 'COMPLETED',
            ARRAY[v_event], 1, jsonb_build_object('task_id', p_task_id, 'event_id', v_event, 'status', 'CREATED'), now());
        INSERT INTO m2.transactional_outbox(event_id, task_id, payload)
        VALUES (v_event, p_task_id, jsonb_build_object('event_type','TASK_CREATED','task_seq',1));
    EXCEPTION WHEN unique_violation THEN
        -- 唯一约束冲突：整体回滚内层，重读幂等记录，按指纹恢复或拒绝（契约 9.2）
        SELECT * INTO v_existing FROM m2.idempotency_record
         WHERE interface_name='create_task' AND actor_id=p_actor AND idempotency_key=p_idem_key;
        IF FOUND AND v_existing.request_fingerprint = p_fingerprint THEN
            RETURN jsonb_build_object('replayed', true, 'operation_id', v_existing.operation_id,
                                      'response', v_existing.response_snapshot);
        END IF;
        RETURN jsonb_build_object('replayed', false, 'error', 'IDEMPOTENCY_KEY_REUSED');
    END;
    RETURN jsonb_build_object('replayed', false, 'operation_id', v_op, 'event_id', v_event,
                              'task_id', p_task_id, 'status', 'CREATED');
END $$;
