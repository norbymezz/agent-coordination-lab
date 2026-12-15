# E5 — General Coordinator: technical design

## Status

- The logical Coordinator lifecycle and responsibility boundary are already agreed in [Architecture, section 7.9](architecture.md#79-coordinator-component-contracts-and-ownership).
- This document translates that contract into an initial Python design.
- E5.1 implemented isolated per-run composition and immutable views. E5.2 adds ThreadPoolExecutor-backed asynchronous start and start/cancel arbitration. E5.3 integrates bounded Follow-up scheduling, restricted verification processing, typed finalization without a Follow-up window, and end-to-end administrative closure. E5.4 adds recovery of incomplete technical finalization and idempotent administrative closure.
- Implementation must preserve the existing E1–E4 contracts and the atomic EventStream boundary.

## Responsibility boundary

Coordinator owns run administration:

- allocate and retain run identifiers;
- create isolated per-run EventStream, ExecutionRecord, ExecutionControl, and Executor instances;
- accept one start request per run and serialize it against cancellation;
- run the Executor asynchronously;
- decide whether the interrupted run has at least one eligible verification obligation and therefore receives a bounded Follow-up window;
- own Follow-up duration/deadline policy and waiting;
- request technical finalization from Executor;
- derive the separate administrative result from the definitive ExecutionRecord status;
- expose immutable administrative views and retry only incomplete stream finalization.

Executor remains the sole owner of plan validation, operation progression, collaborator invocation, technical result recording, and plan-level ExecutionStatus. Coordinator must not dispatch operations, mutate ExecutionRecord directly during normal execution, or convert an interrupted plan into success.

## Proposed Python module and public types

Add `coordinator/coordinator.py`.

Public immutable types:

- `CoordinatorActionResult(accepted: bool, reason: str | None)`: result of start, cancellation, and finalization-retry requests.
- `CoordinatorExecutionView`: `run_id`, administrative `lifecycle`, administrative `result`, `created_at`, `start_requested_at`, `started_at`, `finished_at`, sanitized `failure_code`, optional immutable `ExecutionRecordView`, and immutable canonical `events`.
- `CoordinatorLifecycle`: `created | starting | running | finalizing | finished`.
- `AdministrativeResult`: `succeeded | failed | cancelled | initialization_failed`.

Private per-run storage is a `_RunEntry` containing the immutable run inputs and the per-run EventStream, ExecutionRecord, ExecutionControl, Executor, lifecycle metadata, and worker Future. Mutable administrative metadata is never returned directly.

## Proposed public API

```python
coordinator = Coordinator(
    authorization_evaluator=authorization_evaluator,
    condition_evaluator=condition_evaluator,
    verification_evaluator=verification_evaluator,
    registry=registry,
    follow_up_duration_seconds=follow_up_duration_seconds,
    max_workers=max_workers,
)

run_id = coordinator.create_execution(
    plan=plan,
    execution_context=execution_context,
    runtime_context=runtime_context,
    timeout_seconds=120,
)

submission = coordinator.execute(run_id)
cancellation = coordinator.cancel_execution(run_id)
view = coordinator.get_execution(run_id)
active = coordinator.get_active_executions()
retry = coordinator.retry_finalization(run_id)
coordinator.shutdown()
```

The caller supplies the Plan and immutable per-run ExecutionContext/RuntimeContext inputs, plus the plan timeout. The caller does not construct or select the Coordinator's shared evaluators, Registry, Availability, or Dispatcher. The Coordinator constructs the per-run stateful components and injects the shared collaborators into a fresh Executor.

`create_execution` allocates and stores the `run_id` before per-run initialization. Initialization failure is retained as a queryable run with administrative result `initialization_failed`; it is not allowed to disappear because construction failed partway through.

The Coordinator constructor receives shared collaborators only. They may be reused across runs only if they are safe for concurrent use and do not retain run-specific mutable state.

## Initial concurrency implementation choice

Use the standard-library `concurrent.futures.ThreadPoolExecutor` for asynchronous run execution. `max_workers` is explicit configuration. This is an implementation choice for the first Python Coordinator, not a conceptual requirement that prevents a later runtime replacement.

A Coordinator-wide lock protects the run registry and each run's administrative lifecycle transition. The lock is held only for short state transitions and start/cancel arbitration; it is never held while the Executor or a verification provider runs. EventStream continues to own the per-run shared lock for canonical technical state and history.

The worker performs a start-confirmation handshake under the Coordinator lock before calling `Executor.execute`. Cancellation and start confirmation therefore have exactly one winner:

- if cancellation wins while lifecycle is `created` or `starting`, the pending record/control state is finalized as pre-start cancellation and the worker is not permitted to enter Executor;
- if start confirmation wins, lifecycle becomes `running`, and cancellation is submitted to ExecutionControl using its existing request/acknowledgement semantics.

The Executor is never invoked before start confirmation. A worker launch or start-handshake failure is classified as `initialization_failed`.

`shutdown()` stops accepting new starts and shuts down the worker pool. It does not silently cancel running executions or rewrite their results. The implementation supports `shutdown(wait=True)` by default and `wait=False` without cancelling queued/running work (`cancel_futures=False`).

## Run creation and isolation

For each allocated run:

1. Construct an EventStream with the complete fixed event contracts required by ExecutionRecord and ExecutionControl.
2. Register the source-bound `execution_record` and `execution_control` emitters.
3. Construct one ExecutionRecord and one ExecutionControl against that exact stream and `run_id`.
4. Construct one Executor against those exact per-run components and the injected shared collaborators.
5. Store the private _RunEntry before returning the `run_id`.

No per-run component is shared across runs. The EventStream remains the canonical source for event sequence and atomic state/event commits. The Coordinator's administrative registry and lifecycle are protected by its own lock and exposed only through immutable views.

## Execution and administrative finalization

After the worker confirms start, it calls the synchronous E3 Executor. When Executor returns:

- If ExecutionRecord is terminal, Coordinator maps its status and closes the EventStream as ordinary administrative finalization.
- If ExecutionRecord remains open after acknowledged interruption, Coordinator asks Executor for a coherent pending-work snapshot.
- If the pending inventory is empty but the record remains open, Coordinator requests Executor's no-window interrupted finalization; otherwise it proceeds to ordinary administrative closure.
- If at least one terminal dispatched operation has an eligible verification obligation, Coordinator computes one bounded deadline, asks Executor to atomically start Follow-up, and asks Executor to process eligible verifications. Coordinator never invokes the provider or records verification results.
- Coordinator waits/rechecks only within the established deadline. When all obligations resolve, it requests early finalization; otherwise it requests deadline finalization.
- If pending work exists but no eligible verification exists, Coordinator does not open a Follow-up window. It requests Executor's no-window interrupted finalization, which records readiness as `unknown`, execution as `indeterminate`, and verification as `not_verifiable` with reason `interrupted_without_follow_up`, derives the terminal status from the acknowledged interruption cause, and closes record/control while leaving EventStream open for Coordinator's ordinary closure.

The final technical ExecutionStatus remains Executor-owned. In particular, Follow-up finalization derives `cancelled` versus `timed_out` from the authoritative acknowledged interruption cause; Coordinator supplies the finalization request/time, not an arbitrary technical status. Administrative mapping occurs only after definitive technical closure:

- ExecutionRecord `success` → `succeeded`;
- ExecutionRecord `cancelled` → `cancelled`;
- any other terminal plan status → `failed`;
- failure before Executor processing begins → `initialization_failed`.

For ordinary finalization, Coordinator closes EventStream after Executor has closed record/control. For Follow-up finalization, Executor performs the existing atomic record/control/EventStream close transaction at Coordinator's request. A failed stream close leaves the run in `finalizing`; `retry_finalization` retries only stream closure and never invokes Executor again. If Follow-up's atomic transaction already closed the stream, retry must recognize that and not issue a second close.

## Pre-start cancellation and initialization failure

Pre-start cancellation must use ExecutionControl's existing cancellation request and acknowledgement model. Because Executor has not begun, no operation result slots are created. ExecutionRecord supports closing from `pending` as `cancelled`; ExecutionControl is closed and EventStream is finalized. The start/cancel arbitration lock prevents the worker from entering Executor after cancellation wins.

Initialization failure after run-id allocation is retained. If ExecutionRecord exists, it is closed from `pending` with `initialization_failed`; ExecutionControl is closed; EventStream closure is attempted. If no record or stream could be constructed, the administrative view retains the sanitized failure code without fabricating missing technical objects. If stream closure cannot complete, lifecycle remains `finalizing`.

## Follow-up contract and finalization

The no-eligible-verification path is implemented by `Executor.finalize_interrupted(timestamp)`. It derives pending work from one coherent EventStream snapshot, records typed resolutions (`unknown`, `indeterminate`, `not_verifiable`) with reason `interrupted_without_follow_up`, derives the terminal ExecutionStatus from the acknowledged interruption cause, atomically closes ExecutionRecord and ExecutionControl, and leaves EventStream open for Coordinator administrative closure.

`Executor.finalize_follow_up(timestamp)` applies the same cause-derived status rule while atomically closing ExecutionRecord, ExecutionControl, and EventStream. Coordinator supplies the finalization time and policy decision, not an arbitrary technical status.

## Implementation progress

### E5.1 — Per-run composition and views

Implemented in `coordinator/coordinator.py`:

- immutable `CoordinatorActionResult` and `CoordinatorExecutionView` contracts;
- validated shared collaborator composition and explicit Follow-up/worker configuration;
- unique run-id allocation before per-run component construction;
- fixed EventContract registration for ExecutionRecord and ExecutionControl;
- isolated per-run EventStream, source-bound emitters, ExecutionRecord, ExecutionControl, and Executor;
- retained, queryable initialization failures with sanitized failure codes;
- immutable `get_execution()` and `get_active_executions()` snapshots.

### E5.2 — Asynchronous start and cancellation

Implemented in `coordinator/coordinator.py`:

- a bounded standard-library `ThreadPoolExecutor` using configured `max_workers`;
- one-shot asynchronous `execute(run_id)` submission and retained worker Future;
- worker start-confirmation handshake under the Coordinator lock;
- start/cancel arbitration: pre-start cancellation finalizes the pending record/control transaction and the queued worker cannot enter Executor;
- running cancellation is submitted through the existing `ExecutionControl.request_cancel()` contract;
- worker submission and start-handshake failures are retained as initialization failures;
- normal terminal record closure is followed by Coordinator-owned EventStream closure and administrative result mapping;
- retry of incomplete stream finalization without rerunning Executor;
- shutdown stops new starts and does not cancel or rewrite active runs.

Pre-start cancellation records the existing cancellation request and acknowledgement before atomically closing the pending ExecutionRecord and ExecutionControl with EventStream. It creates no operation-result slots. The Coordinator lock is held across the short arbitration/finalization transition, never across Executor execution.

Tests added in `GeneralCoordinatorExecutionTests` cover cancellation before start, cancellation winning while a worker is queued, start winning the handshake, cooperative cancellation while running, worker-submission failure, and isolation between two independently executed runs. The user confirmed **372 passing tests**, validating E5.2 locally.

### E5.3 — Bounded Follow-up lifecycle

Implemented in the current branch:

- Coordinator inspects Executor's coherent pending-work inventory after an interrupted execution returns.
- A Follow-up window is opened only when Executor identifies at least one verification obligation whose operation outcome is terminal. The FollowUpAdmissionGate remains authoritative at actual admission and checks pre-interruption invocation provenance.
- Coordinator owns one bounded duration/deadline and performs waiting/rechecks outside its lifecycle lock.
- Executor processes eligible verification obligations through the existing operation-bound runner. Coordinator never invokes verification providers or records their results.
- When obligations resolve, Executor finalizes early. At the deadline, Executor assigns the existing typed terminal resolutions and atomically closes ExecutionRecord, ExecutionControl, and EventStream.
- When there is no eligible verification, Executor's new `finalize_interrupted(timestamp)` assigns typed resolutions with reason `interrupted_without_follow_up` and atomically closes only ExecutionRecord and ExecutionControl. Coordinator then closes EventStream.
- Both finalization paths derive `cancelled` versus `timed_out` from the acknowledged ExecutionControl interruption cause. Coordinator no longer supplies an arbitrary technical status to Executor.
- `FollowUpResolution.reason` distinguishes deadline expiry from finalization without a Follow-up window.
- Tests cover readiness-only no-window closure, unresolved invocation finalization without a window, and Coordinator's eligible-verification path.

The E5.3 implementation was locally validated before E5.4. E5.4 has now also passed full local validation.

### E5.4 — Finalization recovery and idempotent closure

Implemented in the current branch:

- `Executor.finalize_pending_interruption(timestamp)` reconstructs the pending-interruption finalization decision from coherent EventStream and ExecutionRecord snapshots.
- It validates that the run is interrupted, checks Follow-up window consistency, and distinguishes unresolved Follow-up work from work whose deadline has expired.
- It delegates to the existing typed finalization paths. It does not resume the plan, redispatch operations, or rerun verification.
- `Coordinator.retry_finalization(run_id)` can recover a run whose technical finalization previously failed. It retries stale snapshots within a bounded number of attempts and recognizes when another concurrent retry has already completed closure.
- Administrative closure is completed only after technical state is definitively closed. Repeated and concurrent retries are idempotent.
- Tests cover recovery after transient finalization failure, concurrent retries, pending Follow-up work, expired Follow-up work, and administrative closure without reprocessing.

E5.4 implementation is present in the branch and has passed full local validation: compilation succeeded and all 437 tests passed.

## Validation plan

Tests must cover:

- isolated run construction and unique identifiers;
- initialization failures at each construction boundary and retained queryability;
- one-shot execution and immutable views;
- start/cancel races in both winning orders;
- cancellation before start without Executor entry or operation slots;
- Executor launch failure and sanitized initialization failure;
- ordinary success and each terminal ExecutionRecord status mapping;
- interruption with no pending work;
- interruption with pending work but no eligible verification;
- bounded Follow-up with eligible verification, early completion, and deadline expiry;
- pending readiness/execution/verification without eligible verification closes without opening a Follow-up window;
- terminal technical status is derived from the acknowledged interruption cause;
- no plan resumption, repeated dispatch, or Coordinator-side result recording;
- finalization failure and retry without re-execution;
- one run's failure/cancellation/finalization not affecting other runs;
- shutdown behavior;
- full test suite and documentation consistency.

The implementation is complete only when the full local suite passes and the user confirms the result.
