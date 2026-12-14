# Atomic state and event commit contract

## Status

**Agreed architectural contract; partially implemented.**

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

The complete ExecutionRecord state groups its execution status, creation/start/finish timestamps, validation snapshot, validated plan and its signature, operation identifiers, authorization/precondition/availability results, operation results, verification results, and follow-up timing data. The complete ExecutionControl state groups its control state, interruption cause and sequence, pending request identifier, request statuses, scope-closed flag, and the active deadline data needed to determine the applicable plan, operation, or follow-up time budget. Remaining time is derived when constructing `ExecutionControlView` from the stored deadline/scope data and the injected clock; it is not stored as a separately mutable countdown. Deadline selection and view construction must respect the shared synchronization boundary. Values and nested collections must be immutable snapshots. The run identity and injected collaborators (such as the control clock) are construction/binding metadata, not mutable state. Component event collections are not stored as independent histories: public typed event views are projections of the canonical EventStream history.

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

Existing public mutating methods remain as compatibility façades. Internally they call the corresponding `prepare_*` method and, when preparation succeeds, submit the transition to their associated per-run `EventStream.commit()`. They do not publish state or events directly. Their existing public signatures, return types, and error behavior are preserved wherever compatible with the transaction contract; any incompatibility must be identified explicitly rather than silently changing callers' expectations. This façade path commits one transition at a time, while the future Executor may call preparation methods directly and submit multiple prepared transitions together in one commit.

## 4. Event construction and canonical representation

State-owning components and other authorized event sources prepare event specifications, not canonical events. ExecutionRecord and ExecutionControl do so as part of PreparedTransition; sources that do not own a StateCell use PreparedEventBatch.

During commit, EventStream validates each specification against the registered emitter and event contract, then constructs the canonical immutable `ExecutionEvent` values. EventStream assigns:

- `run_id`;
- monotonically increasing global `sequence`;
- `timestamp`;
- `source`, derived from the registered emitter identity;
- `contract_version`, derived from the event contract.

The emitter supplies only `event_type` and `data`.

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

It accepts one or more commit items in caller-specified order. Each item is either a `PreparedTransition`, which contains one StateCell replacement and its associated event specifications, or a `PreparedEventBatch`, which contains event specifications only and no StateCell replacement. A single commit may combine transitions for multiple StateCells with one or more event-only batches. The conceptual API remains a single `EventStream.commit()` operation and does not provide a separate event-append path.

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
5. Enter the commit phase: replace the prepared StateCell references and publish the prepared history reference while still holding the shared lock.
6. Release the lock and return the successful CommitResult.

This validation priority is normative, including when a batch contains multiple independent defects. It makes rejection classification deterministic. All checks within a category must also use a deterministic traversal order (commit-item order, then event-specification order) so that the reported reason does not depend on incidental container iteration.

All validation, data freezing, timestamp acquisition, event construction, and allocation of the replacement history occur before the commit phase. The commit phase is restricted to no-fail reference publication through the transaction's internal StateCell and history storage primitives. Those primitives must not invoke user-defined attribute hooks, callbacks, descriptors, validators, or other external code. No business logic or allocation is permitted in this phase. The implementation must preserve this invariant in its concrete storage design; if it cannot, it does not satisfy this contract.

Because all public readers use the same lock, they observe either the complete pre-commit state and history or the complete post-commit state and history. They cannot observe an intermediate combination.

### Publication and failure invariants

The following invariants are normative:

1. **Single commit boundary.** The shared per-run lock is acquired before inspecting mutable transaction state and remains held through validation, construction, publication, and determination of the result. No competing commit, close operation, registration operation, or synchronized read for that run may interleave with these steps.
2. **No mutation during preparation.** Before publication, the commit operation may allocate temporary objects and invoke the registered event-data validators and clock, but it must not change any StateCell, canonical history reference, sequence state, registration metadata, or closed state. Sequence numbers are derived provisionally from the current history length and become consumed only through successful history publication.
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
