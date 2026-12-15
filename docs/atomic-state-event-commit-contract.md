# Atomic state and event commit contract

## Status

**Agreed architectural contract; transactional state model, immutable validated-plan snapshot, Executor atomic-commit bridge, and atomic Follow-up finalization implemented. The complete suite has been verified with 318 tests.**

This document specifies the internal transaction boundary shared by the per-run `EventStream`, `ExecutionRecord`, and `ExecutionControl`. It refines the ownership and atomic-visibility requirements in `architecture.md`. It does not select a general execution model, persistence mechanism, or concurrency framework.

The guarantee is logical atomicity within one running process. It does not provide crash durability or recovery after process termination.

## 1. Ownership

The three components retain distinct responsibilities:

- **EventStream** owns the canonical per-run event history, event contracts, authorized emitter identities, global sequence assignment, and the transaction boundary.
- **ExecutionRecord** owns the functional execution state and results for its run.
- **ExecutionControl** owns interruption requests, acknowledgement, and control state for its run.

Neither ExecutionRecord nor ExecutionControl owns a separately sequenced canonical event history. Each exposes read-only, typed projections of relevant events from the canonical EventStream history. Those projections preserve the canonical global sequence.

The components are not reduced to views of EventStream. EventStream does not interpret their domain transitions or decide their business rules.

## 2. StateCell

Each state-owning component stores its complete observable state in a `StateCell`.

A StateCell contains one reference to a complete immutable state value. A transition replaces that reference; it does not mutate individual fields in place.

**StateCell access contract:** EventStream creates and registers each StateCell as part of per-run context construction. Its public interface exposes only `read()`, which returns the current immutable state reference under the shared synchronization boundary. StateCell exposes no public write, update, or mutation method. No state-owning component may modify the stored state directly; every replacement must be submitted through `EventStream.commit()`.

**Registration contract:** EventStream registers a cell through the conceptual API `register_state_cell(owner, initial_state, emitter)`. Initially, the only admitted owners are `execution_record` and `execution_control`, with at most one cell for each owner in a run. The emitter must already be registered in that same EventStream and authorized for the owner. Registration fixes the cell's owner, emitter association, `run_id`, and exact initial-state type; none can be reassigned. Registration is rejected after stream closure. The initial state is supplied exactly once by the owning component during context construction.

StateCell stores only its current state reference and the shared synchronization lock. It does not store owner, emitter, `run_id`, or registered state type. EventStream retains those metadata in its private registration record, keyed by StateCell object identity. StateCell therefore uses identity semantics rather than structural equality; two distinct cells are never interchangeable, even if their states compare equal.

The logical owner is identified by a typed role, initially `execution_record` or `execution_control`. Registration binds the cell to that owner, one emitter authorized for that owner, and one immutable `run_id`. EventStream retains the registered object identities and validates the exact cell/emitter association during commit; matching a role name alone is insufficient. This binding cannot be reassigned.

ExecutionRecord and ExecutionControl have separate StateCells and share the synchronization boundary administered by their per-run EventStream. Each component retains a reference to that same EventStream so its compatibility methods can submit prepared transitions for commit. The EventStream is created first; component registration creates the StateCell and binds its owner, authorized emitter, and immutable `run_id`. A component may request a commit but cannot publish a state replacement itself.

**Shared synchronization mechanism:** the per-run EventStream creates one `Lock` and passes that exact lock to every StateCell it registers. `StateCell.read()` acquires the shared lock before returning the current state reference. `EventStream.commit()` acquires that lock once and, while holding it, accesses each registered cell's private storage directly for stale-state validation and reference publication; it must not call `read()` or another lock-acquiring StateCell method from inside the critical section. This avoids recursive acquisition and does not require `RLock`. All public state and history reads use the same lock.

The complete ExecutionRecord state groups its execution status, creation/start/finish timestamps, validation snapshot, immutable validated-plan snapshot and signature, operation identifiers, authorization/precondition/availability results, operation results, verification results, and follow-up timing data.

The Python state model is a frozen, slotted `ExecutionRecordState` with these fields:

| Field | Type | Meaning |
|---|---|---|
| `status` | `ExecutionStatus` | Current record lifecycle status. |
| `created_at` | timezone-aware `datetime` | Record creation time. |
| `started_at` | `datetime` or `None` | Execution start time. |
| `finished_at` | `datetime` or `None` | Terminal closure time. |
| `validation_result` | `ValidationResultSnapshot` or `None` | Immutable validation outcome. |
| `validated_plan` | tuple of `ValidatedPlanOperation` or `None` | Immutable ordered plan snapshot retained after successful validation. |
| `validated_plan_signature` | immutable tuple or `None` | Content signature used to detect later mutation of the original Plan. |
| `operation_ids` | immutable mapping of string to string | Mapping from plan-operation occurrence ID to catalog operation ID, populated at start. |
| `authorization_results` | tuple | Ordered immutable authorization results. |
| `precondition_results` | tuple | Ordered immutable precondition results. |
| `availability_results` | tuple | Ordered immutable availability results. |
| `operation_results` | tuple of `OperationResult` | One result slot per operation after start. |
| `verification_results` | tuple of `VerificationResult` | Immutable verification outcomes. |
| `follow_up_started_at` | `datetime` or `None` | Follow-up start time. |
| `follow_up_deadline` | `datetime` or `None` | Follow-up deadline. |

`ValidatedPlanOperation` is itself frozen and slotted, with `id`, `operation`, and recursively frozen `parameters`. Its ordered tuple preserves the validated plan's operation order. The signature is calculated from the same captured content. Mapping fields use immutable mappings; all result collections are tuples.

The original mutable `Plan` instance is not retained. The immutable ordered `validated_plan` snapshot and its semantic signature are the authoritative validated-plan binding. At `start()`, ExecutionRecord accepts a supplied Plan with the same `plan_id` and semantic signature, and rejects changed content. Object identity is not part of the contract. Run identity, EventStream, StateCell, emitter handles, and injected clocks remain fixed construction/binding metadata.

The complete ExecutionControl state groups its control state, interruption cause and sequence, pending request identifier, request statuses, scope-closed flag, and the active deadline data needed to determine the applicable plan, operation, or follow-up time budget. Remaining time is derived when constructing `ExecutionControlView` from the stored deadline/scope data and the injected clock; it is not stored as a separately mutable countdown. Deadline selection and view construction must respect the shared synchronization boundary. Values and nested collections must be immutable snapshots. Component event collections are not stored as independent histories: public typed event views are projections of the canonical EventStream history.

