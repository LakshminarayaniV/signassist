# SignAssist Outbox Architecture & Phase 3 Dispatch Design

> **Scope Distinction**: This document strictly separates **Confirmed Phase 2 Implementation Facts** (verified directly in repository source code) from **Proposed Phase 3 Future Design** (not yet implemented).

---

## 1. Confirmed Phase 2 Overview

In Phase 2, `OutboxMessage` (`backend/idempotency/models.py#L60-L127`) serves two distinct functions inside PostgreSQL:

1. **Transactional Event Recording**: Views and sync services atomically insert `OutboxMessage` rows alongside business mutations inside `with transaction.atomic():`.
2. **Offline Deletion Tombstone Log**: The existing Sync Pull reader, `SyncEngineService.get_pull_changes` (`backend/sync/services.py#L329-L350`), queries `OutboxMessage` directly for deletion tombstones (`gesture.deleted`, `mapping.deleted`, `sample.deleted`) during `/api/v1/sync/pull/`.

> **IMPORTANT**: In Phase 2, the Outbox processor (`backend/idempotency/management/commands/process_outbox.py`) **does NOT dispatch events to any external service, message broker, webhook, or downstream consumer**. It operates purely as a transactional state-transition and retry-mechanics worker.

---

## 2. Confirmed Phase 2 Status Semantics (`OutboxMessage.STATUS_CHOICES`)

Defined in `OutboxMessage` (`backend/idempotency/models.py#L61-L88`) and updated by `Command.process_batch` (`backend/idempotency/management/commands/process_outbox.py#L102-L184`):

| Status | Exact Phase 2 Meaning | Transition & Fields Updated |
| :--- | :--- | :--- |
| **`PENDING`** | Initial state upon transactional creation, **or** awaiting retry after a recoverable processing error. | Created with `attempts=0`, `process_after=timezone.now()`, `sent_at=None`. On retryable failure (`attempts < max_attempts`), `process_outbox.py` keeps/resets `status="PENDING"`, clears `sent_at=None`, sets `last_error=str(exc)[:2000]`, and schedules `process_after = now + 10 * (2 ** min(attempts, 20))` seconds. |
| **`SENT`** | **Locally acknowledged by the Phase 2 Outbox worker.** **Does NOT mean externally delivered or consumed by any downstream system.** | When `Command.process_batch` claims a `PENDING` row (`process_after <= now`) with `select_for_update(skip_locked=True)`, it increments `attempts += 1`, sets `status="SENT"`, populates `sent_at=timezone.now()`, clears `last_error=""`, and commits—with zero external I/O. |
| **`FAILED`** | Terminal internal processing failure after `attempts >= max_attempts` (default `max_attempts = 5`). | On failure when `attempts >= max_attempts`, `process_outbox.py` sets `status="FAILED"`, clears `sent_at=None`, and saves `last_error=str(exc)[:2000]`. Eligible polling skips `FAILED` rows permanently unless manually intervened. |

### Confirmed `process_outbox.py` Behaviour
- `Command.process_batch` (`backend/idempotency/management/commands/process_outbox.py#L102-L184`) provides:
  - Per-message outer transactions (`transaction.atomic()`),
  - Concurrent row claiming via `select_for_update(skip_locked=True)`,
  - Inner savepoints for statement-error recovery (`ROLLBACK TO SAVEPOINT`),
  - Full per-message outer rollback for PostgreSQL transaction-level aborts (`40001` SerializationFailure / `40P01` DeadlockDetected) without attempting an in-transaction failure save,
  - Single `attempts` increment per processing attempt, exponential backoff scheduling, `last_error` clearing on `SENT`, and post-commit `processed` counting.
- **Polling & Connection Failure Behaviour**:
  - `Command.handle` validates `--batch-size > 0` and `--poll-interval >= 0`, drains batches without sleeping while `processed_count > 0`, and sleeps `--poll-interval` seconds only when a batch yields `0`.
  - When `InterfaceError` or an unusable database connection occurs, `process_batch` and `handle` propagate the error immediately so an external process supervisor restarts the worker rather than looping on a broken connection.
- **No external dispatch**: There is no HTTP client, message broker producer, signal subscriber, WebSocket emitter, or event handler registry in Phase 2.

---

## 3. Confirmed Phase 2 Event Classification

All seven `event_type` values currently emitted by production code:

