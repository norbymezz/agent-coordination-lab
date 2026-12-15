# E4 — Coordinator Follow-up Integration

## Status

- Conceptual scope: approved for this increment.
- Existing interruption, pending-work, follow-up admission, deadline, and atomic-finalization primitives: implemented and retained from earlier increments.
- Restricted `FollowUpVerificationRunner`: implemented; it uses `FollowUpAdmissionGate` to admit, effectively start, invoke, and complete one verification callback.
- `VerificationEvaluator`: accepts the shared narrow runner protocol, so normal and Follow-up work use the same evaluator without exposing admission gates to providers.
- `Executor.pending_work()` and `Executor.process_follow_up_verifications()` are implemented. The latter reuses the original plan and immutable execution context, admits only currently eligible terminal-operation verifications through `FollowUpAdmissionGate`, records results through `ExecutionRecord`, and never resumes plan progression or dispatch.
- Executor-side Follow-up verification integration: locally validated by the user with 360 passing tests.
- E5.3 now integrates this Executor-side capability into the multi-run Coordinator lifecycle, including bounded waiting/deadline scheduling and end-to-end finalization. The implementation is published and awaits local validation; see [Coordinator E5](coordinator-e5.md).

## Purpose

E4 defines and implements the Executor-side bounded Follow-up mechanisms. E5.3 integrates them into the Coordinator lifecycle. Neither increment recreates the existing interruption control, pending-work detection, admission gates, deadline state, or atomic finalization primitives.

The increment connects three existing responsibilities:

1. Executor stops plan progression and exposes the unresolved obligations left by an acknowledged interruption.
2. Coordinator decides whether a bounded Follow-up window is warranted and owns its duration policy.
3. Executor performs only the narrowly permitted post-interruption verification work and performs the technical atomic closure when Coordinator requests finalization.

E4 does not add plan resumption, new operation dispatch, readiness retries, automatic retries, or a second execution of the plan.

## Responsibility boundaries

### Executor

Executor remains the sole owner of plan progression and the only component authorized to incorporate evaluator and provider results into ExecutionRecord.

For Follow-up, Executor must:

- expose a coherent pending-work view derived from one EventStream snapshot;
- atomically start the Follow-up window through the existing record/control transition;
- process only eligible pending verification obligations;
- use the restricted FollowUpAdmissionGate for every post-interruption verification admission and effective start;
- record each resulting VerificationResult in ExecutionRecord;
- never resume plan progression or dispatch another semantic operation;
- atomically finalize ExecutionRecord, ExecutionControl, and EventStream through the existing finalization transaction.

The Follow-up verification path uses the original validated plan operation and the same immutable execution inputs and provider composition as the interrupted run. It must not accept replacement plan content or silently reconstruct context from unrelated state. The current Executor retains the original Plan, ExecutionContext, and RuntimeContext after successful validation/start; `process_follow_up_verifications()` reconstructs each verification request from those retained inputs and the authoritative terminal OperationResult in the current record snapshot.

### Coordinator

Coordinator remains the logical owner of execution administration and the policy decision around Follow-up. It must:

- observe the Executor result and determine whether unresolved obligations remain;
- decide whether the remaining obligations justify starting Follow-up;
- supply the Follow-up start time and deadline according to the configured duration policy;
- request Executor to process eligible verification obligations;
- wait, schedule, or otherwise arrange a later deadline check using the selected runtime mechanism;
- request finalization when all obligations are resolved or the deadline is reached;
- map the final ExecutionRecord status to the separate administrative result;
- retain the run and its history as specified by the Coordinator lifecycle.

The exact concurrency/scheduling mechanism is not prescribed by this increment. It must not change the state or admission semantics.

### FollowUpAdmissionGate

The existing FollowUpAdmissionGate remains the exclusive capability for post-interruption verification admission. It may admit verification only for a dispatched operation whose invocation admission was effectively started before interruption acknowledgement, whose operation result is terminal, and for which no verification result has already been recorded.

It cannot admit readiness work, invocation work, a new plan stage, or a new semantic operation. It cannot withdraw or replace the acknowledged interruption.

## Follow-up lifecycle

1. Executor returns after acknowledging interruption. It leaves the ExecutionRecord open only when unresolved obligations remain; it does not advance the plan.
2. Coordinator obtains the pending-work snapshot through Executor. The snapshot must be coherent and tied to the same run.
3. If there is no pending work, no Follow-up window is opened. Executor closes the record and control scope with the interruption outcome; the Coordinator completes the administrative lifecycle.
4. If pending work exists but there is no eligible verification obligation, Coordinator does not invent additional work. It requests finalization under the applicable policy; unresolved obligations receive the existing typed terminal resolutions.
5. If eligible verification exists, Coordinator chooses the bounded window and asks Executor to start it. Executor uses the existing atomic record/control Follow-up-start transition. A rejected or stale transition is not treated as a successful start.
6. Executor processes eligible verification obligations sequentially. Each admission must pass FollowUpAdmissionGate, be effectively started before the provider callback, and be completed whether the callback returns or raises. Results are incorporated by Executor only.
7. Coordinator requests early finalization when no obligations remain, or deadline finalization when the deadline is reached. Executor rechecks the authoritative snapshot and deadline; Coordinator's observation alone is not sufficient to close the run.
8. Executor resolves remaining obligations with the existing typed outcomes and atomically closes ExecutionRecord, ExecutionControl scope, and EventStream. The Coordinator then records the administrative result and completes its own lifecycle transition.

