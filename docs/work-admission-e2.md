# E2 — Atomic work admission at collaborator boundaries

## Status

Implemented as a collaborator-boundary increment. The Executor does not yet construct or pass these runners; that wiring belongs to E3, when sequential plan-stage orchestration is implemented. Existing callers that omit `work_runner` retain the pre-E2 direct-call behavior for compatibility and isolated collaborator tests.

## Contract

`WorkAdmissionRunner` is a narrow, Executor-owned capability for one active plan stage. It holds the root Executor gate and the stage-scoped child gate internally. Collaborators receive the runner, not either gate and not `ExecutionControl`.

A collaborator submits one bounded unit with:

- a declared `WorkKind`;
- a unique stage-local `work_id`;
- a zero-argument callback containing only that unit of work.

The runner performs the following sequence:

1. The stage-scoped gate admits the child unit and returns its run-scoped permit.
2. The root Executor gate starts that permit. The canonical `work_started` event is committed before the callback is invoked.
3. The callback executes.
4. The stage-scoped gate completes the admission, including when the callback raises.

If admission or start is rejected, the callback is never invoked. The runner raises `WorkAdmissionRejected` with a stable control rejection reason. Collaborators translate that rejection into their existing fail-closed result contracts.

The runner does not expose event history, control state mutation, permits, or either gate to collaborators. Each runner is further restricted to an explicit subset of child-work kinds for its collaborator (for example, authorization receives only authorization-evaluation and consent kinds). It cannot create plan stages, widen its child-work kinds, or operate outside the stage permit from which it was created. The runner capability itself is immutable.

## Collaborator integration

The following collaborators accept an optional keyword-only `work_runner`:

| Collaborator | Child work kind | Admission granularity |
|---|---|---|
| `AuthorizationEvaluator` | `authorization_evaluation` | Operation policy and each requirement policy check |
| `AuthorizationEvaluator` | `consent` | Each explicit consent request |
| `ConditionEvaluator` | `condition_evaluation` | One configured checker invocation |
| `Availability.assess` | `availability_probe` | One implementation candidate probe |
| `Dispatcher.dispatch` | `invocation` | The selected implementation invocation |
| `VerificationEvaluator` | `verification` | One provider verification invocation |

Each work identifier is derived from the plan-operation occurrence and the stable identity of the corresponding sub-operation or candidate. Different plan occurrences therefore remain distinct even when they use the same semantic operation.

The runner wraps only the external callable. Input validation, deterministic aggregation, result sanitization, and result construction remain outside the admitted callback and retain their existing collaborator ownership.

## API example

The Executor first admits and starts a plan stage, then creates a scoped runner for that stage:

```python
root_gate = create_executor_admission_gate(execution_control)
stage_admission = root_gate.admit_stage(
    admission_id="stage-1",
    work_id="authorization-stage",
    plan_operation_id="operation-1",
)
root_gate.start_stage(stage_admission.permit)

runner = create_stage_work_runner(
    root_gate,
    stage_admission.permit,
    allowed_work_kinds={"authorization_evaluation", "consent"},
)
result = authorization_evaluator.evaluate(
    request,
    timeout_seconds=10,
    work_runner=runner,
)
```

The example describes the E2 collaborator boundary. E3 will make stage admission, runner construction, collaborator invocation, and stage completion part of the full Executor orchestration.

## Compatibility and limits

- Omitting `work_runner` executes the callback directly. This preserves current isolated callers until E3 supplies the runner in every plan execution path.
- The runner is synchronous and cooperative. It does not forcibly interrupt a callback already started.
- The runner does not define plan progression, retry policy, global outcomes, or Follow-up duration.
- Follow-up verification continues to use the separate `FollowUpAdmissionGate`; this runner admits only normal plan-stage child work.
- A callback that starts must be completed in the admission ledger even if it raises. The collaborator's existing exception policy determines the returned domain result.
- This is an in-process capability boundary, not a security sandbox against arbitrary code executing in the same Python process.

## Validation

`tests/test_execution_control.py` covers the runner's admit → start → callback → complete sequence, completion after callback failure, rejection after interruption, and rejection of work kinds outside the stage capability. The complete suite must be run in the repository environment before this increment is considered verified.
