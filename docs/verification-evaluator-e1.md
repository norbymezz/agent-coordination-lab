# Verification evaluator — E1

This increment introduces the generic verification contract. It does not integrate
verification into Executor orchestration and does not alter plan progression.

## Contract

- `VerificationDefinition` declares criteria as immutable
  `VerificationCriterion(criterion_id, description)` values. Criterion identifiers
  are stable and unique within an operation.
- `VerificationProvider` returns `VerificationEvidence`, containing observations
  for declared criteria. Each observation is `satisfied`, `not_satisfied`, or
  `unknown`, with safe evidence references and a stable reason code when unknown.
- The provider does not return or choose a `VerificationResult`.
- `VerificationEvaluator` validates the response and aggregates deterministically:
  - all criteria satisfied: `verified`;
  - at least one conclusive `not_satisfied`: `failed`;
  - unknown or incomplete evidence without a conclusive failure: `not_verifiable`.
- Timeout, exception, invalid response, unavailable control view, or disallowed
  scope yields `not_verifiable` with a stable sanitized reason code.
- Requests, effects/context views, provider evidence, and observations are immutable.
  The evaluator does not mutate ExecutionRecord or ExecutionControl.

## Scope

Only terminal dispatched outcomes (`succeeded`, `failed`, `indeterminate`)
may be verified. Normal `plan_execution` and the narrowly scoped
`post_interruption_follow_up` scope are accepted. New work in `interrupted`
or `closed` scope is rejected. The provider timeout is clamped to the remaining
control budget.

Executor integration, work-admission wiring, concrete HTTP provider composition,
and end-to-end follow-up behavior remain later increments.