A PreparedTransition must use an emitter registered for the same `run_id` and bound to the component that owns its StateCell. EventStream validates this relationship during commit. A valid emitter for another component, another run, or an unrelated event source cannot authorize a transition on that StateCell. A mismatch in StateCell ownership or `run_id` is an expected commit rejection and leaves all state, history, and sequence values unchanged.

All public reads of component state, canonical event history, and typed event projections must use that same synchronization boundary. A reader must not observe a state transition without its corresponding events, or the events without their corresponding state transition.

The concrete Python class shape and visibility of StateCell remain implementation details, subject to this contract.

## 3. PreparedTransition

A component prepares a `PreparedTransition` without changing observable state.

A prepared transition contains:

| Field | Meaning |
|---|---|
| `state_cell` | The StateCell whose state this transition proposes to replace. |
| `expected_state` | The exact immutable state reference against which the transition was prepared. |
| `new_state` | The complete immutable replacement state. |
| `emitter` | The registered, source-bound emitter authorized to emit this component's events. |
| `events` | An ordered collection of event specifications for this transition. |

An event specification contains the emitter-supplied `event_type` and `data`. It does not contain a caller-selected source, run identifier, sequence, timestamp, or contract version.

Preparation performs the component's domain validation and computes the complete new state and event specifications. It must not mutate observable state, append to canonical history, or consume a sequence number.

The expected-state reference provides optimistic conflict detection and is compared by object identity (`is`), not structural equality. If another transition has replaced the StateCell after preparation, the prepared transition is stale and must be rejected rather than silently applied over the newer state.

`PreparedTransition` is an immutable value. Its `events` collection is normalized to a tuple and every member is validated as an `EventSpecification`. Construction validates only the structural types of its fields; it does not consult EventStream's private registration metadata. The transition's `emitter` field is explicit for inspection, but commit validates it by object identity against the emitter fixed at StateCell registration; a caller cannot substitute another emitter. `new_state` must be immutable, including its nested values. That guarantee belongs to the state-owning component; EventStream does not attempt generic recursive freezing of arbitrary state objects. During commit, EventStream obtains the registered state type from its private cell-registration record and requires exact type equality (`type(new_state) is registered_state_type`); subclasses and replacement with a different type are rejected. The same commit-time validation checks cell registration, owner/emitter association, run identity, and expected-state identity.

A commit batch must not contain more than one transition for the same StateCell. Components that need to combine several internal changes must prepare one complete transition for that cell.

### Preparation result and component APIs

Each state-owning component exposes a `prepare_*` operation for every existing operation that changes its state. Read-only operations do not need preparation methods. A preparation method receives the same functional arguments as the corresponding existing operation and always returns an immutable `PreparationResult`; it performs domain validation and builds the complete replacement state and ordered event specifications, but does not mutate observable state, publish events, or consume sequence numbers.

`PreparationResult` has two mutually exclusive outcomes:

- prepared: contains one `PreparedTransition` and no rejection reason;
- rejected: contains no transition and a stable component-defined rejection code.

The result must not represent both outcomes, or neither. The concrete Python representation (for example, a frozen dataclass with validated invariants or a discriminated union) remains an implementation decision. Rejection codes identify functional/domain reasons and are distinct from `CommitResult.rejection_reason`, which identifies transaction-boundary rejection.

Existing public mutating methods remain as compatibility façades. Internally they call the corresponding `prepare_*` method and, when preparation succeeds, submit the transition to their associated per-run `EventStream.commit()`. They do not publish state or events directly. Preparation rejections use stable component-defined codes, not exception messages.

The initial stable ExecutionRecord preparation-rejection vocabulary and compatibility exception mapping are:

| Code | Meaning | Public exception |
|---|---|---|
| `record_closed` | The record is already terminal. | `RuntimeError` |
| `invalid_lifecycle_state` | The operation is not admitted in the current lifecycle state. | `RuntimeError` |
| `validation_already_recorded` | A validation result already exists. | `RuntimeError` |
| `plan_id_mismatch` | The supplied plan identifier differs from the record's plan identifier. | `ValueError` |
| `plan_content_modified` | The original Plan's content changed after validation. | `ValueError` |
| `empty_plan` | The validated plan has no operations when start is attempted. | `ValueError` |
| `unknown_plan_operation` | A result refers to an operation occurrence absent from the started plan. | `ValueError` |
| `invalid_stage` | The stage name is not authorization, precondition, or availability. | `ValueError` |
| `invalid_stage_result` | A stage result is not a deeply immutable dataclass value. | `TypeError` |
| `operation_id_mismatch` | A stage/event operation identifier does not match the plan. | `ValueError` |
| `invalid_operation_transition` | An operation result transition is not permitted. | `RuntimeError` |
| `verification_requires_dispatch` | Dispatch has not begun for the operation being verified. | `RuntimeError` |
| `verification_already_recorded` | A verification result already exists for that operation. | `RuntimeError` |
| `invalid_timestamp` | A timestamp is invalid or violates lifecycle ordering. | `ValueError` |
| `invalid_follow_up_window` | The follow-up deadline is not later than its start. | `ValueError` |
| `follow_up_already_set` | The follow-up window was already assigned. | `RuntimeError` |
| `invalid_terminal_status` | The requested closure status is not terminal or is invalid for the current phase. | `ValueError` |
| `success_requires_verified_operations` | Not every plan operation has a verified result. | `RuntimeError` |
| `invalid_event_type` | The event type is empty or reserved. An unregistered event type is rejected by EventStream at commit. | `ValueError` |
| `invalid_event_scope` | Event operation metadata is incomplete or inconsistent with the plan. | `ValueError` |

The compatibility façades preserve the existing public method signatures and `None` return values. They translate each preparation rejection to the exception category shown above; exact exception text is preserved where compatible but is not a machine-readable contract. A `stale_state` or `stream_closed` commit rejection raises `RuntimeError`; any other commit rejection from a component façade also raises `RuntimeError`, because it indicates a failed transaction-boundary invariant or configuration. Unexpected exceptions from clocks, validators, and event construction propagate unchanged. No façade silently retries a stale transition.

## 4. Event construction and canonical representation

State-owning components and other authorized event sources prepare event specifications, not canonical events. ExecutionRecord and ExecutionControl do so as part of PreparedTransition; sources that do not own a StateCell use PreparedEventBatch.

