-- M2.1 S1 migration 000002 UP: authoritative physical model (8 tables + constraints/indexes).
-- Table DDL below is copied verbatim from the reviewed GATE-002 baseline schema,
-- which is derived from M2_DESIGN v0.4 / M2_INTERFACE_CONTRACT v0.2.
-- No test-only object is included. No role grants are performed here (S2 scope).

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

-- Append-only protection: application roles cannot UPDATE/DELETE (items 6/14).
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
    -- Explicit idempotency scope: create records must land in the create-domain index.
    scope            text NOT NULL CHECK (scope IN ('create','task')) DEFAULT 'task',
    operation_status text NOT NULL,
    resulting_event_ids uuid[],
    resulting_task_seq  integer,
    response_snapshot   jsonb,
    created_at       timestamptz NOT NULL DEFAULT now(),
    completed_at     timestamptz
);
-- Scope-partitioned partial unique indexes.
CREATE UNIQUE INDEX uq_idem_create ON m2.idempotency_record (interface_name, actor_id, idempotency_key) WHERE scope = 'create';
CREATE UNIQUE INDEX uq_idem_task   ON m2.idempotency_record (interface_name, task_id, actor_id, idempotency_key) WHERE scope = 'task';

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

-- Evidence registration lease (orphan cleanup protection).
CREATE TABLE m2.upload_intent (
    intent_id    uuid PRIMARY KEY,
    actor_id     text NOT NULL,
    object_uri   text NOT NULL,
    idempotency_key text NOT NULL,
    status       text NOT NULL CHECK (status IN ('UPLOADING','REGISTERED','UNCONFIRMED','ABANDONED')),
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

-- Audit table: administrator-level operations only; application role has no read access.
CREATE TABLE m2.audit_log (
    audit_id   bigserial PRIMARY KEY,
    actor      text NOT NULL,
    action     text NOT NULL,
    detail     jsonb,
    at         timestamptz NOT NULL DEFAULT now()
);
