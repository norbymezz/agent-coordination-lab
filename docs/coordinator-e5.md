# E5 — General Coordinator: technical design

## Status

- The logical Coordinator lifecycle and responsibility boundary are already agreed in [Architecture, section 7.9](architecture.md#79-coordinator-component-contracts-and-ownership).
- This document translates that contract into an initial Python design.
- E5.1 implemented isolated per-run composition and immutable views. E5.2 adds ThreadPoolExecutor-backed asynchronous start, start/cancel arbitration, pre-start cancellation, cooperative cancellation requests during execution, worker-submission failure handling, ordinary terminal stream closure, finalization retry, and shutdown. Follow-up lifecycle and complete interrupted-run finalization remain pending.
- Implementation must preserve the existing E1–E4 contracts and the atomic EventStream boundary.

## Responsibility boundary

Coordinator owns run administration:

- allocate and retain run identifiers;
- create isolated per-run EventStream, ExecutionRecord, ExecutionControl, and Executor instances;
- accept one start request per run and serialize it against cancellation;
- run the Executor asynchronously;
- decide whether the interrupted run receives a bounded Follow-up window;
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
- If no pending work remains, the Executor should already have closed record/control; Coordinator closes the EventStream.
- If eligible verification work exists, Coordinator computes one bounded deadline from its configured Follow-up duration, asks Executor to atomically start Follow-up, and asks Executor to process the eligible verifications. Coordinator never invokes the provider or records verification results.
- If all pending obligations resolve, Coordinator requests early Follow-up finalization. If readiness/execution obligations remain, Coordinator waits only until the established deadline and then requests deadline finalization.
- If pending work exists but there is no eligible verification, Coordinator must not open a Follow-up verification window. It requests a distinct Executor-side interrupted finalization that assigns the existing typed terminal resolutions and closes record/control while leaving EventStream open for Coordinator's ordinary stream closure.

The final technical ExecutionStatus remains Executor-owned. In particular, Follow-up finalization derives `cancelled` versus `timed_out` from the authoritative acknowledged interruption cause; Coordinator supplies the finalization request/time, not an arbitrary technical status. Administrative mapping occurs only after definitive technical closure:

- ExecutionRecord `success` → `succeeded`;
- ExecutionRecord `cancelled` → `cancelled`;
- any other terminal plan status → `failed`;
- failure before Executor processing begins → `initialization_failed`.

For ordinary finalization, Coordinator closes EventStream after Executor has closed record/control. For Follow-up finalization, Executor performs the existing atomic record/control/EventStream close transaction at Coordinator's request. A failed stream close leaves the run in `finalizing`; `retry_finalization` retries only stream closure and never invokes Executor again. If Follow-up's atomic transaction already closed the stream, retry must recognize that and not issue a second close.

## Pre-start cancellation and initialization failure

Pre-start cancellation must use ExecutionControl's existing cancellation request and acknowledgement model. Because Executor has not begun, no operation result slots are created. ExecutionRecord supports closing from `pending` as `cancelled`; ExecutionControl is closed and EventStream is finalized. The start/cancel arbitration lock prevents the worker from entering Executor after cancellation wins.

Initialization failure after run-id allocation is retained. If ExecutionRecord exists, it is closed from `pending` with `initialization_failed`; ExecutionControl is closed; EventStream closure is attempted. If no record or stream could be constructed, the administrative view retains the sanitized failure code without fabricating missing technical objects. If stream closure cannot complete, lifecycle remains `finalizing`.

## Follow-up contract reconciliation required before implementation

The current E4 prose says Follow-up must not start when there is no eligible verification obligation, and also requires unresolved readiness/execution work to receive typed terminal resolutions. The current `Executor.finalize_follow_up` requires an already-started Follow-up window. These rules leave the no-eligible-verification path without a matching Executor finalization API.

The implementation must resolve this explicitly by adding an Executor-side interrupted-finalization operation for the no-eligible-verification path. It must:

- derive pending work from one coherent EventStream snapshot;
- assign the same typed resolutions already used at Follow-up deadline (`unknown`, `indeterminate`, `not_verifiable`);
- derive the terminal ExecutionStatus from the acknowledged interruption cause;
- atomically close ExecutionRecord and ExecutionControl;
- leave EventStream open for Coordinator administrative closure.

Likewise, `Executor.finalize_follow_up` should derive the technical terminal status from ExecutionControl rather than accept an arbitrary status from Coordinator. This preserves the documented ownership boundary.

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

Tests added in `GeneralCoordinatorExecutionTests` cover cancellation before start, cancellation winning while a worker is queued, start winning the handshake, cooperative cancellation while running, worker-submission failure, and isolation between two independently executed runs. The user must run the full local suite before E5.2 is considered validated.

Not yet implemented:

- Follow-up eligibility, bounded waiting, and deadline processing;
- interrupted-run finalization for the no-eligible-verification path;
- full administrative finalization for runs returned open by Executor pending-work detection;
- end-to-end Follow-up lifecycle and deadline retry behavior.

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
- no plan resumption, repeated dispatch, or Coordinator-side result recording;
- finalization failure and retry without re-execution;
- one run's failure/cancellation/finalization not affecting other runs;
- shutdown behavior;
- full test suite and documentation consistency.

The implementation is complete only when the full local suite passes and the user confirms the result.