During commit, EventStream validates each specification against the registered emitter and event contract, then constructs the canonical immutable `ExecutionEvent` values. EventStream assigns:

- `run_id`;
- monotonically increasing global `sequence`;
- `timestamp`;
- `source`, derived from the registered emitter identity;
- `contract_version`, derived from the event contract.

The emitter supplies only `event_type` and `data`. For `execution_record` events, `data` has one uniform envelope: `_record` contains exactly the three metadata keys `plan_operation_id`, `operation_id`, and `implementation_id` (using `None` when a value does not apply); `payload` contains the event-specific data mapping. The event contract validates this envelope. `ExecutionRecord` projection filters canonical events by `source == "execution_record"`, reads the envelope without inference or repair, and exposes `payload` as the legacy typed event's `data` while exposing the three metadata values as its existing attributes. The projected `ExecutionEvent` retains the exact canonical event object in a private, non-comparing, non-repr reference and exposes it through a read-only `canonical_event` property. Its existing public fields and constructor order remain compatible; a read-only `run_id` property delegates to the canonical event. Thus the projection preserves canonical identity, `run_id`, `sequence`, and `timestamp` without creating a second event identity or local sequence.
The existing built-in ExecutionRecord event inventory and payload contracts are:

| Event type | Required `_record` metadata | `payload` |
|---|---|---|
| `record_created` | All three values `None` | Empty mapping. |
| `plan_validation_completed` | All three values `None` | `valid` (boolean), `error_count` (non-negative integer). |
| `execution_started` | All three values `None` | `operation_count` (positive integer). |
| `authorization_result_recorded`, `authorization_result_updated` | `plan_operation_id`, matching `operation_id`; `implementation_id=None` | Empty mapping. |
| `precondition_result_recorded`, `precondition_result_updated` | `plan_operation_id`, matching `operation_id`; `implementation_id=None` | Empty mapping. |
| `availability_result_recorded`, `availability_result_updated` | `plan_operation_id`, matching `operation_id`; `implementation_id=None` | Empty mapping. |
| `operation_result_updated` | `plan_operation_id`, matching `operation_id`; `implementation_id=None` | `execution_status`: one of `not_started`, `running`, `succeeded`, `failed`, `blocked`, `indeterminate`. |
| `verification_result_recorded` | `plan_operation_id`, matching `operation_id`; `implementation_id=None` | `verification_status`: `verified`, `failed`, or `not_verifiable`. |
| `follow_up_started` | All three values `None` | `deadline`: timezone-aware ISO-8601 datetime string. |
| `follow_up_item_finalized` | `plan_operation_id`, matching `operation_id`; `implementation_id=None` | `category`, `work_kind`, `status`, `admission_id`, `work_id`, `reason`. |
| `execution_closed` | All three values `None` | `status`: an admitted terminal ExecutionStatus. |

All three `_record` keys are present in every envelope; non-applicable values are explicitly `None`. The listed payload keys are exact for the built-in events. A validation failure publishes `plan_validation_completed` followed by `execution_closed` in the same transition/commit.

`record_event` is the compatibility path for additional coordinator lifecycle event types. It cannot reserve or introduce an event type: the Coordinator must have registered its EventContract before the run accepts work. Its metadata is optional except that `operation_id` requires `plan_operation_id`, and a supplied operation identifier must match the validated plan. Its payload is checked by that event type's own registered contract; there is no permissive catch-all payload contract.

The complete event batch is validated and constructed before any observable state or history is changed. Sequence values are provisional during preparation; a rejected batch consumes none of them.

ExecutionRecord and ExecutionControl may expose component-specific typed projections for compatibility and domain convenience. Such projections are derived from canonical events and are not independently appended, sequenced, or treated as authoritative histories.

## 5. EventStream.commit()

The conceptual operation is:

```python
result = event_stream.commit(
    record_transition,
    control_transition,
    coordinator_event_batch,
)
```

It accepts one or more commit items in caller-specified order. Each item is either a `PreparedTransition`, which contains one StateCell replacement and its associated event specifications, or a `PreparedEventBatch`, which contains event specifications only and no StateCell replacement. A single commit may combine transitions for multiple StateCells with one or more event-only batches. `EventStream.commit_and_close()` uses the same validation and publication rules but marks the stream closed in the same lock-protected publication phase. If validation or construction fails, the stream remains open and no state or history changes. This operation is used when finalization must make the record, control scope, canonical events, and rejection of all later commits visible as one transition. Neither method provides a separate event-append path.

The operation follows these phases:

1. Acquire the per-run shared synchronization lock.
2. Apply the normative validation priority below. The first failing category determines the returned `rejection_reason`; lower-priority checks need not run:
   1. **Stream state:** reject if the stream is closed.
   2. **Commit structure:** reject an empty commit, an invalid item, or a malformed commit item.
   3. **Cell uniqueness:** reject if a StateCell appears more than once in the batch.
   4. **Registration and authorization:** verify that each cell is registered in this EventStream, its `run_id` matches, and its owner/emitter association is valid; verify that every event-only emitter is registered and authorized.
   5. **State consistency:** compare each `expected_state` with the current cell state by identity and verify that each `new_state` has the exact registered state type.
   6. **Events:** validate every event specification, event type, contract, authorization rule, and event data value.
3. Construct and freeze every canonical event, assigning the contiguous sequence range and timestamps in commit-item order and, within each item, specification order.
4. Prepare the complete replacement canonical history without mutating the currently visible history.
5. Enter the commit phase: replace the prepared StateCell references and publish the prepared history reference while still holding the shared lock. For `commit_and_close()`, set the stream's closed flag in this same phase, after all validation and construction have succeeded.
6. Release the lock and return the successful CommitResult.

This validation priority is normative, including when a batch contains multiple independent defects. It makes rejection classification deterministic. All checks within a category must also use a deterministic traversal order (commit-item order, then event-specification order) so that the reported reason does not depend on incidental container iteration.

All validation, data freezing, timestamp acquisition, event construction, and allocation of the replacement history occur before the commit phase. The commit phase is restricted to no-fail reference publication through the transaction's internal StateCell and history storage primitives. Those primitives must not invoke user-defined attribute hooks, callbacks, descriptors, validators, or other external code. No business logic or allocation is permitted in this phase. The implementation must preserve this invariant in its concrete storage design; if it cannot, it does not satisfy this contract.