| `event_type` | Creation Location(s) (File & Function) | Existing Backend Reader? | Used by Sync Pull (`get_pull_changes`)? | External Delivery in Phase 2? |
| :--- | :--- | :--- | :---: | :---: |
| **`device.revoked`** | `backend/devices/views.py#L73-L82` (`DeviceViewSet.revoke`) | **No** (read-only visibility in `OutboxMessageAdmin` only) | **No** | **No** |
| **`gesture.deleted`** | `backend/gestures/views.py#L35-L42` (`GestureViewSet.perform_destroy`)<br>`backend/sync/services.py#L101-L107` (`SyncEngineService.process_push_batch`) | **Yes — existing Sync Pull reader** (`SyncEngineService.get_pull_changes`, `backend/sync/services.py#L329-L350`) | **Yes** (`deleted_gestures`) | **No** |
| **`gesture.upserted`** | `backend/sync/services.py#L86-L92` (`SyncEngineService.process_push_batch`) | **No** | **No** (sync pull queries `Gesture` table directly) | **No** |
| **`sample.created`** | `backend/sync/services.py#L145-L151` (`SyncEngineService.process_push_batch`) | **No** | **No** | **No** |
| **`sample.deleted`** | `backend/gestures/views.py#L83-L90` (`GestureSampleViewSet.perform_destroy`)<br>`backend/sync/services.py#L161-L167` (`SyncEngineService.process_push_batch`) | **Yes — existing Sync Pull reader** (`SyncEngineService.get_pull_changes`, `backend/sync/services.py#L329-L350`) | **Yes** (`deleted_samples`) | **No** |
| **`mapping.upserted`** | `backend/sync/services.py#L212-L218` (`SyncEngineService.process_push_batch`) | **No** | **No** (sync pull queries `GestureMapping` table directly) | **No** |
| **`mapping.deleted`** | `backend/gestures/views.py#L110-L117` (`GestureMappingViewSet.perform_destroy`)<br>`backend/sync/services.py#L227-L233` (`SyncEngineService.process_push_batch`) | **Yes — existing Sync Pull reader** (`SyncEngineService.get_pull_changes`, `backend/sync/services.py#L329-L350`) | **Yes** (`deleted_mappings`) | **No** |

*(Additional Django Admin read access exists via `OutboxMessageAdmin` in `backend/idempotency/admin.py#L22-L37`, which performs no event consumption or dispatch.)*

---

## 4. Confirmed Tombstone Retention Requirements

1. **Direct Tombstone Dependency**: The existing Sync Pull reader, `SyncEngineService.get_pull_changes` (`backend/sync/services.py#L329-L350`), reads `OutboxMessage` directly for `event_type__in=["gesture.deleted", "mapping.deleted", "sample.deleted"]` ordered by `(created_at, id)` composite cursor pagination.
2. **Status Independence**: `get_pull_changes` does **not** filter by `OutboxMessage.status`. Whether a tombstone row is `PENDING`, `SENT`, or `FAILED`, it remains visible to pulling devices.
3. **Mandatory Non-Purge Rule**: Generic outbox maintenance or retention cleanup **MUST NOT delete `SENT` (or `FAILED`) deletion-tombstone rows** (`*.deleted`). Purging `SENT` `OutboxMessage` rows would silently drop deletion notifications for offline devices pulling later.
4. **Device Lifecycle & Edge-Case Retention Policy Requirements** *(to be finalized before introducing any compaction/retention job; no concrete duration is assumed here)*:
   - **Inactive / Revoked Devices**: Revoked devices (`Device.is_active=False`) are blocked from `/api/v1/sync/pull/` (`SyncEngineService.validate_active_device`, `HTTP 403`). Retention watermarks should not let permanently revoked devices block tombstone compaction indefinitely.
   - **Device Reactivation**: Currently no reactivation endpoint exists in `devices/views.py` (`revoke` is one-way via API). If device reactivation or administrative re-enabling of `is_active=True` is introduced later, any reactivated device whose prior cursor predates compacted tombstones must be forced onto a full baseline resync rather than incremental pull.
   - **Long-Offline Devices**: If a device remains offline past the future configured retention horizon and returns with a stale `(created_at, id)` cursor older than retained tombstones, incremental cursor continuation cannot guarantee deletion completeness. The server must reject stale cursors or instruct the client to perform a full snapshot resync.
   - **Devices That Never Synchronize Again**: A purely active-device minimum-cursor watermark cannot advance if an active device is abandoned or uninstalled without revocation. Therefore, any future retention strategy must combine active-device watermark tracking with a documented staleness/compaction boundary and full-resync fallback—or move deletion tombstones into a dedicated tombstone model/table decoupled from async outbox cleanup.

