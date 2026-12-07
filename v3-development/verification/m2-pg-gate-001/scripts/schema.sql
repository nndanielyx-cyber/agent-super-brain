-- M2 PostgreSQL 权威数据模型（契约第十一章 14 项实测门禁用）
-- 依据：M2_DESIGN v0.4 第 4.1/4.2/4.6 章 + 契约 v0.2 第 3.6/5.3/5.7/9 章
-- 冻结基线：m2-design-baseline-v0.4 @ 6360a3b / m2-contract-v0.2 @ 6360a3b

-- 管理员建库后，以 m2_admin 执行本脚本。

CREATE TABLE m2.task_record (
    task_id        uuid PRIMARY KEY,
    title          text NOT NULL,
    current_status text NOT NULL,
    last_task_seq  integer NOT NULL DEFAULT 0,
    created_by     text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE m2.event_record (
    event_id        uuid PRIMARY KEY,
    task_id         uuid NOT NULL REFERENCES m2.task_record(task_id),
    task_seq        integer NOT NULL,
    event_type      text NOT NULL,
    previous_status jsonb,
    new_status      text NOT NULL,
    actor_id        text NOT NULL,
    payload         jsonb NOT NULL DEFAULT '{}'::jsonb,
    request_fingerprint text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_event_task_seq UNIQUE (task_id, task_seq)
);

-- 事件追加保护：应用角色禁 UPDATE/DELETE（第 6/14 项）
REVOKE UPDATE, DELETE ON m2.event_record FROM PUBLIC;
CREATE RULE event_no_update AS ON UPDATE TO m2.event_record DO INSTEAD NOTHING;
CREATE RULE event_no_delete AS ON DELETE TO m2.event_record DO INSTEAD NOTHING;

CREATE TABLE m2.task_projection (
    task_id        uuid PRIMARY KEY REFERENCES m2.task_record(task_id),
    current_status text NOT NULL,
    applied_seq    integer NOT NULL,
    updated_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE m2.idempotency_record (
    operation_id     uuid PRIMARY KEY,
    interface_name   text NOT NULL,
    task_id          uuid,
    actor_id         text NOT NULL,
    idempotency_key  text NOT NULL,
    request_fingerprint text NOT NULL,
    operation_status text NOT NULL,
    resulting_event_ids uuid[],
    resulting_task_seq  integer,
    response_snapshot   jsonb,
    created_at       timestamptz NOT NULL DEFAULT now(),
    completed_at     timestamptz
);
-- 幂等唯一作用域（设计稿 4.6）：create_task 与其他写操作分域，用部分唯一索引实现
CREATE UNIQUE INDEX uq_idem_create ON m2.idempotency_record (interface_name, actor_id, idempotency_key) WHERE task_id IS NULL;
CREATE UNIQUE INDEX uq_idem_task   ON m2.idempotency_record (interface_name, task_id, actor_id, idempotency_key) WHERE task_id IS NOT NULL;

CREATE TABLE m2.transactional_outbox (
    outbox_id   bigserial PRIMARY KEY,
    event_id    uuid NOT NULL REFERENCES m2.event_record(event_id),
    task_id     uuid NOT NULL,
    payload     jsonb NOT NULL,
    status      text NOT NULL DEFAULT 'PENDING',
    attempts    integer NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now(),
    delivered_at timestamptz
);

CREATE TABLE m2.evidence_reference (
    evidence_id  uuid PRIMARY KEY,
    task_id      uuid NOT NULL REFERENCES m2.task_record(task_id),
    object_uri   text NOT NULL,
    sha256       text NOT NULL,
    size_bytes   bigint NOT NULL,
    media_type   text,
    purpose      text,
    uploaded_by  text NOT NULL,
    recorded_at  timestamptz NOT NULL DEFAULT now()
);

-- 证据登记租约（设计稿 6.2，H-D6-004）
CREATE TABLE m2.upload_intent (
    intent_id    uuid PRIMARY KEY,
    actor_id     text NOT NULL,
    object_uri   text NOT NULL,
    idempotency_key text NOT NULL,
    status       text NOT NULL CHECK (status IN ('UPLOADING','REGISTERED','UNCONFIRMED','ABANDONED')),
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

-- 审计表：管理员级操作必须留审计（设计稿 4.7）
CREATE TABLE m2.audit_log (
    audit_id   bigserial PRIMARY KEY,
    actor      text NOT NULL,
    action     text NOT NULL,
    detail     jsonb,
    at         timestamptz NOT NULL DEFAULT now()
);