Because all public readers use the same lock, they observe either the complete pre-commit state and history or the complete post-commit state and history. They cannot observe an intermediate combination.

### Publication and failure invariants

The following invariants are normative:

1. **Single commit boundary.** The shared per-run lock is acquired before inspecting mutable transaction state and remains held through validation, construction, publication, and determination of the result. No competing commit, close operation, registration operation, or synchronized read for that run may interleave with these steps. For `commit_and_close()`, the closed flag is published under this same lock; therefore no later commit can interleave between final state publication and stream closure.
2. **No mutation during preparation.** Before publication, the commit operation may allocate temporary objects and invoke the registered event-data validators and clock, but it must not change any StateCell, canonical history reference, sequence state, registration metadata, or closed state. `commit_and_close()` changes the closed state only in the final publication phase. Sequence numbers are derived provisionally from the current history length and become consumed only through successful history publication.
3. **Pure validation callbacks.** Event-contract validators are required to be deterministic, side-effect-free functions of the supplied immutable event data. They must not mutate transaction-managed state, call back into the same EventStream, or perform externally visible actions. A validator returning exactly `False` or raising `TypeError` or `ValueError` produces the expected `invalid_event_data` rejection. Any other exception propagates as an unexpected failure. The clock is called only before publication; it must return a timezone-aware datetime. Clock exceptions and invalid timestamps propagate as unexpected failures and leave transaction-managed state unchanged. Clock/validator external side effects are outside the transaction guarantee and therefore prohibited by these callback contracts.
4. **Complete construction before publication.** All event data freezing, contract validation, timestamp acquisition, canonical event construction, sequence assignment, replacement-history allocation, and successful CommitResult construction must finish before the first StateCell or history reference is replaced. The successful result contains the exact canonical event tuple that will be published.
5. **No-fail publication primitives.** The publication phase may perform only direct replacement of private storage references on implementation-controlled objects with plain storage semantics. It must not call validators, clocks, callbacks, descriptors, properties, custom setters, user-defined equality/hash methods, or allocate collections or event objects. StateCell and EventStream storage must be designed so these assignments do not dispatch to user-defined code. If a proposed implementation requires any potentially failing or externally controlled operation during publication, that implementation is non-conforming.
6. **Publication order is not externally observable.** StateCell references may be replaced in deterministic commit-item order, followed by the canonical history reference. The lock remains held throughout. Since all public readers and competing writers must acquire that lock, no conforming observer can see an intermediate publication state.
7. **Success result is ready before commit.** The successful CommitResult is allocated before publication. After the first publication assignment, the remaining operations are limited to the no-fail reference replacements and release of the lock; no result conversion, formatting, logging callback, or other fallible work is part of the commit path.
8. **Expected rejection is a no-op.** Any expected validation rejection returns its stable rejection code and leaves every StateCell reference, the canonical history reference, and the next sequence position unchanged. No partial events are returned.
9. **Unexpected pre-publication failure is a no-op.** If lock-protected validation, a pure validator, the clock, freezing, event construction, history allocation, or successful-result construction raises before publication begins, the exception propagates and all transaction-managed state remains unchanged. The exception is not converted into a CommitResult rejection.
10. **No rollback protocol.** The implementation must make publication itself a no-fail sequence of internal reference assignments. It must not depend on compensating rollback after partial publication. Catastrophic interpreter/process failure, machine failure, or violations of the internal storage assumptions are outside the in-process logical atomicity guarantee.
11. **Lock release.** The lock is released on every exit path, including expected rejection and propagated exception. A context-manager/finally-based critical section is an implementation option, provided it does not weaken the publication invariants.
12. **Reentrancy is prohibited.** Validators and the clock must not re-enter commit, close, registration, or synchronized reads on the same EventStream while its non-reentrant lock is held. This avoids deadlock and preserves a single, serial transaction boundary.

The guarantee is logical atomicity for cooperating in-process readers and writers, not hardware-level multiword atomicity. Code that reads private storage without acquiring the shared lock is outside the contract.

The lock is per execution. Different runs have independent state cells, streams, histories, and transaction boundaries.

## 6. Event-only batches

Some events describe administrative or observational activity without changing the state owned by ExecutionRecord or ExecutionControl. Coordinator lifecycle events are one example.

A `PreparedEventBatch` represents a non-empty ordered collection of event specifications plus the registered, source-bound emitter authorized to emit them. It does not contain a StateCell and does not propose a state change. An empty PreparedEventBatch is invalid and is rejected without changing state, history, or sequence. Its emitter must be registered for this EventStream's `run_id`, and the event contracts must authorize that source for each event type.

A PreparedEventBatch is submitted to the same `EventStream.commit()` operation as PreparedTransition objects. Its events participate in the same validation, sequence assignment, all-or-nothing behavior, and canonical history publication. Event-only batches cannot bypass commit through a direct append operation. If an `EventEmitter.record()` convenience method is retained, it must act only as a façade that creates a PreparedEventBatch and submits it to `EventStream.commit()`; it must not append to canonical history directly. No public or internal event-writing path may bypass this transaction boundary. A commit containing only event batches is valid; a commit with no items is rejected as an invalid empty batch and changes nothing.

## 7. CommitResult and rejection semantics

The conceptual result is an immutable `CommitResult` containing:

| Field | Meaning |
|---|---|
| `committed` | Whether the complete batch was committed. |
| `events` | The canonical events created by a successful commit, in global sequence order; empty on rejection. |
| `rejection_reason` | A stable reason code for an expected rejection; absent on success. |

Expected rejection reasons use the following stable string codes. These names are part of the commit-result contract and are not free-form messages.