---

## 5. Phase 2 vs. Phase 3 Responsibility Matrix

| Responsibility | Phase 2 (Confirmed Current State) | Phase 3 (Proposed Future Design) |
| :--- | :--- | :--- |
| **Event Persistence** | Atomic `OutboxMessage` insert in same DB transaction as mutation (`PENDING`). | Unchanged (preserve transactional outbox atomicity). |
| **Row Claiming & Concurrency** | Per-message `transaction.atomic()` + `SELECT FOR UPDATE SKIP LOCKED`. | Preserved; avoid holding row locks open across slow network calls (see §6.3). |
| **Event Dispatching** | **None.** `process_outbox.py` immediately marks `PENDING -> SENT`. | Explicit dispatcher interface / handler registry invoked before acknowledging `SENT`. |
| **Unknown Event Types** | No routing check; all `PENDING` rows marked `SENT`. | Explicitly rejected (never marked `SENT`); transitioned directly to `FAILED` as permanently unsupported. |
| **Status `SENT` Meaning** | Locally acknowledged stub in PostgreSQL. | Successful handler or transport acceptance **followed by** committed database acknowledgement in PostgreSQL (**at-least-once**, not exactly-once). |
| **Retry & Backoff** | `attempts += 1`, savepoint isolation, `10 * 2**min(attempts, 20)`, terminal `FAILED`. | Triggered on genuine **transient** delivery/handler failures before `SENT` persistence. |
| **Deletion Tombstones** | Stored in `OutboxMessage`, read by `SyncEngineService.get_pull_changes`. | Preserved under device-aware tombstone policy, or migrated to dedicated tombstone storage. |
| **Idempotency Layers** | DB `dedup_key` uniqueness prevents duplicate *rows* per producer emission (`outbox_user_event_dedup_uk` / `outbox_sys_event_dedup_uk`). | DB `dedup_key` uniqueness preserved at creation; **additionally**, downstream consumers enforce delivery idempotency using stable `OutboxMessage.id` + `dedup_key`. |

---

## 6. Proposed Phase 3 Dispatch Architecture (Future Design — Not Implemented)

### 6.1 Explicit Dispatch Interface, Routing & Unknown Event Handling
- Introduce a decoupled dispatch interface (e.g., `OutboxDispatcher.dispatch(msg: OutboxMessage)`) backed by an explicit registry mapped by `event_type`.
- Invoke `dispatch(msg)` **before** setting `msg.status = "SENT"` and `msg.sent_at = timezone.now()`.
- **Routing rules**:
  - Known external/push events route to their registered delivery handlers.
  - Events intentionally retained solely for internal DB/sync reading (such as `*.deleted` tombstones served by the Sync Pull reader) must bind an explicit internal no-op sink rather than relying on an unguarded default.
  - **Unknown or unregistered `event_type` values**: Must **never** be silently marked `SENT`. Because an unregistered `event_type` indicates a permanent configuration or schema mismatch rather than a transient failure, the dispatcher must distinguish it from transient errors (e.g., raising `UnsupportedEventTypeError`) and immediately transition the record directly to `FAILED` without scheduling a transient retry:
    - Increment `attempts` exactly once for that processing attempt.
    - Set `status="FAILED"`.
    - Keep `sent_at=None`.
    - Record the unsupported `event_type` in `last_error`.
    - Do not schedule a transient retry (`process_after` is not advanced with retry backoff).

### 6.2 Meaning of `SENT`, Retries, and Two Distinct Idempotency Layers
- **Meaning of Phase 3 `SENT`**: `status="SENT"` means the registered handler or destination transport returned acceptance **and** the outbox worker subsequently committed `status="SENT"` in PostgreSQL. It does **NOT** guarantee **exactly-once delivery**:
  - If the worker delivers an event externally and crashes—or hits a DB commit failure (`40001` or connection drop)—before committing `SENT`, the message stays `PENDING` and will be delivered again on retry (**at-least-once delivery**).
