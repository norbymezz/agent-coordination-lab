# E3 — Sequential Executor

## Status

- Design: agreed.
- ExecutionContext contract: implemented and locally validated.
- Sequential plan orchestration: implemented and locally validated; the user confirmed 353 passing tests.
- Existing atomic record/control commit and Follow-up behavior: retained; this increment does not replace them.

## Scope

E3 extends the existing per-run Executor so it can progress through a complete validated linear plan, one operation at a time. The Executor owns progression and stage admission. It does not determine the Coordinator's final global status or implement multi-run lifecycle and Follow-up policy.

## Execution context

`ExecutionContext` is an immutable, recursively frozen contract with six explicit mapping scopes:

| Scope | Intended consumer |
|---|---|
| `actor` | Authorization |
| `resources` | Authorization and precondition evaluation |
| `application` | Authorization and precondition evaluation |
| `environment` | Authorization, precondition evaluation, and availability |
| `observations` | Verification |
| `evidence_sources` | Verification |

An omitted scope is an empty mapping. Empty means that no facts were supplied; it does not mean that the evaluator may infer facts from another scope. Mapping keys are strings, values must satisfy the recursive immutable-value contract already used by RuntimeContext, and cyclic or unsupported values are rejected.

`ExecutionContext.environment` is the canonical environment scope. The existing `RuntimeContext` still contains `environment` because availability probes and their restricted views consume it. During this compatibility phase, Executor entry must reject a mismatch between `ExecutionContext.environment` and `RuntimeContext.environment`. The two values are not independent sources of truth.

`RuntimeContext.implementation_config` remains the source of per-implementation configuration. It is not a substitute for actor, resource, application, observation, or evidence-source context.

## Executor entry contract

The intended public operation is:

```python
executor.execute(
    plan=plan,
    execution_context=execution_context,
    runtime_context=runtime_context,
    timeout_seconds=60,
)
```

The Executor is composed with the run's `ExecutionRecord`, `ExecutionControl`, `EventStream`, root admission gate, `AuthorizationEvaluator`, `ConditionEvaluator`, `Availability`, `Dispatcher`, `VerificationEvaluator`, and implementation `Registry`. The existing atomic-only constructor remains compatible: sequential collaborators may be omitted when an instance is used only for atomic commit/follow-up operations, but `execute()` requires all sequential collaborators.

## Sequential progression

For each operation in plan order:

1. Check current interruption and remaining execution budget.
2. Admit and effectively start the stage through the Executor-owned root gate.
3. Create a stage-scoped `WorkAdmissionRunner` with only the child-work kinds required by the stage.
4. Evaluate authorization. Continue only for `authorized`.
5. Evaluate preconditions. Continue only for `satisfied`.
6. Assess availability. Continue only for `available`.
7. Dispatch exactly one selected implementation.
8. If invocation effectively began, record the operation result and run independent verification.
9. Continue to the next operation only when verification is `verified`.

An invocation response of `failed` may still represent partial external effects. It must therefore be verified when dispatch began. If independent verification confirms the expected postconditions, the plan may continue. A verification result of `failed` or `not_verifiable` stops progression.

A dispatch rejected before invocation start must not be verified as though effects had occurred. A result arriving after interruption may be recorded as evidence, but it must not reopen plan progression. If acknowledgement leaves unresolved work (for example, a dispatched operation whose verification has not started), `execute()` returns with the record still running and the control scope interrupted. The Coordinator then decides whether to call the preserved `begin_follow_up()` API and sets the follow-up duration. If no unresolved work remains, Executor closes the record and control scope with the interruption outcome. E3 does not orchestrate Follow-up verification or choose the follow-up window; those responsibilities are specified in [Follow-up E4](follow-up-e4.md).

## State ownership and closure

- `ExecutionRecord` remains the authoritative lifecycle and result history.
- `ExecutionControl` remains the authority for interruption and admission state.
- `WorkAdmissionRunner` remains the narrow capability supplied to collaborators; collaborators do not receive either gate or `ExecutionControl`.
- Executor owns sequential progression and the plan-level `ExecutionStatus`. It closes the `ExecutionRecord` after normal execution; when interruption leaves unresolved work, it leaves the record open for Coordinator-owned Follow-up administration.
- Coordinator maps the closed plan outcome to its separate administrative run result and owns Follow-up duration policy. For ordinary completion, it closes the EventStream during administrative finalization after Executor has closed the record/control state. For Follow-up, the existing `finalize_follow_up()` transaction atomically closes record, control scope, and EventStream when Coordinator requests finalization.

Executor must preserve the existing `commit_prepared`, `begin_follow_up`, and `finalize_follow_up` behavior. E3 does not add automatic retries, parallelism, branches, loops, `$ref` resolution, forced cancellation of non-cooperative external calls, or multi-run coordination.

## Verification boundary

The E3 timeout is a cooperative budget. It can prevent later stages from starting and can constrain the timeout passed to providers, but it cannot forcibly stop a synchronous external call that ignores its timeout contract.

## Validation

E3 was locally validated on the `feat/sequential-executor-e3` branch: `python -m compileall coordinator tests` completed successfully and the user confirmed **353 tests passed**. `git diff --check` reported no errors and the working tree was clean. Follow-up orchestration remains outside E3 and is specified separately in [Follow-up E4](follow-up-e4.md).