| Priority category | Stable code | Meaning |
|---|---|---|
| Stream state | `stream_closed` | The EventStream has already been closed. |
| Commit structure | `empty_batch` | No commit items were supplied, or a PreparedEventBatch contains no event specifications. This preserves the existing event-only API code for both empty cases. |
| Commit structure | `invalid_commit_item` | A supplied item is neither a PreparedTransition nor a PreparedEventBatch. |
| Commit structure | `invalid_prepared_transition` | A transition has malformed structural fields or invalid field types. |
| Commit structure | `invalid_prepared_event_batch` | An event-only batch has malformed structural fields, including an invalid events collection. |
| Commit structure | `invalid_event_specification` | An item in an event collection is not an EventSpecification. |
| Cell uniqueness | `duplicate_state_cell` | The same StateCell identity occurs more than once in one commit. |
| Registration and authorization | `invalid_state_cell` | A transition's state_cell field is not a StateCell instance. |
| Registration and authorization | `state_cell_not_registered` | The StateCell is not registered with this EventStream. |
| Registration and authorization | `state_cell_run_mismatch` | The StateCell belongs to a different run/stream synchronization domain. |
| Registration and authorization | `state_cell_emitter_mismatch` | The transition emitter is not the exact emitter registered for that StateCell, or its source does not correspond to the cell's registered owner. |
| Registration and authorization | `invalid_emitter` | The emitter is malformed, forged, belongs to another EventStream, or is not registered with this EventStream. This retains the existing event-only API code. |
| State consistency | `stale_state` | The current StateCell value is not the exact expected_state object. |
| State consistency | `invalid_state_type` | The proposed new_state does not have the exact type fixed at StateCell registration. |
| Events | `invalid_event_type` | The event_type is not a non-empty string. |
| Events | `unknown_event_type` | No event contract is registered for the supplied event_type. |
| Events | `emitter_not_authorized` | The registered emitter's source is not authorized by the event contract. |
| Events | `invalid_event_data` | Event data is not a mapping, contains unsupported values, or fails the event contract validator. |

The validation-priority categories in section 5 govern which code is returned when a commit contains multiple defects. Within a category, the first defect in deterministic commit-item order and then event-specification order is reported. The codes above classify expected input/contract rejections; unexpected failures in internal code, clock functions, or validators are exceptions and are not converted into these codes.

The current event-only implementation already exposes `stream_closed`, `empty_batch`, `invalid_commit_item`, `invalid_emitter`, `invalid_event_specification`, `invalid_event_type`, `unknown_event_type`, `emitter_not_authorized`, and `invalid_event_data`. Those existing spellings are retained for compatibility. The additional codes are specified for the integrated StateCell/PreparedTransition increment.

The concrete Python representation may be a string-valued enum or validated string constants, but externally visible values must match this table exactly. The result must provide enough information to distinguish the rejection category without exposing mutable internals. Component-level PreparationResult rejection codes are a separate domain contract and are defined by ExecutionRecord or ExecutionControl, not by CommitResult.

An expected rejection returns `committed = false`, no canonical events, and a rejection reason. It changes no StateCell, canonical history, or sequence counter.

Expected rejections are represented by CommitResult rather than exceptions. Exceptions are reserved for unexpected internal failures or programming errors. Such failures must not be misreported as a successful commit. The implementation must keep all potentially failing work outside the publication phase so that ordinary validation and construction failures cannot produce partial publication.

## 8. Multi-event and multi-component transactions

One PreparedTransition may contain zero or more event specifications. All events belonging to that transition are committed together. A PreparedEventBatch may likewise contain one or more event specifications without a state transition.

A commit may include transitions for both ExecutionRecord and ExecutionControl, together with event-only batches such as Coordinator events. All state replacements and all event specifications form one indivisible observable transaction.

For example, a control transition that acknowledges an interruption may be committed together with the corresponding execution-record update when the domain operation requires both. The event sequence order is the order of commit items supplied by the caller; within each item, it is the order of that item's event specifications. This rule applies equally to PreparedTransition and PreparedEventBatch.

A transition that contains several event specifications is rejected as a whole if any one event is invalid. No prefix of the batch is appended and no sequence is consumed.

## 9. Read synchronization and projections

Every public read that could expose transaction-managed information must participate in the same synchronization boundary, including:

- current ExecutionRecord state and results;
- current ExecutionControl state;
- canonical EventStream history and filtered history queries;
- ExecutionRecord and ExecutionControl typed event projections;
- immutable views combining state and event information.

A view that combines multiple StateCells and event history must be assembled while holding the shared lock. It must return immutable snapshots or immutable values, not mutable internal references.

A read-only projection may filter or convert canonical events, but it must preserve their original global sequence and must not create a second event identity or sequence domain.

## 10. Closure

EventStream closure is serialized through the same synchronization boundary. Once closure succeeds, no subsequent event commit is accepted. Closure preserves the canonical history.

The Coordinator remains responsible for definitive per-run stream closure after Executor has completed its permitted work and ExecutionRecord has been closed. No event is appended after successful stream closure; closure is represented by the stream's closed state.

## 11. Guarantees and explicit non-goals

This contract guarantees:

- one canonical event history and one global sequence per run;
- atomic logical visibility of related state and event changes to in-process readers;
- all-or-nothing validation and construction of a commit batch;
- no state, history, or sequence mutation on expected rejection;
- isolation of transaction state between runs.

It does not guarantee:

- durability across process or machine failure;
- rollback of external application effects;
- forced interruption of arbitrary synchronous collaborators;
- cross-process or distributed transactions;
- a specific execution technology;
- a particular public Python signature beyond the conceptual contracts stated here.

The exact Python class definitions, result reason-code type, and integration with existing dataclasses remain implementation decisions. The synchronization mechanism is specified: one per-run `Lock` is shared by EventStream and all StateCells registered with it. Implementations must preserve the guarantees above.

## 12. Relationship to current implementation

The existing EventStream, ExecutionRecord, and ExecutionControl implementations were developed as standalone components and currently have their own state/event handling arrangements. Their existing tests establish only the behavior covered by those implementations; they do not establish this integrated transaction contract.

Implementation of StateCell, PreparedTransition, PreparedEventBatch, shared read synchronization, canonical event projections, and EventStream.commit() is a subsequent increment. Until that work is implemented and tested, the integrated atomicity guarantee is an agreed architectural requirement, not a verified runtime capability.


## 13. Concrete Python implementation design

This section closes the Python-level design choices required by the preceding contracts. It selects internal representations and APIs without changing the conceptual ownership model or introducing a new execution model.

### 13.1 Module boundary

The transaction primitives remain in `coordinator/event_stream.py` for the first integrated increment:

- `StateCell`;
- `PreparedTransition`;
- `PreparationResult`;
- `PreparedEventBatch`;
- `EventSpecification`;
- `ExecutionEvent`;
- `CommitResult`;
- `EventEmitter`;
- `EventStream` and its immutable snapshot type.

No separate transaction module is introduced. The state-owning domain models remain in `execution_record.py` and `execution_control.py`; those modules import the transaction primitives and do not own copies of them. This keeps transaction policy centralized without moving domain rules into EventStream.

### 13.2 StateCell representation and registration