- **Transient Retry Behaviour**: For transient failures (timeouts, temporary destination unavailability, recoverable errors before acceptance), increment `attempts`, keep `status="PENDING"`, clear `sent_at=None`, store bounded `last_error`, schedule backoff (`10 * (2 ** min(attempts, 20))` seconds), and mark `FAILED` once `attempts >= max_attempts`.
- **Two Separate Idempotency Guarantees**:
  1. **Database-Level `dedup_key` Uniqueness** (`outbox_user_event_dedup_uk`, `outbox_sys_event_dedup_uk` in `backend/idempotency/models.py#L104-L113`): Prevents duplicate `OutboxMessage` *records* from being inserted in PostgreSQL for the same producer emission (e.g., same `batch_id` + `mut_id`). It **does not** prevent the same `OutboxMessage` row from being dispatched multiple times during at-least-once crash recovery.
  2. **Downstream Consumer Idempotency**: Prevents duplicate *side effects* when the outbox worker redelivers an already-accepted message after a pre-commit crash. Downstream handlers/receivers must deduplicate incoming deliveries using the immutable `OutboxMessage.id` and `dedup_key` attached to every dispatch.
  - Additionally, REST view handlers generating timestamp-based `dedup_key` values (`devices/views.py#L71`, `gestures/views.py#L39,L87,L114`) should generate deterministic deduplication keys per logical action where requests may be repeated without `X-Idempotency-Key`.

### 6.3 Avoiding Long-Held Database Locks During Network I/O
- Holding `SELECT FOR UPDATE SKIP LOCKED` transactions open across slow external network calls risks PostgreSQL connection exhaustion, lock contention, and `SERIALIZABLE` conflicts.
- Phase 3 should select between two bounded-lock strategies once delivery targets and latency SLAs are defined:
  1. **Bounded-Timeout Short Transactions** (if handlers are fast local/queued writes with strict short timeouts), keeping the existing `PENDING`/`SENT`/`FAILED` schema with zero migration; **OR**
  2. **Two-Phase Lease-Based Claiming (`PENDING -> PROCESSING -> SENT`)** (for slow or unreliable external transports): Phase A atomically claims a row under short `FOR UPDATE SKIP LOCKED` and persists a lease (`locked_until` / `lease_token`, releasing DB locks immediately); Phase B runs external I/O *outside* any DB transaction; Phase C atomically records `SENT` or transient retry/`FAILED` fenced by the lease token, with expired leases reclaimable after worker crashes. *(Option 2 requires a Phase 3 migration updating `OutboxMessage` and `valid_outbox_status`.)*

### 6.4 Phase 3 Delivery & Failure Testing Plan
- Verify explicit handler dispatch per `event_type` and direct `PENDING -> FAILED` transition (never `SENT`) for unknown/unregistered `event_type`s.
- Verify transient handler failures retry with backoff (`PENDING`) while preserving `sent_at=None` and `last_error`.
- Simulate crash/DB commit rollback *after* handler acceptance and *before* PostgreSQL `COMMIT`, confirming redelivery occurs and downstream consumer deduplication (`OutboxMessage.id` + `dedup_key`) prevents duplicate side effects.
- Verify `*.deleted` tombstones remain visible to `SyncEngineService.get_pull_changes` across all dispatch and cleanup states, and test stale-cursor resync handling once tombstone compaction rules are defined.

---

## 7. Phase 3 Implementation Prerequisites

1. Define concrete delivery destinations, latency SLAs, and consumer contracts for `device.revoked`, `gesture.upserted`, `sample.created`, and `mapping.upserted`.
2. Decide between short-timeout in-transaction dispatch and leased `PROCESSING` out-of-transaction dispatch (explicit schema migration required for leased `PROCESSING`).
3. Define tombstone compaction rules for inactive, reactivated, long-offline, and abandoned devices (including stale-cursor full-resync fallback) before enabling any cleanup of `OutboxMessage`.
4. Audit timestamp-based `dedup_key` generation in `devices/views.py#L71` and `gestures/views.py#L39,L87,L114` for deterministic emission when `X-Idempotency-Key` is absent.

---

## 8. Risks & Unresolved Decisions

### Confirmed Risks in Current Phase 2 Baseline
- **Misinterpretation Risk**: Assuming `OutboxMessage.status == "SENT"` in Phase 2 means external delivery has occurred when zero events leave PostgreSQL.
- **Tombstone Purge Risk**: Any cleanup deleting `status="SENT"` `OutboxMessage` rows will break deletion sync in `SyncEngineService.get_pull_changes`.

### Unresolved Decisions Deferred to Phase 3
1. Which existing `event_type` values require downstream delivery handlers versus explicit sync-only retention.
2. Whether `OutboxMessage` retains tombstones with stale-cursor resync protection or splits tombstones into a dedicated model.
3. Exact tombstone retention window / compaction trigger and whether device reactivation will ever be supported.
4. Short-timeout dispatch vs. leased `PROCESSING` state machine (`PENDING -> PROCESSING -> SENT`).