The finalization operation remains idempotently rejectable after closure. A race between verification completion and finalization is resolved by the EventStream commit boundary; a stale attempt must be retried from a fresh snapshot where the contract permits retry.

## Pending-work semantics

The existing pending-work categories remain authoritative:

- **Readiness:** an interrupted authorization, condition, or availability activity without its corresponding recorded stage result. Follow-up does not rerun it. If it remains unresolved at finalization, it is resolved as `unknown`.
- **Execution:** an invocation whose effective start is recorded but whose operation outcome is still `running`. Follow-up does not invoke it again. If it remains unresolved at finalization, it is resolved as `indeterminate`.
- **Verification:** a terminal dispatched operation without a recorded verification result. This is the only category that Follow-up may actively process. If it remains unresolved at finalization, it is resolved as `not_verifiable`.

A pending item is not permission to repeat its underlying work. The category and canonical admission provenance constrain what may happen next.

## EventStream closure and ownership

Coordinator owns the EventStream as a per-run resource and owns the administrative decision that the run is ready to finalize. Executor owns the technical state transition that closes the ExecutionRecord and ExecutionControl.

For Follow-up finalization, Executor submits the prepared record and control transitions through the existing EventStream atomic close operation. This single transaction also closes the stream, so no reader can observe a closed record/control with an open stream, or a closed stream with unresolved record/control state.

This is a deliberate delegation of the technical close operation, not a transfer of logical lifecycle ownership. Coordinator requests finalization and updates its administrative lifecycle only after the atomic close succeeds. It must not independently close the stream before the record/control transaction.

For normal completion or interruption with no pending obligations, Executor closes the record and control state through its existing commit boundary; Coordinator then closes EventStream during administrative finalization. The three-part atomic close transaction is specific to Follow-up finalization, where unresolved admissions must be resolved in the same transaction as record, control, and stream closure.

## Verification execution boundary

The existing VerificationEvaluator accepts a narrow `VerificationWorkRunner` protocol. Normal execution supplies the Executor-owned `WorkAdmissionRunner`; Follow-up supplies the operation-bound `FollowUpVerificationRunner`, implemented in `coordinator/follow_up_admission.py`. The adapter executes one callback through `FollowUpAdmissionGate` without exposing the gate or ExecutionControl to the provider. `Executor.process_follow_up_verifications()` takes a fresh coherent snapshot before each obligation, skips invocations whose outcome is still `running`, creates an operation-bound runner, calls the shared evaluator with the remaining Follow-up deadline, and records the resulting VerificationResult. It returns a fresh pending-work snapshot for Coordinator policy. It does not wait, schedule, extend the deadline, dispatch, or finalize.

The adapter must enforce this sequence:

1. Admit the exact eligible operation through FollowUpAdmissionGate.
2. Start the returned follow-up verification permit.
3. Invoke the verification provider only after successful effective start.
4. Complete the same permit on every callback exit path.
5. Translate admission, start, completion, timeout, and provider failures into the existing fail-closed verification result contract.

No ordinary stage gate may be reused to bypass the follow-up restrictions. The ordinary `WorkAdmissionRunner` remains valid only for plan-execution scope; Follow-up uses its dedicated adapter.

## Administrative result

The Coordinator's administrative result remains separate from the detailed ExecutionRecord status. Follow-up does not convert an interrupted or partially completed plan into success merely because a provider call returned. The final result is determined from the definitive ExecutionRecord status using the mapping in the Coordinator lifecycle contract.

## Explicit exclusions

E4 does not implement:

- multi-run concurrency policy or a specific async/thread/process mechanism;
- plan resumption or continuation after interruption;
- retry of authorization, conditions, availability, or invocation;
- new dispatches or new semantic operations after interruption;
- automatic extension of the Follow-up deadline;
- durable persistence across process failure;
- global task interpretation or replanning.

These require separate design decisions or later increments.

## Validation expectations

E4 tests must cover at least:

- Coordinator does not start Follow-up when there is no pending work;
- Follow-up is not started when no eligible verification obligation exists;
- Follow-up start uses one bounded deadline and the atomic record/control transition;
- only eligible pre-interruption dispatches can be verified;
- no new stage, invocation, or readiness work can be admitted after interruption;
- verification is effectively started before the provider is called and completed on all callback paths;
- verification results are recorded only by Executor;
- resolved obligations permit early finalization;
- deadline finalization assigns the correct typed resolution to each remaining category;
- completion/finalization races preserve atomicity and require a fresh snapshot when stale;
- EventStream cannot be closed independently of the record/control finalization transaction;
- Coordinator administrative status is derived only after definitive technical closure;
- the complete test suite passes and documentation matches the verified implementation.