`StateCell` is a small identity-based internal class with slots for exactly two values: the current state reference and the shared `threading.Lock`. It has no generated equality, hash, or representation behavior, no public setter, and no public mutation method. Its only supported public operation is `read()`. Subclassing is prohibited. Construction is restricted to EventStream's internal registration path; this is an API boundary, not a security boundary against arbitrary code executing in the same Python process.

`read()` acquires the shared lock and returns the current state object. The returned object is safe to share because the owning component guarantees deep immutability.

EventStream keeps a private identity registry:

- key: `id(state_cell)`;
- value: an immutable registration record containing a strong reference to the exact cell, owner, exact emitter object, run identifier, and registered state type.

Every lookup checks both the integer key and `registration.cell is supplied_cell`. The strong reference prevents object collection and identifier reuse while registered. The registry is never keyed by StateCell equality or hashing. Only the two initially admitted owners, `execution_record` and `execution_control`, are accepted, with one cell per owner per stream.

Emitter registration uses the same identity-safe pattern: a private mapping keyed by `id(emitter)`, retaining the exact emitter object and checking identity with `is`. EventEmitter equality must not make a separately constructed but structurally equal handle count as registered. Existing capability-token and source checks remain additional validation, not substitutes for identity registration.

Registration is performed under the shared lock. It rejects a closed stream, an unsupported or duplicate owner, a non-registered emitter, an emitter whose source is not the owner, or an invalid initial state. The registered state type is exactly `type(initial_state)`. Registration does not emit an event or consume an event sequence. The initial state is supplied once by its owner during run-context construction.

The StateCell receives the exact Lock object created by EventStream. No RLock or second per-component lock is introduced. EventStream commit accesses the cell's private slot directly while holding that lock; it never calls `read()` from inside the critical section.

### 13.3 Immutable state models

ExecutionRecord and ExecutionControl each use one frozen, slotted state dataclass as the complete observable state stored in their StateCell.

The ExecutionRecord state contains all currently observable record fields: status, lifecycle timestamps, validation snapshot, validated plan and signature, authorization/precondition/availability results, operation results, verification results, and follow-up timing. Collection fields are tuples or immutable mappings. Existing immutable result dataclasses are reused where their contracts already fit.

The ExecutionControl state contains control status, interruption cause and canonical interruption sequence, pending request identifier, immutable request-status mapping, scope-closed state, and active deadline/scope data. Remaining time is derived when building the view; it is never stored as a mutable countdown.

Run identity, plan identity where applicable, injected clocks, EventStream references, StateCell references, and emitter handles are component binding metadata, not part of the replaceable state value. They are fixed during construction.

A state replacement is always a complete new state object. No state field or nested collection is mutated in place. The owning component is responsible for deep immutability; EventStream validates only the exact top-level registered type and does not recursively freeze arbitrary state values.

### 13.4 PreparedTransition and PreparationResult

`PreparedTransition` is a frozen, slotted value with exactly these fields:

- `state_cell`;
- `expected_state`;
- `new_state`;
- `emitter`;
- `events`.

Its event collection is normalized to a tuple. Its constructor checks the structural field types and that every event member is an `EventSpecification`; it does not inspect EventStream registration metadata. Commit repeats defensive structural checks and returns the specified stable rejection code if a malformed object reaches the boundary despite normal construction.

`expected_state` is the exact object reference read by the owner before it computed the transition. Commit compares it to the currently stored reference with `is`. `new_state` must have exactly the registered state type. A transition may contain zero event specifications when a valid state-only transition is required; an event-only batch may not be empty.

`PreparationResult` is a frozen, slotted discriminated result with exactly one outcome:

- prepared: `transition` contains a PreparedTransition and `rejection_reason` is `None`;
- rejected: `transition` is `None` and `rejection_reason` is a non-empty component-defined string.

The constructor rejects both-fields-present and neither-field-present states. The component defines the functional rejection codes. They are not EventStream commit rejection codes.

Each existing state-mutating operation gains a corresponding `prepare_*` method. It applies the existing domain validation, reads the current immutable state, computes the complete replacement state and ordered event specifications, and returns PreparationResult. It performs no publication, event sequencing, or observable mutation. Existing public mutators remain compatibility façades: they call `prepare_*`, return the existing functional rejection shape when preparation is rejected, and otherwise call the associated EventStream's `commit(transition)`. They translate CommitResult back to their established public return type and preserve established exceptions wherever compatible. Any unavoidable behavior change must be documented and tested explicitly.

The Executor may call preparation methods directly and combine multiple transitions in one commit. A component may produce only one transition for its StateCell in a given commit; multiple changes to one component must be folded into one complete new state.

### 13.5 PreparedEventBatch and EventSpecification

`PreparedEventBatch` is a frozen, slotted value containing one exact registered emitter and a non-empty tuple of EventSpecification values. Construction normalizes the collection and checks structural types. Commit repeats defensive checks. A malformed batch is classified as `invalid_prepared_event_batch`; a non-EventSpecification member is classified as `invalid_event_specification`, following the validation-priority contract.

`EventSpecification` contains only `event_type` and `data`. It never accepts caller-selected source, run_id, sequence, timestamp, or contract version. Event data is copied and recursively frozen at the preparation boundary when it is a supported mapping. Commit validates it again, so bypassing ordinary constructors cannot bypass the transaction contract.

### 13.6 CommitResult and event compatibility

`CommitResult` remains frozen and contains:

- `committed: bool`;
- `events: tuple[ExecutionEvent, ...]`;
- `rejection_reason: str | None`.

Its valid outcomes are mutually exclusive. Success has a non-empty or empty event tuple as appropriate and no rejection reason; rejection has an empty event tuple and one stable rejection reason. State-only commits are therefore valid and may succeed with no canonical events. The existing event-only API still rejects an empty PreparedEventBatch and an empty commit.

The existing `EventAppendResult` remains the return type of `EventEmitter.record()`. That method constructs a one-event PreparedEventBatch, calls EventStream.commit(), and maps the CommitResult to the established `accepted`, `event`, and `reason` fields. It is not an independent append implementation.

EventStream's existing public history queries remain available. Their results are tuples of canonical ExecutionEvent objects. Existing event-only rejection strings remain unchanged. The new rejection codes apply to the integrated transition path and malformed integrated inputs.

### 13.7 Canonical commit algorithm

The implementation follows one explicit pipeline while holding the per-run Lock:

1. Check stream closure.
2. Check that at least one item was supplied and that every item has an admitted outer type and valid structure.
3. Detect duplicate StateCell identities.
4. Validate every StateCell and emitter identity, run binding, owner/source binding, and event-only emitter registration.
5. Validate expected-state identity and exact replacement-state type.
6. Validate event specifications in deterministic item/specification order: structure, event type, registered contract, source authorization, mapping shape, supported values, and pure contract validator.
7. Acquire one timestamp per canonical event from the EventStream clock; reject no timestamp by conversion. An invalid or failing clock propagates an exception.
8. Construct every canonical ExecutionEvent with contiguous provisional sequence numbers, build the complete replacement history tuple, and construct the successful CommitResult.
9. Retain references to all previous StateCell values until after the lock is released. This prevents destruction/finalization of replaced state objects during the publication sequence.
10. Publish each replacement state reference in commit-item order, then replace the canonical history reference. No callback, validator, clock, custom descriptor, collection allocation, or user-defined equality/hash operation is permitted in this phase.
11. Release the lock and return the already constructed result.

The history tuple remains the source of truth for the next sequence: the next sequence is `len(history) + 1`. No separately mutable sequence counter is maintained. This avoids a second piece of transaction state that could diverge from the published history.

The no-fail publication guarantee applies to implementation-controlled plain storage and ordinary in-process execution. It does not claim recovery from interpreter/process failure, asynchronous process termination, memory corruption, or malicious code deliberately bypassing private APIs. State objects and their nested values must not define finalizers or other behavior that can perform externally visible work when references are released.

### 13.8 Clock ownership and timestamps

EventStream is the sole authority for canonical event timestamps and calls its injected clock only during commit, after all expected validation checks and before publication. It validates that each returned value is a timezone-aware datetime. Clock failures and invalid values propagate as unexpected exceptions without publishing state or events.

Domain timestamps stored in ExecutionRecord or ExecutionControl are computed during preparation from an explicit timestamp supplied by the caller or from the component's injected clock, preserving the existing optional timestamp behavior. They are state data, not canonical event metadata. Their ordering constraints remain enforced by the owning component. The canonical event timestamp is assigned independently by EventStream; exact equality between a domain timestamp and its corresponding event timestamp is not required. Canonical event sequence, rather than timestamp equality, defines total event order.

No clock is called during publication. Validators and clocks must not re-enter the same EventStream or call synchronized reads while its non-reentrant Lock is held.

### 13.9 Coherent snapshots and typed projections

EventStream exposes one immutable per-run snapshot operation. Under the shared lock it captures:

- run identifier and closed state;
- the current immutable state reference for every registered owner;
- the canonical event-history tuple.

The returned snapshot contains immutable mappings and tuples. It holds references to immutable state objects; it does not copy or serialize domain state.

ExecutionRecord and ExecutionControl views are built from one such snapshot, selecting their owner state and filtering canonical events by the component's registered source/event types. A consumer requiring a view that combines record state, control state, and event history uses one snapshot, not several independent property reads. This guarantees that all parts correspond to the same commit boundary.

The Python snapshot value is a frozen, slotted `EventStreamSnapshot` with `run_id`, `closed`, `states`, and `events`. `states` is an immutable mapping from each registered owner to its exact current immutable state reference; `events` is the exact canonical history tuple. The snapshot captures all four fields while holding the shared Lock. It neither serializes nor deep-copies domain state.

Existing component properties remain read-only compatibility accessors. Each accessor obtains a synchronized snapshot and returns the relevant immutable value. The component's `events` property is a typed projection of canonical EventStream events; it does not expose or maintain a local list or local sequence. Projection preserves canonical `run_id`, sequence, timestamp, and identity. For ExecutionRecord, the projection uses the `_record`/`payload` envelope defined in section 4 and retains the exact canonical event reference. Missing or malformed envelope data is an invariant violation; projection does not infer, repair, or silently skip malformed events.

### 13.10 Closure and registration lifecycle

The Coordinator creates EventStream first, registers the fixed event contracts, registers source-bound emitters, then constructs and registers the ExecutionRecord and ExecutionControl StateCells. No state cell or emitter is registered after the run starts accepting work unless the architecture explicitly adds a later registration phase; for this increment, all registrations occur during context construction.

All registration and closure operations acquire the same Lock. Closure is idempotent. A commit racing with closure is serialized: it either completes before closure and is included in retained history, or observes the closed stream and is rejected with `stream_closed`. No commit can publish after closure.

The Coordinator remains responsible for definitive closure only after Executor has completed permitted follow-up and ExecutionRecord/ExecutionControl have reached their required terminal states. Closing EventStream does not append a synthetic event.

## 14. Migration of the existing components

The integrated increment replaces, rather than wraps, the current mutable state/event internals.

For ExecutionRecord, the constructor requires the run's `EventStream` and its already registered `execution_record` emitter explicitly, in addition to `run_id` and `plan_id`; it may receive the existing optional `created_at` value and an injected domain clock. It verifies that the stream's `run_id` matches and registers its initial state through that stream. The existing individual attributes and mutable result/event lists are consolidated into the frozen record-state value. Every current mutator is split into a pure preparation operation and a compatibility façade: `record_validation_result`, `start`, `record_stage_result`, `update_operation_result`, `record_verification_result`, `set_follow_up_window`, `record_event`, and `close` each gain a corresponding `prepare_*` operation. `prepare_record_event` produces one event specification and an otherwise unchanged state. The existing plan identity/signature checks, lifecycle rules, result validation, timestamp constraints, and closure rules remain domain responsibilities. Validation failure closes from `pending` as `validation_failed`; explicit exceptional closure from `pending` is additionally permitted only for `cancelled` and `initialization_failed`, without setting `started_at` or creating operation results. Ordinary explicit closure remains restricted to `running`. The `initialization_failed` value is a terminal ExecutionStatus. The constructor registers the initial `pending` StateCell and publishes `record_created` through `EventStream.commit()`; if that initial commit fails, construction aborts. In accordance with the Coordinator initialization-failure contract in `architecture.md` section 7.9, the Coordinator retains the existing EventStream history, records the administrative initialization failure outside the unavailable ExecutionRecord, and attempts to close the stream. That failed run context is never reused and a replacement ExecutionRecord is not registered in the same stream. The local event dataclass/list and local sequence are removed; public record events become the typed projection defined in section 4.

For ExecutionControl, the existing individual control fields, request-status dictionary, and local ControlEvent list are consolidated into the frozen control-state value. Request, withdrawal, acknowledgement, timeout, and close operations become preparation operations plus compatibility façades. The current cancellation/timeout race semantics, idempotency, request-status outcomes, and scope rules remain domain responsibilities. The local event dataclass/list and local sequence are removed; public control events become a typed projection of EventStream.

No component may call a private StateCell write operation. Only EventStream.commit() replaces registered state references. No component may append directly to canonical history. The existing public mutator APIs are not removed in this increment.

## 15. Verification requirements for the integrated increment

The implementation is not complete until the following test groups pass.

### 15.1 Primitive and registration tests

- StateCell reads return the exact current state object and use the shared lock.
- StateCell has no supported public mutation operation.
- Two cells with equal state values remain distinct identities.
- A cell is registered only once per owner and only in its creating stream.
- Registration rejects invalid owners, duplicate owners, wrong-run emitters, wrong-owner emitters, and closed streams.
- State type registration is exact; subclasses are rejected at commit.
- Emitter registration and validation use exact object identity, including structurally equal forged handles.

### 15.2 Commit validation and deterministic rejection tests

For every stable rejection code in section 7, include at least one focused test. Add multi-defect tests proving the normative category priority and deterministic item/specification traversal. Cover duplicate cells, stale state, exact type mismatch, foreign/unregistered cells, emitter mismatch, malformed transitions/batches/specifications, invalid event contracts, and event-data rejection.

### 15.3 Atomicity and failure tests

- A mixed record/control/event-only commit publishes every state and event together.
- Any expected rejection leaves all cell references and history unchanged.
- Validator, clock, event construction, history allocation, and result-construction failures before publication leave all state and history unchanged and propagate as specified.
- A commit with several events consumes no sequence on rejection or exception.
- State-only transitions succeed without consuming an event sequence.
- Publication order cannot be observed through public readers.
- Previous state references remain alive through publication and lock release.
- The Lock is released after success, expected rejection, and unexpected exceptions.

### 15.4 Concurrency and snapshot tests

- Concurrent commits produce one contiguous global event sequence without duplicates.
- Concurrent close and commit have exactly one serialized outcome.
- Concurrent registration and commit cannot expose partially registered metadata.
- Readers repeatedly taking combined snapshots observe only complete pre-commit or post-commit combinations.
- Record/control typed projections preserve canonical sequence and never create local event identities.
- A run's cells, emitters, history, and lock cannot be used to mutate another run.

### 15.5 Compatibility and regression tests

Retain and adapt the existing EventStream, ExecutionRecord, and ExecutionControl tests. Verify the public method signatures, established return structures, functional rejection reasons, exception behavior, event names/data, lifecycle semantics, cancellation idempotency, timeout ordering, and record closure behavior. Any intentionally changed behavior must have a specific test and a documented compatibility note.

For the ExecutionRecord migration, additionally verify:

- Every `prepare_*` method is observationally pure: no state reference, canonical history, or sequence changes before commit.
- Each prepared transition uses the exact state reference read during preparation; a competing commit makes it stale and the compatibility façade raises `RuntimeError` without retry.
- The frozen state and validated-plan snapshot contain no mutable nested values; a semantically equivalent Plan instance can start the execution, while changed content is rejected.
- The constructor's `record_created` event is canonical and committed with the initial state registration; an initialization commit failure aborts construction and the owning Coordinator discards that per-run context.
- `record_event` retains timestamp validation but exposes the canonical EventStream timestamp in the projected event; its caller-supplied timestamp is not substituted for canonical metadata.
- Pending exceptional closure is permitted only for `cancelled` and `initialization_failed`; neither path sets `started_at` or creates operation-result slots. Ordinary explicit closure from pending remains rejected.
- Each compatibility façade preserves its established public signature and `None` return value, while mapping preparation/commit failures to the documented exception categories.
- Projected events retain the exact canonical event reference, expose the canonical `run_id`, sequence, and timestamp, and preserve the existing typed event attributes and payload view.
- Every built-in event type in section 4 has a registered contract test for its exact `_record` envelope and payload schema, including rejection of missing, extra, mistyped, or inconsistent fields.
- A failed plan validation publishes `plan_validation_completed` and `execution_closed` together, with contiguous canonical sequences and no intermediate visible state.
- `record_event` rejects unregistered event types at the commit boundary and applies the specific registered payload validator; it never falls back to an unrestricted event schema.

The integrated suite includes Executor-level tests that commit prepared ExecutionRecord and ExecutionControl transitions together, verify canonical event ordering and coherent snapshots, and confirm that stale transitions reject both state changes. The validated-plan snapshot is also retained when validation is published through a directly prepared transition; an equivalent Plan instance can then start the record. The complete suite has been executed successfully with 318 tests, including deadline finalization, early closure, stale-state races, and rejection of post-closure work.

## 16. Implementation boundary

The core StateCell/EventStream transaction contract and both state-owning components are implemented. The initial Executor atomic-commit bridge is implemented separately from plan orchestration. This does not add a general Coordinator, select a thread/process/async execution mechanism for Coordinator lifecycle, introduce persistence, or expand the initial linear-plan model.

The current repository's `docs/architecture.md` remains authoritative for the broader Coordinator and execution lifecycle. This document is authoritative for the per-run state/event transaction boundary and its Python implementation design. If a future implementation detail conflicts with either contract, the conflict must be resolved in documentation before code is changed.


## 8. Atomic Follow-up finalization

`Executor.finalize_follow_up(status, timestamp)` is the authorized path for definitive closure after an acknowledged interruption and an active Follow-up window. It obtains one coherent `EventStreamSnapshot`, derives the pending-work inventory from that snapshot, and prepares one complete replacement transition for each state owner. If obligations remain before the deadline, finalization is rejected without mutation. If no obligations remain, closure may occur before the deadline. At or after the deadline, unresolved readiness, execution, and verification obligations are represented by `FollowUpResolution` values with statuses `unknown`, `indeterminate`, and `not_verifiable`, respectively. The record transition applies those outcomes and closes the record; the control transition finalizes every remaining admission and closes the work scope. Both transitions and their events are submitted through `EventStream.commit_and_close()`.

The stream's closed flag is published in the same critical section as both state replacements and canonical event history. A competing admission, completion, or result commit is therefore ordered wholly before finalization or rejected wholly after it. A rejected or stale finalization leaves the stream open and both state owners unchanged. The terminal execution status is supplied by the Coordinator; the Executor does not infer it from the pending-work inventory.
