# Conceptual architecture

## Status and purpose

This document records the conceptual model agreed for Agent Coordination Lab and the concepts adapted from the `adaptive-application-agent` project.

It describes the conceptual model and records the initial technical contracts explicitly agreed for this project. Where a section defines a technical contract, that contract is intentional; details not specified there remain open. This document does not prescribe frameworks, packages, process boundaries, or deployment topology unless stated explicitly.

The status terms used here are:

- **Agreed:** explicitly accepted as part of this project's conceptual model.
- **Adapted reference:** a concept taken from another project's documentation and adjusted to this project's scope.
- **Open:** not yet decided.
- **Implemented:** present in the repository.
- **Verified:** exercised and supported by recorded test evidence.

An agreement in this document is not evidence that the corresponding functionality has been implemented.

## 1. Project objective

The laboratory explores how a system can interpret a user's request, resolve it into supported work, coordinate independent specialized agents, execute operations against real applications or services, and verify the resulting effects.

The initial experiment is deliberately narrow: create one PowerPoint slide from a local text file through independent processes, then inspect the saved artifact independently.

The longer-term direction is broader than this first application. The architecture should allow new operations, applications, providers, and execution mechanisms to be added without redefining the general semantics of the system.

## 2. Conceptual distinctions

The following terms must not be used interchangeably.

### 2.1 Task, goal, operation, procedure, and action

- **Task:** an assignment or request received from the user.
- **Goal:** a desired state or result, together with its completion conditions and constraints.
- **Semantic operation:** a unit of work that contributes to a goal and describes what is to be accomplished, independently of the mechanism used.
- **Procedure:** a concrete strategy for carrying out an operation. It may combine actions, observations, and other operations.
- **Elementary action:** an individual interaction performed by an execution mechanism, such as activating a control, typing text, or invoking an application command.

A task may contain multiple goals. A goal may require multiple operations. An operation may be carried out by a procedure containing multiple elementary actions.

These are conceptual levels, not a required software-module hierarchy.

### 2.2 Capabilities, implementations, and providers

- **Capability:** a functional possibility: what a system can do.
- **Implementation:** a concrete way of providing or invoking a capability.
- **Provider:** the application, operating system, service, device, or component that exposes an implementation.
- **Access mechanism:** the means by which an implementation is invoked, such as a user-interface control, keyboard input, or API.

A capability is not the same as an operation. An operation expresses the task to accomplish; it may require one or more capabilities.

The same capability may have different implementations or providers. Their behavior, constraints, and guarantees may differ.

### 2.3 Operation catalog and application-specific support

The system distinguishes the general meaning of an operation from the implementations available in a particular application or environment.

The general catalog defines recognized semantic operations. Application-specific support associates those operations with capabilities, implementations, providers, preconditions, and verification methods.

An operation may be conceptually recognized but unavailable in the current environment. The system must report that limitation rather than assume support or fabricate an execution path.

The catalog is authoritative for the operations the system is permitted to plan. An interpreter or language model may select and compose catalog entries; it cannot create new executable capabilities by generating an unknown operation identifier.

## 3. Semantic operation contract

An operation's conceptual contract should specify, as applicable:

- stable operation identifier and purpose;
- semantic inputs and their constraints;
- target and relevant context;
- required capabilities and dependencies;
- preconditions;
- expected result and postconditions;
- effects and scope;
- persistence and reversibility;
- risks and limitations;
- responsible execution component;
- result information;
- verification conditions and evidence requirements;
- applicable authorization requirements.

The broader semantic contract is represented in the initial catalog through the `OperationDefinition` data contract in section 6.1. The field structure is an agreed conceptual contract; it does not prescribe programming-language classes, serialization formats, or implementation mechanisms.

Parameters and assumptions must retain their origin where it matters. Explicit user input must be distinguishable from values inferred from context, proposed by the system, or supplied as provider defaults. Critical ambiguity must not be silently resolved.

## 4. Capability knowledge and availability

The system must distinguish the existence of a capability from its knowledge about that capability and from its availability for a particular execution.

Useful knowledge states are:

- **Unknown:** no relevant evidence is available.
- **Hypothesized:** capability existence or behavior is inferred but unconfirmed.
- **Identified:** evidence supports that the capability exists.
- **Characterized:** its relevant contract, constraints, and behavior are understood.
- **Validated:** a particular implementation has been tested against the relevant contract.

These labels describe epistemic status; they do not imply a mandatory linear progression.

Validation applies to a particular implementation under recorded conditions. It does not automatically validate every provider or environment. Relevant scope may include application/provider version, operating environment, parameters, and observed state.

Availability is contextual and time-dependent. Historical knowledge that an implementation worked does not prove it is available now. Current readiness and authorization must be evaluated for the actual task.

Evidence about a capability should retain its source and scope. Declaration, inspection, observation, experimentation, and transferred knowledge can identify candidates, but they do not all provide the same strength of validation.

## 5. Plans and composition

### 5.1 Plan contents

The interpreter does not have to return a single operation. It may produce an execution plan containing one or more catalog operations.

Examples:

- An elementary request may produce a plan with one operation.
- A functional request may produce one higher-level operation.
- A request involving multiple applications may produce a sequence of operations.

The plan is a coordinator-level representation of work. It is distinct from the procedure an agent uses internally to execute an individual operation.

### 5.2 Two forms of composition

Both forms are allowed:

- **Internal composition:** the plan contains a functional operation; its responsible agent carries out the required lower-level actions or procedure internally.
- **External composition:** the plan contains multiple operations; the coordinator controls their execution and passes results between them.

The existence of elementary operations does not require every higher-level operation to be decomposed into them.

### 5.3 Initial plan constraints

For the initial laboratory architecture, plans are linear sequences.

They do not initially include:
- conditional branches;
- loops;
- parallel execution;
- autonomous replanning during execution.

These are deliberate initial scope constraints, not claims that such structures are conceptually impossible. Introducing them requires a separate design decision.

### 5.4 Initial plan data contract

The initial declarative-plan increment uses two conceptual structures: `Plan` and `PlanOperation`. This is a data contract, not a decision about Python classes, serialization libraries, or implementation details.

A `Plan` represents one complete unit of work for the coordinator:

| Field | Type | Meaning |
|---|---|---|
| `plan_id` | string | Identifier of the plan. |
| `operations` | ordered list of `PlanOperation` | Operations that make up the plan, in execution order. |
A plan must contain at least one operation. Its list order defines the sequential execution order. The initial representation does not include branches, loops, or parallel execution.

Each `PlanOperation` represents one occurrence of a catalog operation within a particular plan:

| Field | Type | Meaning |
|---|---|---|
| `id` | string | Unique identifier for this operation occurrence within the plan. |
| `operation` | string | Identifier of the operation definition in the authoritative catalog. |
| `parameters` | object | Parameter values. The conceptual model allows literals or explicit references to earlier operation results; the current validator increment accepts literals only. |

The `id` and `operation` fields are distinct: the former identifies an occurrence in the plan; the latter identifies a reusable catalog definition.

A parameter reference uses the following conceptual form:

```json
{
  "$ref": {
    "plan_operation_id": "extract",
    "result_path": "data"
  }
}
```

A reference must identify an earlier operation in the same plan. The coordinator resolves it and supplies the resulting concrete value to the receiving operation. Agents do not resolve plan references and do not share internal result storage.

The plan contains intent, ordering, and input values or references. It does not contain execution results, runtime states, selected implementations, adapter identifiers, endpoints, or transport configuration. Execution outcomes belong to the `ExecutionRecord`; implementation selection belongs to availability assessment and dispatch.

The exact syntax and semantics of nested `result_path` expressions remain open. Timeout configuration and its placement in the plan representation also remain open; the agreed timeout behavior is specified separately in section 7.5. Additional plan metadata may be considered if a concrete requirement arises, but is not part of this initial contract.

### 5.5 References between operations

A later operation may explicitly refer to the result of an earlier operation.

The coordinator resolves such references and supplies the resulting value to the operation that needs it. Agents do not need to share temporary files or know one another's internal storage mechanisms.

References must point to an available result produced earlier in the same execution plan. Their validity and compatibility are checked before execution begins.

## 6. Authoritative operation catalog

The catalog is the authoritative description of the operations the system can plan and execute.

Each catalog entry is represented by an `OperationDefinition`, whose initial conceptual data contract is specified below.

### 6.1 OperationDefinition contract

An `OperationDefinition` describes a recognized semantic operation independently of the mechanism used to execute it.

| Field | Meaning |
|---|---|
| `operation_id` | Stable identifier of the operation. |
| `description` | What the operation does and the result it is intended to achieve. |
| `parameters` | Admitted inputs, including their types, required/optional status, and constraints. |
| `required_capabilities` | Functional capabilities needed to perform the operation. |
| `result_schema` | Structure and types of the expected operation result. |
| `preconditions` | Conditions that must hold before execution. |
| `effects` | Changes the operation may cause and their scope. |
| `authorization_requirements` | Applicable permission or authorization conditions for the operation. |
| `implementations` | References to concrete implementations capable of performing the operation. |
| `verification` | Conditions for establishing success, the evidence relevant to them, and the scope and limits of verification. |

The three precondition categories are:

- `environment`: relevant state of the execution environment.
- `resources`: relevant state of the resources involved.
- `application`: relevant state of the target application.

The three effect categories are:

- `state_changes`: changes to application or object state.
- `resource_changes`: creation, modification, or deletion of files and other persistent resources.
- `external_effects`: consequences outside the local execution environment.

An effect describes the affected object, the nature and scope of the change, and, where relevant, its persistence and reversibility.

Verification has three components:

- `criteria`: conditions that determine whether the operation's intended result has been achieved.
- `evidence`: observations or artifacts that can establish whether those criteria are met.
- `scope`: the part of the result covered by verification and the limits of that verification.

These categories describe semantic content, not prescribed technical checking procedures. In particular, preconditions do not encode implementation availability, and authorization requirements do not themselves perform authorization evaluation.

`required_capabilities` states what the operation needs functionally; `implementations` identifies concrete ways that may provide those capabilities. The selected implementation and the execution component responsible for a particular attempt are determined during contextual availability assessment and dispatch, not by the semantic meaning of the operation.

This contract does not prescribe programming-language classes, serialization formats, a fixed representation for nested values, or implementation-specific verification mechanisms. Those details remain separate design decisions.

The interpreter may use the catalog to understand available operations and produce plans. The coordinator uses it to validate and dispatch those plans.

Catalog membership alone does not prove that an implementation is currently available, compatible, validated, ready, or authorized. Those are separate determinations.

## 7. Validation, execution, and verification lifecycle

### 7.1 Validation before execution

The complete plan is validated before its first operation is executed. The current validator increment checks structural consistency and literal parameter values against the authoritative catalog. Result references are part of the broader plan model but are not accepted or resolved by this increment; their validation is deferred until reference handling is designed and implemented.

Current validation covers:

- the plan contains at least one operation;
- operation-instance identifiers are unique within the plan;
- every operation identifier exists in the authoritative catalog;
- no undeclared parameters are supplied;
- all required parameters are present;
- literal values match the declared primitive types (`string`, `integer`, `number`, `boolean`, `object`, or `array`);
- the reserved `$ref` marker is rejected rather than interpreted as a literal value.

A `ValidationResult` contains `valid`, `errors`, `warnings`, and `plan`. Each error or warning is a `ValidationIssue` with a stable `code`, a plan-relative `path`, and a human-readable `message`. The validated `plan` is returned only when there are no errors; otherwise it is `null`. The current implementation emits no warnings because no warning conditions have been defined.

The validator does not consult the implementation registry and does not determine whether an implementation is registered, configured, or currently available. Those checks belong to the availability assessment. It also does not evaluate live preconditions or authorization. The catalog may declare these requirements, but their runtime evaluators belong to the execution lifecycle and are not part of plan validation.

Plan validation checks the structural and semantic coherence of declared preconditions. It does not establish that the current environment already satisfies every precondition.

### 7.2 Per-operation authorization, precondition, and availability assessment

Each operation follows a per-operation readiness sequence immediately before dispatch: authorization, precondition evaluation, and then availability assessment. Each stage is evaluated against the current execution context; earlier operations may change the environment, resources, permissions, or application state and thereby affect later evaluations. A stage that blocks the operation prevents all subsequent stages and dispatch for that operation. Results from earlier operations are retained; later operations remain `not_started`.

For each required operation, Availability evaluates **all** implementation candidates declared by its `OperationDefinition`. It does not stop when it finds the first usable candidate. Each candidate retains its own assessment, including status, evidence, and reason:

- `available`: evidence establishes that the implementation can be used in the current context;
- `unavailable`: evidence establishes that it cannot be used;
- `unknown`: available information is insufficient to determine whether it can be used.

Only a candidate assessed as `available` is eligible for dispatch. The operation-level availability is derived from all candidate assessments:

| Candidate assessments | Operation availability |
|---|---|
| At least one `available` | `available` |
| All candidates are `unavailable` | `unavailable` |
| No candidate is `available`, and at least one is `unknown` | `unknown` |

Each candidate assessment retains `implementation_id`, `status`, `evidence`, and `reason`. The per-instance `AvailabilityResult` retains `plan_operation_id`, `operation_id`, aggregated `status`, the complete ordered list of candidate assessments, and an optional global `reason`. All declared candidates are evaluated, including candidates evaluated after another candidate has already been found `available`.

The distinction between `unavailable` and `unknown` must be preserved; lack of evidence is not proof of unavailability. Only the operation about to be dispatched is assessed at each step. An `unavailable` or `unknown` result blocks that operation and stops the plan at that point; it does not retroactively invalidate verified earlier operations.

Availability assessment does not select or invoke an implementation. The Dispatcher considers only candidates assessed as `available`. In the initial policy, each implementation has an explicitly declared integer priority, and the Dispatcher selects the available candidate with the highest numeric priority. Priority affects ordering among eligible candidates; it does not establish availability. If priorities tie, the candidate whose `implementation_id` is lexicographically smallest is selected, making the result deterministic.

If an operation declares no implementations, its availability is `unavailable`, with reason `no_implementations_declared`. If the catalog references an implementation that is absent from the registry, that candidate is `unavailable`, with reason `implementation_not_registered`. A registered implementation without an availability probe is `unknown`, unless other explicit contextual evidence is sufficient to establish its availability state.

Each registered implementation may provide its own availability probe. A probe is an invocable check that receives a restricted runtime-context view and returns a structured result containing `status` (`available`, `unavailable`, or `unknown`), `evidence`, and `reason`.

#### Runtime context and implementation configuration

The runtime context is independent of the implementation registry. It contains two conceptually distinct parts:

- `environment`: information about the shared execution environment;
- `implementation_config`: configuration values indexed by `implementation_id`, such as service addresses, ports, or paths.

One `RuntimeContext` is constructed for each plan execution and reused by every Availability assessment belonging to that execution. It is immutable for its entire lifetime. Each per-operation assessment observes the current external environment through its probes, while all candidate probes receive views derived from the same context instance. External observations may reveal changes in the real environment, but probes cannot modify the context.
The coordinator obtains or receives the environment data and implementation configuration. It constructs the context before handing the plan execution to the Executor. The context does not discover or read environment data, files, or external configuration sources by itself. The factory `build_runtime_context(environment, implementation_config)` validates and freezes the supplied data. It either returns a valid context or reports a construction error; an invalid context is never passed to Availability.

The initial Python representation is:

- `RuntimeContext` and `RuntimeContextView` are frozen dataclasses;
- mappings must have string keys and are copied into newly allocated dictionaries before being recursively converted to read-only `MappingProxyType` instances; the wrapped dictionaries remain private to the context;
- lists and tuples are recursively converted to tuples;
- sets and frozensets are recursively converted to frozensets; every converted member must be hashable, so a set cannot contain mappings or other unhashable values;
- the accepted scalar types are `str`, `bool`, `int`, finite `float`, and `None`;
- non-finite floating-point values, cyclic structures, unsupported mutable values, and arbitrary object types are rejected.

The accepted context data domain is JSON-compatible data, extended with tuples and frozensets. Mapping keys must be strings. The factory performs a recursive conversion and creates independent immutable structures, so later mutations to the caller's original input objects cannot change the context. Cycles are rejected rather than preserved or silently truncated. The context does not expose a reference to the caller's original objects.

A probe does not receive unrestricted access to the complete context. Availability constructs a `RuntimeContextView` for each probe. The view is a frozen, read-only structure with two attributes:

- `environment`: a reference to the shared immutable environment;
- `implementation_config`: a reference only to the normalized immutable configuration belonging to the implementation being assessed.

The view does not expose the original `RuntimeContext`, any configuration belonging to another implementation, or methods for modifying context. It reuses immutable structures rather than duplicating them.

Each `ImplementationDefinition` declares its implementation-specific configuration requirements through a declarative `ConfigurationSpec`. The specification is a mapping of field names to `ConfigFieldDefinition` entries. Each field declares:

- `type`: one of `string`, `integer`, `number`, or `boolean`;
- `required`: whether a value must be present after default application;
- `default`: an explicitly declared default, or an internal `MISSING` sentinel indicating that no default exists;
- `sensitive`: whether the value must be protected from diagnostic disclosure; defaults to `false`;
- `constraints`: declarative constraints applicable to the field.

The initial constraints are:

| Field type | Constraints |
|---|---|
| `string` | `min_length`, `max_length`, `pattern` |
| `integer` | `minimum`, `maximum` |
| `number` | `minimum`, `maximum` |
| `boolean` | None |

Numeric bounds are inclusive. Boolean values are not accepted as integers or numbers. The `number` type accepts both integers and floating-point values, provided they are finite. String patterns use Python regular-expression syntax and must match the entire string. Constraints incompatible with the declared type are invalid. Minimum length must not exceed maximum length; minimum numeric value must not exceed maximum numeric value. An invalid regular expression makes the implementation definition invalid.

The Registry validates each configuration specification when registering its implementation. This includes field names, supported types, required/default consistency, constraint compatibility, regular-expression compilation, and validation of every declared default against its field type and constraints. Invalid definitions are rejected rather than partially registered.

Availability validates actual runtime configuration against the registered specification. It applies explicitly declared defaults, validates the resulting values, rejects undeclared fields, and produces a normalized immutable configuration before constructing the `RuntimeContextView`. Configuration keys identify fields exactly; omitted optional fields remain absent, and extra fields are rejected rather than ignored. A default is never inferred. A declared default is applied whenever its field is absent; after default application, a required field must be present. A required field may declare a default, in which case that default satisfies the presence requirement when the caller omits the field. An optional field without a default may remain absent. A field's default must itself satisfy the field's type and constraints. `None` is not a value of any declared configuration type and is not equivalent to an absent field. A supplied field with value `None` is invalid.

If an implementation has no implementation-specific configuration requirements, its probe receives an empty configuration. If required configuration is missing and no default supplies it, Availability does not invoke the probe and assesses the candidate as `unknown`, with reason `implementation_config_missing`. If supplied configuration is invalid, Availability does not invoke the probe and assesses the candidate as `unknown`, with reason `implementation_config_invalid`.

Sensitive configuration values may be validated, but must not be disclosed in diagnostics or persisted execution data. This restriction applies to probe and invoker outputs, operation results, verification results, events, and exception information, including `evidence`, `reason`, `error`, and `errors`. Diagnostics may identify the affected field and problem category, but must not include the sensitive value.

Code receiving sensitive configuration is responsible for not disclosing it directly or indirectly through returned values, diagnostic strings, exception messages, or side effects. Before diagnostic or execution data is persisted, the coordinator must apply a centralized sanitization step that recursively inspects supported data structures and removes direct textual occurrences of known sensitive values from strings. Raw exception messages from probes, invokers, or agents must never be persisted; the coordinator records a sanitized diagnostic category and exception type instead. If an external payload cannot be safely sanitized, it must not be persisted as-is.

This is a defense-in-depth measure, not a security sandbox. Text sanitization cannot reliably detect arbitrary transformations, encodings, fragments, or deliberate exfiltration. Probes and invokers are trusted extension code in the initial architecture; isolation against malicious or compromised code is outside this contract.

#### Implementation registry and availability probe contracts

An `ImplementationDefinition` is an immutable registered description of one concrete implementation. Its initial Python contract contains:

- `implementation_id`: stable identifier matching the corresponding catalog reference;
- `priority`: explicit integer priority; a greater number means higher priority;
- `configuration`: its `ConfigurationSpec`, empty when no implementation-specific configuration is required;
- `invoker`: the implementation-specific invocation object used by Dispatcher;
- `availability_probe`: an optional callable probe.

The Registry maintains one authoritative set of these definitions shared by Availability and Dispatcher. The `invoker` is required; `availability_probe` is optional. It rejects duplicate identifiers and never silently overwrites an existing definition. Registered definitions are immutable. The set of registered definitions must remain stable while a plan execution is active, so Availability and Dispatcher cannot observe different registrations for the same execution. It stores implementation definitions, not environment-specific runtime configuration. Registry validates the declarative configuration specification at registration; it does not assess current availability or execute probes.

The invocation object is separate from the availability probe. It encapsulates the mechanism for executing the implementation and is used only by Dispatcher after candidate selection. The Registry stores the invoker but does not execute it. The initial invoker contract is a synchronous callable receiving an immutable `InvocationRequest` and a positive `timeout_seconds`, and returning an immutable `InvocationResponse`.

`InvocationRequest` contains:

- `operation_id`: the semantic operation definition identifier;
- `plan_operation_id`: the identifier of this operation occurrence in the plan;
- `parameters`: concrete operation parameters, with all plan references already resolved by the coordinator;
- `implementation_config`: the normalized immutable configuration for this implementation only.

The invoker receives neither the complete `RuntimeContext` nor another implementation's configuration. The request contains the information needed for this invocation, not coordinator lifecycle state or verification policy.

`InvocationResponse` contains:

- `status`: `succeeded`, `failed`, or `indeterminate`;
- `data`: optional data returned by the implementation;
- `evidence`: optional evidence produced during invocation;
- `error`: optional structured error information.

A `succeeded` response reports that the invocation mechanism completed successfully; it does not establish that the intended effect has been achieved. A `failed` response reports a known execution failure; partial effects may still have occurred and must be considered by the verification stage. An `indeterminate` response means the invoker cannot determine the outcome; the implementation may still have produced effects. The Executor remains responsible for creating the operation result and deciding whether verification is required. The invoker does not create verification results, update the execution record, or control plan progression.

The invoker must honor the supplied timeout for its blocking operations. Timeout enforcement is cooperative at the callable boundary and must be implemented by the concrete invoker or adapter for its underlying operations. Expiration after an invocation may have been sent or started is reported as `indeterminate`, not as proof that the implementation stopped or had no effects. The Executor's plan-level and optional operation-level deadlines remain authoritative.

An exception escaping the invoker is treated by Dispatcher as `indeterminate` unless the invoker can return a structured `failed` response establishing a known failure. Dispatcher catches invocation exceptions and converts them to a sanitized diagnostic; raw exception messages are not persisted. The resulting operation remains eligible for verification because effects may have occurred.

The concrete adapter or callable implementation is not prescribed beyond this contract. The HTTP adapter remains responsible for HTTP transport details; Registry and Availability do not depend on HTTP endpoints or agent-specific protocols.

An availability probe is a synchronous callable conforming to the `AvailabilityProbe` protocol. It receives only the candidate's `RuntimeContextView` and a positive `timeout_seconds` limit, and returns a `ProbeResult`. The initial `ProbeResult` is immutable and contains:

- `status`: `available`, `unavailable`, or `unknown`;
- `evidence`: a tuple of diagnostic evidence strings, empty by default;
- `reason`: an optional diagnostic reason.

A probe may inspect the environment and perform observational checks, but it must not modify shared context or configuration and must not invoke the implementation itself. It must honor the supplied timeout for its blocking operations. The timeout is cooperative in this initial design; Availability does not claim to forcibly interrupt an arbitrary synchronous Python callable. A probe that cannot complete its check within the limit returns or raises in a way that Availability records as `unknown`.

Availability validates each probe result. An exception, timeout, malformed result, or invalid status produces `unknown` for that candidate and does not interrupt evaluation of remaining candidates. Diagnostic information must be sanitized so sensitive configuration values are never exposed. A probe's failure does not stop the overall assessment.

Each candidate assessment is represented by an immutable `CandidateAvailability` containing `implementation_id`, `status`, `evidence`, and `reason`. It also represents cases where the probe was not invoked because configuration was missing or invalid, the implementation was not registered, or no probe was declared.

Each per-instance `AvailabilityResult` is immutable and contains `plan_operation_id`, `operation_id`, aggregated `status`, the complete ordered collection of candidate assessments, and an optional global `reason`. `plan_operation_id` identifies the specific operation occurrence in the plan; `operation_id` identifies its reusable semantic definition. Candidate assessments are ordered by `implementation_id` in ascending lexicographic order, independently of catalog declaration order and implementation priority. Each implementation identifier may occur at most once in an operation's implementation references. The aggregate status follows these rules:

| Candidate assessments | Operation availability |
|---|---|
| At least one `available` | `available` |
| All candidates are `unavailable` | `unavailable` |
| No candidate is `available`, and at least one is `unknown` | `unknown` |

All declared candidates are evaluated, even after an available candidate has been found. If an operation declares no implementations, its availability is `unavailable`, with reason `no_implementations_declared`. If the catalog references an implementation absent from the Registry, that candidate is `unavailable`, with reason `implementation_not_registered`. A registered implementation without an availability probe is `unknown`, with reason `availability_probe_not_declared`, unless explicit contextual evidence supplied through a separately defined mechanism establishes its status.

Availability does not select or invoke implementations. Dispatcher uses the same authoritative Registry definitions used by Availability and considers only candidates assessed as `available`. It selects the candidate with the highest numeric priority. If priorities tie, the candidate whose `implementation_id` is lexicographically smallest is selected. This makes selection deterministic and keeps priority separate from availability. The evaluation order of candidate assessments does not affect selection order.

Availability is evaluated only after authorization and preconditions have both permitted the operation to proceed. Immediately before dispatch, its availability must be `available`. If it is `unavailable` or `unknown`, that operation is not dispatched and the plan stops with `availability_failed`; detailed operation and candidate states remain available in the assessment results. Earlier verified operation results are retained.

Preconditions are declared by each `OperationDefinition`. Their actual satisfaction is evaluated after authorization and immediately before availability assessment, not globally at the beginning of the plan. This allows each evaluation to account for the current environment and for changes caused by earlier operations.

Each precondition evaluation has one of three outcomes:

- `satisfied`: evidence establishes that the condition holds;
- `not_satisfied`: evidence establishes that the condition does not hold;
- `unknown`: available information is insufficient to determine whether it holds.

Both `not_satisfied` and `unknown` block the operation, but their distinct causes must be recorded. A blocked operation is not executed, the plan stops, prior results are retained, and later operations remain `not_started`. The global status is `precondition_failed`.

No separate precondition-invalidation mechanism is required. Preconditions are evaluated against the current state before each operation. The Python `ConditionDefinition` now carries a stable `condition_id` alongside its human-readable description; it remains declarative and does not itself provide an executable predicate. The conceptual contract assigns each declared condition a stable `condition_id`, so evidence and results remain traceable if declaration order changes. A separate, read-only `ConditionEvaluator` evaluates each declared condition against the current operation and a restricted view of relevant execution context. It returns a `ConditionEvaluation` containing `plan_operation_id`, `operation_id`, `condition_id`, status (`satisfied`, `not_satisfied`, or `unknown`), sanitized evidence, and an optional reason. It is separate from the implementation Registry: evaluating a condition does not select, inspect, or invoke an implementation. The `PreconditionResult` for an operation contains the aggregate status and the individual condition evaluations. All declared conditions are evaluated in declaration order unless an interruption is acknowledged; an interruption prevents starting further condition evaluations. Aggregation is deterministic: any `not_satisfied` condition makes the aggregate `not_satisfied`; otherwise, any `unknown` makes it `unknown`; otherwise the aggregate is `satisfied`. An operation with no declared preconditions is `satisfied` by definition. Both `not_satisfied` and `unknown` block dispatch. The evaluator receives the declared condition, the current `PlanOperation`, resolved parameters, and a read-only view of relevant environment state; it cannot mutate shared context or invoke implementations. The mapping from condition definitions to concrete checks and evidence sources remains provider- or domain-specific. The evaluator has a bounded time allowance; timeout, execution error, malformed output, or insufficient evidence yields `unknown`, unless independent evidence positively establishes `not_satisfied`. Diagnostic output is sanitized under the sensitive-data rules.


### 7.2.1 Executor orchestration flow

The Executor is the sole coordinator of a plan execution. It owns progression between stages, decides whether a result permits progression, and ensures that no new plan work starts after interruption acknowledgement. Evaluators, Availability, Dispatcher, invokers, and verifiers return results; none of them advances the plan or changes the global execution status independently.

The initial linear lifecycle is:

1. **Create the execution record.** Create a pending record associated with the run_id and plan_id. Record creation is outside the plan-level execution timeout.
2. **Validate the complete plan.** Run structural validation before entering running. If validation fails, record validation_failed, close the record, and do not create per-operation results or invoke any runtime evaluator.
3. **Enter execution.** After successful validation, set started_at, enter running, and create exactly one OperationResult slot per PlanOperation, in plan order, initially not_started. These slots represent every operation occurrence. The current operation's slot transitions from not_started to running when dispatch begins, then to a terminal execution outcome; lifecycle progress within readiness and verification is represented by events and their respective result collections.
4. **Process operations sequentially.** For each operation, perform the readiness and execution sequence below. Do not begin the next operation until the current operation's required verification is verified.
5. **Close or follow up.** If every operation's required result is verified, close with success. If a stage blocks progress or an interruption is acknowledged, stop starting new plan work, determine whether in-flight work requires bounded follow-up, and close according to sections 7.5–7.7.

For each PlanOperation, the Executor performs these stages in order:

1. **Prepare operation inputs.** Resolve parameters and any supported references using results from earlier operations. The current implementation accepts literal parameters only and rejects $ref; reference resolution is a future capability. Authorization must receive the actual resolved values that will be used for dispatch, not unresolved reference expressions.
2. **Authorization.** Invoke the authorization evaluator once for this operation occurrence. Record its result. Continue only for authorized. Both denied and unknown set the current operation's execution status to blocked and stop the plan with authorization_failed.
3. **Preconditions.** If none are declared, record an aggregate satisfied result without calling a condition evaluator. Otherwise, evaluate each declared condition in its defined catalog order and aggregate the individual outcomes. Record one PreconditionResult. Continue only for aggregate satisfied; not_satisfied and unknown set the current operation to blocked and stop with precondition_failed.
4. **Availability.** Assess every declared implementation candidate for this operation and record one AvailabilityResult. Continue only if its aggregate status is available. Otherwise set the current operation to blocked and stop with availability_failed.
5. **Dispatch and execution.** Ask Dispatcher to select the highest-priority available candidate and invoke it. Record the selected implementation and invocation lifecycle events. Convert the terminal InvocationResponse into the operation's OperationResult; the invoker and Dispatcher do not write that result themselves.
6. **Verification.** If invocation reports succeeded, failed, or indeterminate, perform the required verification whenever effects may have occurred. Record one VerificationResult. Continue to the next operation only when verification is verified. A failed verification stops with verification_failed; not_verifiable stops with not_verifiable. An invocation response of failed does not by itself prevent progression if independent verification establishes the intended result.
7. **Advance.** Only after verification is verified may the Executor begin preparing the next operation. No result or evidence from an operation whose required result remains unverified is treated as an established input to later work.
The readiness result collections contain one entry for each operation whose corresponding stage was reached: one AuthorizationResult when authorization begins, one aggregate PreconditionResult when precondition assessment begins (including the empty-precondition case), and one AvailabilityResult when availability begins. If an interruption is acknowledged before a stage begins, no result for that stage is fabricated. If interruption occurs during a stage, the in-flight stage is retained as pending for follow-up; its eventual result is recorded if received within the follow-up period. Results are associated with both plan_operation_id and operation_id.

A stage result is a gate, not an instruction to continue. The Executor checks interruption state before starting each stage and again after receiving its result. A positive result received after interruption acknowledgement is recorded as late evidence but never opens the next gate. If interruption occurs inside a started stage, the stage result records completed subchecks and explicitly marks subchecks that were not started because of interruption as unknown with a stable interruption reason; it must not imply that those checks ran. A blocked operation is the first operation whose required stage did not permit dispatch; later operations retain not_started. If dispatch has not begun, the current operation is blocked, including when interruption acknowledgement stops its readiness sequence. If dispatch began and its outcome is unresolved, the current operation remains running during follow-up; if no terminal outcome arrives before the follow-up deadline, it becomes indeterminate.

#### Interruption-aware execution control

The coordinator owns one logical ExecutionControl facility per run_id. It serializes cancellation requests, withdrawals, timeout occurrences, and interruption acknowledgements with the execution event stream. The facility is the sole authority for interruption state; the Executor consults it before every stage and dispatch boundary. An acknowledged interruption is irreversible for that run. Its acknowledgement is the linearization point: after it, no new readiness stage, condition evaluation, policy check, consent interaction, candidate probe, dispatch, or plan operation may be started. The detailed request, withdrawal, acknowledgement, and timeout contract is specified in section 7.6.

Synchronous collaborators cannot be forcibly interrupted by this contract. They must receive a restricted, read-only control view or equivalent cooperative signal so they can check whether interruption has been acknowledged and stop starting prohibited internal sub-operations. The Executor also checks the control state at every stage boundary. This applies inside multi-condition evaluation and multi-candidate availability assessment: once interrupted, no additional condition evaluation or candidate probe is started. A verifier is the limited exception: during post-interruption follow-up it may perform only the verification of an operation whose dispatch already began, subject to the follow-up deadline. A declared condition not started for this reason is represented in the started operation's PreconditionResult as unknown with reason interrupted_before_evaluation. An implementation candidate whose probe was not started is represented in the AvailabilityResult as unknown with reason interrupted_before_probe. A requirement whose policy check was not started is represented as unknown with reason interrupted_before_requirement_evaluation; required consent is not requested after interruption. Work already in progress may return later and is handled by follow-up. The exact Python interface and concurrency mechanism remain implementation decisions; this contract does not select threads, processes, asyncio, or another mechanism.

ExecutionControl owns interruption state and the authority to accept, withdraw, or acknowledge interruption requests. EventStream owns event sequencing and canonical history. A collaborator may observe interruption and return a partial or unknown result, but it cannot acknowledge, withdraw, or replace the plan's interruption cause. If an authorization or condition evaluator is processing multiple requirements or conditions, it must check the control view between subchecks and avoid initiating further policy lookups, consent interactions, or observations after acknowledgement. The Executor must distinguish an interruption acknowledged before a stage starts from one acknowledged while that stage is in progress. The former means no stage result exists; the latter means the stage is pending and may produce a late result.

The control view must not grant a collaborator authority to start new plan work, change global status, or mutate the execution record. It exposes the minimum information needed to enforce the current scope: whether interruption has been acknowledged, the interruption cause, whether the collaborator is operating in `plan_execution`, `interrupted` (acknowledged, follow-up not yet started), `post_interruption_follow_up`, or `closed`, and the applicable remaining time budget. Readiness evaluators and invokers cannot use follow-up scope to initiate more plan work. A verifier may use follow-up scope only for the already-dispatched operation described above. A collaborator that cannot observe or honor the signal may continue running externally, but its late result cannot resume plan progression.

#### Atomic admission of work and interruption ordering

A read-only control snapshot followed by an external call is not sufficient to enforce the interruption boundary: acknowledgement could be committed between the snapshot and the call. Every operation that starts new work must therefore obtain an atomic admission from the run's `ExecutionControl` before invoking that work. This applies to a plan stage and to independently initiated sub-operations inside a stage, including policy checks, consent interactions, condition checks, availability probes, dispatch/invocation, and verification.

Admission and interruption acknowledgement are serialized through the same `EventStream` commit boundary. The admission is accepted only if the current control state and scope permit that work. Its canonical admission event is the linearization point at which the work is considered started. If acknowledgement commits first, admission is rejected and the work must not be invoked. If admission commits first, the work is considered in flight and may return after acknowledgement; its result is handled only under the normal completion or bounded follow-up rules. The admission event identifies the work scope and stable work identifier without recording sensitive request contents.

A `cancellation_pending` request prevents admission of a new plan stage, but does not invalidate the already admitted active stage; that stage may finish while cancellation remains pending. Acknowledgement is stronger: after it, no new sub-operation may be admitted for plan execution, even inside a stage that was already active. A verifier may obtain a separate follow-up admission only for an operation whose dispatch was admitted before acknowledgement, and only before the follow-up deadline. No other collaborator may use follow-up scope to start work.

The admission mechanism must not hold the EventStream lock while collaborator code executes. It records a short-lived admission decision/event and returns a restricted permit; execution occurs outside the commit boundary. The exact public Python method, permit representation, and event payload remain implementation decisions, but the serialization and ordering guarantees above are required.

##### Admission model and scope

The admission contract distinguishes a **plan stage** from the **sub-operations** that a stage may initiate. The Executor obtains one stage admission before entering each stage. The stage admission remains active until the stage has finished incorporating its result. Sub-operations obtain child admissions tied to that active stage before they begin externally observable or independently executing work.

Plan-stage admissions cover plan validation and, for each operation occurrence, parameter/reference resolution, authorization, precondition evaluation, availability assessment, dispatch, and verification. A stage admission identifies the run, a stable work identifier, the stage kind, and, when applicable, `plan_operation_id` and `operation_id`. A child admission identifies its parent stage admission, its own stable work identifier and kind, and the same operation identity where applicable. Child kinds include policy checks, consent interactions, condition checks, candidate probes, implementation invocation, and verification invocation. Pure local calculations that do not start an independent or externally observable unit of work do not require a separate child admission.

At most one plan stage is active for a run, consistent with sequential plan progression. A stage admission is not a general-purpose capability: it authorizes only that stage. A child admission is valid only while its parent stage admission remains active. The stage cannot be completed while any child admission remains active. Each admission is completed exactly once; duplicate work identifiers, unknown permits, cross-run permits, child admissions with inactive or mismatched parents, and duplicate completion attempts are rejected without changing state or canonical history.

The admission result contains either an accepted, opaque, immutable permit bound to that exact run and work item, or a rejection reason. No permit is returned for a rejected admission. The permit grants no ability to request, withdraw, or acknowledge interruption; alter ExecutionRecord; create another stage; or broaden its own work scope. It is evidence that the corresponding work was admitted, not a transferable authorization for later work. The caller must begin only the work identified by the permit and must not queue it for later execution. Completion reports only that the admitted unit of work has returned or otherwise reached its defined terminal boundary; it does not assert that the intended application effect succeeded.

A stable work identifier is unique within a run and identifies one attempt. The admission has its own unique admission identifier, retained in its canonical event and completion record. A repeated or replayed work identifier cannot create a second admission. This increment does not introduce automatic retries: a new attempt requires a separately authorized plan-level decision, which is outside the current linear execution contract.

##### Admission rules under control-state changes

- In `active`, a valid plan-stage admission is accepted. Its child admissions are accepted while the parent stage remains active.
- In `cancellation_pending`, no new plan-stage admission is accepted. Child admissions belonging to a stage admitted before the cancellation request remain eligible, allowing that already active stage—including its internal checks and probes—to finish. No child may be admitted for a stage that began after the request.
- In `interrupted`, no plan-stage or plan-execution child admission is accepted, even when its parent stage was admitted earlier. Child work already admitted before acknowledgement may finish and report its outcome.
- In `interrupted` with follow-up scope, only a follow-up verification admission may be accepted. It must identify an operation whose implementation-invocation child admission and corresponding `work_started` event both precede the interruption acknowledgement, and the follow-up deadline must not have expired. The record must also contain a terminal execution outcome before verification is admitted. The operation must have been dispatched and may have produced effects; mere readiness admission is insufficient. Each eligible operation may receive only the verification work permitted by its declared verification contract, not a new implementation invocation or another plan stage.
- In `closed`, all new admissions are rejected. Outstanding permits are no longer valid for recording results into the closed execution.

The `cancellation_pending` exception for children is intentionally narrower than a general permission to continue. It exists only to let the already admitted stage finish. Once acknowledgement is committed, even that stage cannot initiate another policy lookup, consent interaction, condition check, candidate probe, or invocation. A child admitted before acknowledgement may still return late; its result is evidence for the current stage or bounded follow-up, never permission to advance the plan.

The accepted implementation-invocation admission is the evidence that dispatch began for follow-up eligibility. That fact is retained in the control state across acknowledgement, including the associated operation identity and admission identifier. A verifier does not infer eligibility from a dispatch result alone, because a late or malformed result cannot establish when invocation was actually admitted. The canonical admission event and its sequence are authoritative.

##### State, events, completion, and deadline

Admission, completion, interruption acknowledgement, and control closure are serialized through the same EventStream commit boundary. The immutable ExecutionControl state retains the active admission ledger and the dispatch-admission provenance needed to determine follow-up eligibility. The canonical history retains accepted admission and completion events, including the stable work identifier, admission identifier, parent admission identifier when applicable, work kind, operation identity, and the admission scope. Event payloads contain no resolved parameters, credentials, consent content, or other sensitive request data.

At minimum, the canonical control history distinguishes plan-stage admission, child-work admission, follow-up-verification admission, and admission completion. Rejected admissions do not consume an event sequence or mutate control state; sanitized rejection diagnostics may be emitted through the separate operational diagnostic channel. Admission completion is accepted only for a currently active permit. A stage completion is accepted only after its child admissions have completed. Completion and interruption races are resolved by EventStream sequence: an admission committed before acknowledgement is in flight; one attempted after acknowledgement is rejected. A completion committed before the follow-up deadline is retained; one arriving after definitive closure is rejected and cannot mutate ExecutionRecord.

At acknowledgement, the control state preserves the set of implementation invocations admitted before the acknowledgement sequence. This provenance remains available even if the invocation itself completed before acknowledgement, because its effects may still require verification. A follow-up verification admission is itself serialized against deadline expiration. If its admission commits before the deadline event, that verification is permitted to run and return within the follow-up window. If deadline expiration commits first, the admission is rejected. No follow-up admission extends or resets the deadline.

The Executor may close the record and control scope only after all admitted plan work that is still permitted has either completed or been finalized under the follow-up rules. At follow-up deadline expiration, unresolved admissions are finalized according to their domain: readiness as `unknown`, invocation outcome as `indeterminate`, and applicable verification as `not_verifiable`. The gate then rejects further completions for that run; an external callable that continues after the deadline cannot alter the closed record. Definitive control closure rejects all later admissions and completion reports. These are in-process coordination guarantees, not forced cancellation of external calls or crash durability.

##### Ownership and interface boundary

ExecutionControl remains the sole authority for admission state and interruption ordering. The implemented `create_executor_admission_gate(control)` factory creates the Executor-root `WorkAdmissionGate`. The root gate admits plan stages and creates immutable stage-scoped gates through `scope_stage(permit, allowed_work_kinds=...)`. A stage-scoped gate can admit and complete only the child-work kinds in its fixed allowlist and only under its bound stage; it cannot admit stages, create another gate, or broaden its scope. The gate exposes no public ExecutionControl, EventStream, StateCell, or ExecutionRecord reference. The Executor alone receives the root gate and admits plan stages. Collaborators receive only the relevant stage-scoped gate. Post-interruption verification uses a separate `FollowUpAdmissionGate`, created with `create_follow_up_admission_gate(control, record)`. It admits only verification for an operation with a terminal execution outcome and a matching invocation admission before interruption. Its permits are standalone, run-scoped, and cannot be used for stages or other work kinds. A started follow-up verification may complete after the deadline; no new admission or start is accepted after the deadline.

The current Python increment implements immutable `WorkAdmission` ledger entries, run-scoped capability-bound `WorkPermit` and `WorkAdmissionResult` values, and the `prepare_stage_admission`, `admit_stage`, `prepare_child_work_admission`, `admit_child_work`, `prepare_admission_completion`, and `complete_admission` operations on `ExecutionControl`. Admission identifiers and stable work identifiers are supplied by the caller and are unique within the run. The implementation enforces one active stage, parent-stage and operation matching, cancellation-pending child admission, completion of previously admitted work after interruption, canonical event-sequence and capability-token validation of permits, invocation provenance before interruption, and closure-time finalization of remaining admissions. `coordinator/work_admission.py` implements the restricted Executor-root and stage-scoped `WorkAdmissionGate`. `coordinator/follow_up_admission.py` implements the separate `FollowUpAdmissionGate` and its factory. It admits only terminal operations whose invocation admission predates interruption, supersedes an unstarted normal verification admission, and prevents duplicate follow-up verification. Its `FollowUpVerificationRunner` adapter admits and effectively starts one verification before invoking the provider, then completes that permit on every callback exit path. Started follow-up verification may complete after the deadline unless definitive closure commits first. `Executor.finalize_follow_up(timestamp)` applies typed outcomes for every unresolved item at or after the deadline, derives `cancelled` or `timed_out` from the acknowledged interruption cause, finalizes remaining admissions, and closes the execution record, control scope, and EventStream in one atomic commit. It also permits early closure when the pending-work inventory is empty. Coordinator owns the duration/waiting policy but does not supply an arbitrary technical status. `Executor.finalize_interrupted(timestamp)` handles the no-eligible-verification path without creating a Follow-up window and closes record/control while leaving EventStream open. The contract does not select threads, processes, asyncio, or another concurrency mechanism.

#### Operation-result lifecycle

OperationResult.execution_status describes whether the operation's implementation was dispatched and what is known about that invocation; it is not a readiness-stage status. Its initial not_started value remains in place while the operation is being prepared or assessed for readiness. If readiness blocks dispatch, it becomes blocked. When dispatch begins, it becomes running until a terminal InvocationResponse is received; it then becomes succeeded, failed, or indeterminate. If interruption is acknowledged while dispatch is running, the status remains running during follow-up and becomes indeterminate only if the outcome remains unresolved at the follow-up deadline. Verification remains separate and does not rewrite the execution status.

The Executor updates the single pre-created result slot for the operation; it does not append a second result when a late outcome arrives. The result and its evidence may be refined while the record is open, but the record becomes immutable at definitive closure. The event history records readiness-stage starts and completions, dispatch, execution, verification, interruption, and follow-up so that a consumer can reconstruct why an operation remained not_started, became blocked, or was dispatched.

### 7.3 Execution and verification are separate stages

Execution and verification are distinct outcomes. An agent's report describes what its execution mechanism believes happened; verification evaluates evidence against the intended result declared by `OperationDefinition.verification`.

For the initial linear-plan model, each operation is verified before the coordinator starts the next operation. This ensures that unverified outputs are not passed into later operations as if their intended effects had been established.

Verification applies when an operation reports `succeeded` or `failed`. A reported failure may have occurred after partial effects, so verification is still attempted. Verification also applies when execution is `indeterminate`, if the operation may have produced effects. No verification is performed for `blocked` or `not_started` operations.

The verification outcome is separate from the execution outcome:

- `verified`: sufficient evidence confirms the intended result;
- `failed`: sufficient evidence demonstrates that the intended result was not achieved;
- `not_verifiable`: available evidence is insufficient to determine whether the result was achieved.

A verification result does not overwrite the operation's execution status. For example, an operation may have `execution_status = failed` while its verification status is `verified`. In that case, the intended result was achieved despite the execution mechanism reporting a failure, and the coordinator may proceed to the next operation.

If verification demonstrates that the required result was not achieved, or cannot establish whether it was achieved, the plan stops. Later operations are not started. The coordinator does not automatically retry or replan in the initial architecture. A `not_verifiable` result is a terminal conclusion for that verification invocation; it may include partial observations and must identify what could not be established. The initial contract does not include streaming evidence, iterative verification, or automatic retries.

### 7.4 Operation and verification result contracts

After plan validation succeeds and the execution enters `running`, the `ExecutionRecord` contains exactly one `OperationResult` for every `PlanOperation`, in plan order. This gives every operation occurrence an explicit outcome, including operations never reached because execution stopped earlier. A validation failure occurs before this per-operation result set is created. Each `OperationResult` contains:

| Field | Meaning |
|---|---|
| `plan_operation_id` | Identifies the operation occurrence in the plan. |
| `execution_status` | Outcome of processing this operation occurrence within the plan execution. |
| `data` | Result data made available by the operation, when any. |
| `evidence` | Evidence observed or produced during execution. |
| `error` | Execution error information, when applicable. |

The allowed `execution_status` values are:

**Non-terminal state:**

- `running`: dispatch has begun, but no terminal invocation outcome has been received;

**Terminal outcomes:**

- `succeeded`: execution completed and reported success;
- `failed`: execution completed and reported failure;
- `blocked`: the operation was reached but dispatch did not begin because authorization was `denied` or `unknown`, a precondition was `not_satisfied` or `unknown`, availability was `unavailable` or `unknown`, or an acknowledged interruption stopped readiness evaluation before dispatch. The corresponding result or stable interruption code identifies the blocking cause;
- `not_started`: dispatch was never started; this includes later operations not reached and the current operation while readiness is still being assessed;
- `indeterminate`: dispatch began, but its outcome could not be determined by the end of permitted follow-up.

`indeterminate` does not mean that execution failed or that the underlying agent or application was successfully interrupted. It describes the coordinator's knowledge of the execution outcome.

Each operation for which verification is applicable has a separate `VerificationResult`:

| Field | Meaning |
|---|---|
| `plan_operation_id` | Identifies the operation whose result is evaluated. |
| `status` | `verified`, `failed`, or `not_verifiable`. |
| `evidence` | Evidence used to support the verification conclusion. |
| `errors` | Problems encountered while performing verification. |

The verification result does not include a separate `valid` field because that would duplicate the meaning already expressed by `status`.

Execution evidence and verification evidence have different roles. Verification may use evidence produced during execution, but the evidence supporting the verification conclusion is recorded as part of `VerificationResult`.

The verifier is a logical collaborator separate from the Executor, invoker, and readiness evaluators. It is invoked only after dispatch has begun and the operation may have produced effects. It is not required to run in a separate process, but its conclusion must be based on evidence evaluated against the declared verification contract, not merely on the invoker's reported status.

The immutable `VerificationRequest` contains the `plan_operation_id`, semantic `operation_id`, resolved operation parameters, the operation's `VerificationDefinition` and relevant declared effects, the terminal execution outcome and sanitized data/evidence available from its `OperationResult`, a restricted read-only `VerificationContextView`, and a read-only execution-control view. The context view exposes only observations and evidence sources relevant to the declared verification scope. It does not expose unrestricted coordinator state, unrelated implementation configuration, or authority to mutate the target.

Each `VerificationDefinition` contains immutable `VerificationCriterion` entries with stable unique `criterion_id` values and descriptions. A `VerificationProvider` returns technical `VerificationEvidence`: one `VerificationObservation` per criterion, with status `satisfied`, `not_satisfied`, or `unknown`, plus safe evidence references and a stable reason code for unknown observations. Conclusive observations require evidence references. The provider does not return or choose a `VerificationResult`.

`VerificationEvaluator` validates criterion identity, uniqueness, and coverage, then alone aggregates the observations into the existing `VerificationResult` contract. All criteria satisfied yields `verified`; any conclusive `not_satisfied` observation yields `failed`, including when other criteria are missing or unknown; otherwise unknown or incomplete evidence yields `not_verifiable`. An unexpected criterion or malformed response is rejected as invalid evidence. Provider timeout, exception, or unavailable/disallowed control scope yields `not_verifiable` with a stable sanitized reason. Raw exception text and sensitive values are excluded.

The verifier may inspect the resulting artifact or target state and compare observations with the declared criteria. It must not perform the operation, invoke an implementation, dispatch work, mutate the application or resource being verified, update the `ExecutionRecord`, or decide plan progression. One verification invocation is allowed per operation in the initial contract. It may finish during normal execution or return late during follow-up. If an invocation outcome arrives late and first makes verification applicable, the Executor may start that operation's single verification invocation during follow-up, provided the operation was already dispatched and the follow-up deadline has not expired. The initial contract does not define streaming evidence or repeated verifier attempts.

The evaluator passes a bounded budget no greater than the remaining applicable plan, operation, or follow-up budget. It accepts normal `plan_execution` and narrowly scoped `post_interruption_follow_up` while control is interrupted; it rejects `interrupted` and `closed` scopes. The provider must honor the supplied budget cooperatively. In follow-up, it may inspect only effects of the already-dispatched operation and must stop when the follow-up budget expires. The concrete observation adapters and composition remain separate implementation concerns.

### 7.5 Global execution record

The `ExecutionRecord` preserves the global lifecycle and the individual outcomes without conflating them.

Its conceptual fields are:

| Field | Meaning |
|---|---|
| `run_id` | Unique identifier of this execution. |
| `plan_id` | Identifier of the plan being executed. |
| `status` | Current global conclusion or lifecycle state. |
| `created_at` | Time at which the execution record was created. |
| `started_at` | Time at which execution entered `running`; null before then. |
| `finished_at` | Time at which the record was definitively closed; null while open. |
| `validation_result` | Result of validating the complete plan. |
| `authorization_results` | One operation-scoped `AuthorizationResult` for each operation whose authorization evaluation was reached, including operation-level policy status and per-requirement policy and consent outcomes. Each result identifies `plan_operation_id` and `operation_id`. |
| `precondition_results` | One aggregate `PreconditionResult` for each operation whose precondition stage was reached, including its ordered individual `ConditionEvaluation` results. Each result identifies `plan_operation_id` and `operation_id`. |
| `availability_results` | Ordered results of assessing availability for each operation that passes authorization and precondition evaluation. Each result is associated with a specific `plan_operation_id` and its semantic `operation_id`. |
| `operation_results` | Exactly one result per plan operation after successful validation, ordered as in the plan. |
| `verification_results` | Verification results for operations whose execution may have produced effects, ordered by plan occurrence. |
| `events` | Chronological history of significant lifecycle events. |
| `follow_up_started_at` | Start of post-interruption follow-up, when required. |
| `follow_up_deadline` | Deadline for receiving late outcomes and evidence, when follow-up is required. |

The global status values are:

**Non-terminal lifecycle states:**

- `pending`: the record exists, but plan processing has not entered execution;
- `running`: plan validation has succeeded, and the Executor is processing operations or bounded post-interruption follow-up; authorization, preconditions, and availability are assessed separately for each operation before dispatch. The record remains `running` while `finished_at` is null, including while late outcomes or permitted verification are pending.

**Global outcomes:**

- `success`: all required results have been verified;
- `validation_failed`: the plan did not pass validation;
- `initialization_failed`: the per-run execution context or Executor could not be prepared or launched, and plan processing never began;
- `authorization_failed`: an operation was blocked because authorization was denied or could not be established;
- `precondition_failed`: an operation was blocked by a precondition that was not satisfied or could not be determined;
- `availability_failed`: the operation reached availability assessment but had no usable implementation in the current context;
- `execution_failed`: a known execution failure prevented completion, and no potentially produced declared effect remains to be verified;
- `verification_failed`: evidence establishes that at least one required result was not achieved;
- `not_verifiable`: the required outcome could not be determined and no more specific interruption state applies;
- `cancelled`: cancellation was acknowledged before the plan was completed;
- `timed_out`: an applicable time limit expired before the plan was completed.

The global status summarizes the plan outcome; it is not an inventory of every incident. Individual authorization, precondition, and availability results, operation results, verification results, and events preserve all contributing causes.

A plan that fails validation receives `validation_failed` before entering `running`; no per-operation execution results are created. For executions that pass validation, the definitive global outcome is determined using the following precedence rules:

1. If verification evidence conclusively demonstrates that any required result was not achieved, the outcome is `verification_failed`, regardless of an earlier interruption or other stopping cause.
2. If every plan operation has its required result verified, the outcome is `success`. An execution report of `failed` does not prevent success when verification independently establishes the intended result.
3. If cancellation or timeout was acknowledged before the plan completed, and neither rule 1 nor rule 2 applies, the outcome is the interruption cause that first took effect, as established by the coordinator-assigned event sequence. This applies whether or not unresolved in-flight work required a follow-up period. A later interruption of the other kind is retained as an event but does not replace the first stopping cause.
4. Otherwise, the outcome is the cause that first prevented further plan progress: `authorization_failed`, `precondition_failed`, `availability_failed`, or `execution_failed`. `execution_failed` applies only when a known execution failure prevented completion and no potentially produced declared effect requires verification. If execution or a potentially produced effect remains unresolved, or verification cannot determine whether the result was achieved, the outcome is `not_verifiable`.

These rules separate the event that stopped plan progression from the definitive conclusion supported by subsequent evidence. The event history retains all causes, including causes that do not determine the final status.

`validation_failed` occurs before operation execution. `authorization_failed`, `precondition_failed`, and `availability_failed` may occur after earlier operations have executed; each records the specific readiness stage that first blocked the next operation.

### 7.6 Cancellation and timeout

Cancellation and timeout are distinct interruption causes. Cancellation is an external request; timeout occurs when an established time limit expires.
A cancellation request is associated with one `run_id` and has a unique `request_id`. Request acceptance and acknowledgement are distinct events. Acceptance places the run in `cancellation_pending`; while pending, the Executor must not start another readiness stage, dispatch, or plan operation. A readiness stage already in progress, including its internal condition evaluations or candidate probes, may finish normally while the request is pending. When that stage completes, the Executor waits at the next stage boundary until the request is either withdrawn or acknowledged. This provisional gate prevents progression to additional work while preserving the ability to withdraw the request. If the request is withdrawn before acknowledgement, the run returns to its prior active state and the Executor may continue from the next valid stage boundary. If it is acknowledged, the run enters the irreversible `interrupted` state and no new plan work may begin.

The logical control state transitions are:

- `active -> cancellation_pending`: an eligible cancellation request is accepted and its `cancellation_requested` event is sequenced.
- `cancellation_pending -> active`: the matching request is successfully withdrawn before acknowledgement and a `cancellation_withdrawn` event is sequenced.
- `cancellation_pending -> interrupted`: cancellation is acknowledged and an `interruption_acknowledged` event with cause `cancellation` is sequenced.
- `active -> interrupted` or `cancellation_pending -> interrupted`: a timeout expires; its `timeout_occurred` event is the atomic acknowledgement and linearization point for cause `timeout`. If a cancellation request was pending, it becomes no longer actionable and is retained as a superseded request, not as the effective interruption cause.
- `interrupted`: terminal with respect to control; later cancellation or timeout occurrences may be recorded, but cannot replace the first acknowledged cause or reopen execution.
- `active -> closed`: execution completes and closes without an acknowledged interruption.
- `cancellation_pending -> closed`: all required plan results become verified before cancellation acknowledgement; the run closes successfully and the pending request is recorded as no longer applicable. A pending cancellation request cannot overturn a completed result.

Only one cancellation request may be pending for a run at a time. Repeating the same `request_id` is idempotent and does not create duplicate accepted requests. A different request while one is pending is rejected as `cancellation_already_pending`. A request for an already interrupted or closed run is rejected without changing the record. Withdrawal must identify the matching `request_id`; it succeeds only while that request is pending. A withdrawal arriving after acknowledgement is rejected as `already_acknowledged`. These outcomes are returned to the caller; rejected requests do not alter the execution record.

The request/withdrawal race is resolved by the control facility's single serialized event order. If withdrawal is sequenced first, the pending request is removed and a later acknowledgement for that request is invalid. If acknowledgement is sequenced first, withdrawal fails and the interruption remains in effect. A request is not considered withdrawn merely because a withdrawal call was sent; the successful serialized transition is authoritative.

Timeout detection and acknowledgement are atomic from the control contract's perspective. The `timeout_occurred` event identifies the applicable deadline scope (plan-level or operation-level) and its deadline. Timeout cannot be withdrawn. If cancellation acknowledgement and timeout occur concurrently, whichever acknowledgement event is assigned the earlier sequence is the effective interruption cause. The other occurrence remains in the event history as secondary information and does not replace the first cause. Existing timeout start/scope rules remain unchanged; exact timeout values and configuration remain open.

The control facility must accept and serialize cancellation requests while authorization evaluators, condition evaluators, availability probes, invokers, or verifiers are running. It cannot depend on the Executor's synchronous call stack being available to receive the request. The concurrency or external request-handling mechanism remains an implementation decision; a synchronous callable is not assumed to be forcibly interruptible. Once acknowledgement occurs, an already-running callable may finish later; its outcome is handled within the permitted follow-up period and cannot resume plan progression.

The Executor observes `cancellation_pending` at stage boundaries and waits without starting the next stage. If the request is withdrawn, it may continue; if acknowledged, it enters follow-up or closes according to section 7.7. Collaborators already running receive a read-only control view. Readiness collaborators stop starting further readiness subchecks after acknowledgement. A verifier follows the narrower follow-up permission described in section 7.3: it may verify effects of an already-dispatched operation within the follow-up deadline. Collaborators do not need to stop merely because cancellation is pending; the active stage may finish, but the Executor cannot begin another stage until the request is resolved. The control view exposes the acknowledged interruption state and cause, the current permitted work scope (`plan_execution`, `interrupted`, `post_interruption_follow_up`, or `closed`), and the relevant remaining time budgets. It does not expose request/withdrawal authority, event mutation, or ExecutionRecord mutation. Readiness evaluators and invokers must not start further plan subchecks after acknowledgement. A verifier may continue or begin only the bounded follow-up verification explicitly permitted for an operation whose dispatch already began; it may not use that permission to start new plan work.

The control facility assigns one monotonically increasing sequence number to every accepted control event and coordinates that order with execution lifecycle events. Timestamps are informational and cannot resolve races. The exact Python API, transport, synchronization primitive, and concurrency mechanism remain implementation decisions.

A plan-level timeout starts when the record enters `running`; it excludes record creation and plan validation, but includes parameter resolution, per-operation authorization and precondition evaluation, availability assessment, dispatch, execution, and verification. An optional operation-level timeout starts immediately before the Executor begins processing that operation, including parameter resolution, and covers its readiness, dispatch, execution, and required verification. It ends when the operation is blocked or its required verification reaches a terminal result. If both are active, the first to expire is acknowledged as the interruption cause and stops plan progression. Once an interruption is acknowledged, the execution-time budgets no longer govern follow-up; the separate follow-up deadline bounds remaining evidence collection and verification. Exact timeout values and their configuration remain open and are not part of the declarative plan.

Neither cancellation nor timeout implies that an in-progress agent or application has been interrupted. An operation already in progress may complete, fail, or remain indeterminate. Any available outcome is recorded. If the operation may have produced effects, those effects are verified when evidence can be obtained.

Cancellation and timeout do not erase earlier results and do not permit the executor to resume the plan or start pending operations. They also do not automatically determine the final result: late outcomes and verification evidence may establish whether the overall goal was achieved.

During follow-up, newly obtained evidence is incorporated into the definitive outcome using the precedence rules in section 7.5. Conclusive evidence that a required result was not achieved yields `verification_failed`. If every plan operation's required result is verified, the outcome is `success`. Otherwise, an acknowledged cancellation or timeout remains the outcome when it stopped plan progression before completion, whether or not any in-flight work remained to justify a follow-up period. If no follow-up work remains at acknowledgement, the record closes immediately with that interruption outcome.

A cancellation request received after all required results have already been verified does not undo the completed result.

### 7.7 Post-interruption follow-up and definitive closure

When cancellation or timeout is acknowledged, the Executor and Coordinator derive one coherent pending-work inventory. A readiness evaluation is pending when an authorization evaluator, condition evaluator, or availability probe has effectively started but has no corresponding recorded stage result. Admission alone does not establish start: the canonical `work_started` event is authoritative. For invocation work, that event is corroborated by the `ExecutionRecord` operation lifecycle entering `running`. A verification obligation exists when a dispatched operation has no terminal verification result.

**A bounded Follow-up window is opened only when at least one verification obligation is eligible.** Eligibility requires a terminal operation outcome and canonical evidence that the implementation invocation was effectively started before interruption acknowledgement. A running invocation is not yet eligible for verification. An operation that reached only readiness and was never dispatched is never eligible.

When eligible verification exists:

- Coordinator calculates one bounded `follow_up_started_at` / `follow_up_deadline` window using its configured duration.
- Executor atomically starts the matching Record and Control window.
- Executor may complete or initiate the single verification for eligible pre-interruption dispatches. It cannot resume the plan, repeat readiness work, or dispatch another invocation.
- Coordinator owns waiting and deadline observation. It may request early finalization when no obligations remain; otherwise it requests finalization at the deadline.
- At finalization, unresolved readiness evaluations become `unknown`, unresolved execution outcomes become `indeterminate`, and unresolved verifications become `not_verifiable`. Executor rechecks the canonical snapshot, derives the terminal technical status from the acknowledged interruption cause, finalizes admissions, and atomically closes ExecutionRecord, ExecutionControl, and EventStream.

When pending work exists but no eligible verification exists, Coordinator does **not** open a Follow-up window. It requests Executor's interrupted-finalization operation, which records the same typed terminal resolutions with reason `interrupted_without_follow_up`, derives `cancelled` or `timed_out` from ExecutionControl, and atomically closes Record and Control. EventStream remains open for Coordinator's ordinary administrative closure. The same operation handles an empty pending inventory if the record is still open.

**Typed interruption outcomes and definitive closure:** `coordinator/follow_up.py` defines immutable `FollowUpResolution` records for both deadline finalization and interruption finalization without a Follow-up window. Each binds one obligation to its plan operation, work kind, optional admission identity, timestamp, and category-specific status: readiness → `unknown`, execution → `indeterminate`, verification → `not_verifiable`. Execution finalization updates the operation slot to `indeterminate`; verification finalization records a `VerificationResult(not_verifiable)`. `FollowUpAdmissionGate` remains the exclusive capability for verification admissions. `Executor.finalize_follow_up(timestamp)` accepts early closure only when no obligations remain and deadline closure only at or after the deadline. It derives the technical status from the acknowledged interruption cause and atomically closes Record, Control, and EventStream. `Executor.finalize_interrupted(timestamp)` performs typed no-window resolution and atomically closes Record and Control without closing EventStream. Coordinator maps the definitive Record status to the separate administrative result only after technical closure.

**Pending-work detector:** `coordinator/pending_work.py` implements a pure, typed detector over an immutable `ExecutionControlSnapshot` and `ExecutionRecordView`. The control snapshot captures the admission ledger and canonical control-event projection from one EventStream snapshot. Readiness items require a matching `work_started` event and no operation-level result for the corresponding stage. Execution items require exactly one started invocation admission and an operation result in `running`; the record remains authoritative for dispatch. Ambiguous multiple invocation admissions for one running operation are rejected rather than guessed. Verification obligations are reported for dispatched operations without terminal verification results; Executor separately identifies terminal operations as candidates and the FollowUpAdmissionGate enforces canonical pre-interruption invocation provenance at admission. The detector does not mutate state or authorize work. Current stage-result contracts aggregate readiness by plan operation, so a recorded stage result resolves all started admissions of that stage for that operation; per-evaluation result correlation is not represented by the record contract.

The follow-up duration is Coordinator configuration, not plan content. While a Follow-up window remains open, the ExecutionRecord remains non-terminal. Once all obligations are resolved or the deadline finalizes remaining obligations, Executor closes the technical record/control scope and, for Follow-up, EventStream in the same atomic transaction. Without an eligible verification obligation, no window is opened and Coordinator closes EventStream after Executor's no-window technical finalization.

The record is open while `finished_at` is null. Its global `status` may change while open as new evidence arrives. Once `finished_at` is set, the record and its status are immutable. No separate `is_final` field is required.

A closed record does not imply that an external application or agent has ceased producing effects. It means only that the coordinator has ended the evidence-collection and evaluation period for that execution. Information arriving after closure does not mutate the record.

### 7.8 Execution events

The `events` collection preserves the chronological sequence of significant occurrences. Every event associated with a plan operation identifies that occurrence by `plan_operation_id`; where relevant, it also identifies the semantic `operation_id` and selected `implementation_id`. Events are ordered by a coordinator-assigned sequence number, which provides an unambiguous order even when timestamps are equal. The collection includes:

- record creation; Coordinator lifecycle transitions through finalization; and Executor entry into plan processing. Successful stream closure is represented by the stream's closed state, not by a post-closure event;
- plan validation;
- authorization evaluation start and completion for each operation;
- each per-operation authorization outcome, including policy and consent components;
- precondition evaluation start and completion for each operation;
- individual condition evaluation start and completion, including each condition outcome and the aggregate precondition result;
- each per-operation availability outcome;
- availability-probe start and completion for each implementation candidate;
- operation start and completion;
- verification start and completion;
- accepted cancellation request, successful withdrawal, cancellation acknowledgement, and a pending request becoming no longer applicable because execution completed or a timeout took precedence;
- rejected cancellation/withdrawal responses where retained for operational diagnostics;
- timeout occurrence (which atomically acknowledges timeout interruption);
- plan-stage, child-work, and follow-up-verification admission; admission completion and any separately retained sanitized rejection diagnostics;
- follow-up start and deadline expiration;
- global status changes;
- definitive record closure.

The event model must preserve enough ordering information to resolve races, especially cancellation withdrawal versus acknowledgement, competing interruption causes, operation completion versus interruption, and follow-up verification start versus deadline expiration. A single coordinator-assigned, monotonically increasing sequence establishes the authoritative order of accepted lifecycle and control events within a run; timestamps alone do not resolve ties. Timeout occurrence is itself the timeout acknowledgement event. Rejected control requests do not mutate execution state or history; they may be emitted to a separate operational diagnostic channel. The common event envelope is `run_id`, `sequence`, `event_type`, `source`, `timestamp`, `contract_version`, and `data`. The per-run `EventStream` is the sole canonical owner of this history and assigns `run_id`, `sequence`, and `timestamp`; the registered emitter identity determines `source`; the event contract determines `contract_version`; and the emitter supplies `event_type` and `data`. The initial authorized sources are `coordinator`, `execution_record`, and `execution_control`. The Coordinator emits run creation, start requests and confirmations, initialization failures, and finalization-attempt diagnostics while the stream remains open. Successful definitive closure is represented by the EventStream closed state rather than an event appended after closure; ExecutionRecord and ExecutionControl emit only events belonging to their respective responsibilities. `ExecutionRecord` and `ExecutionControl` do not maintain independently sequenced histories. They expose typed, read-only projections of relevant events from the canonical stream, preserving the global sequence. Event data is copied into recursively immutable containers before it is retained.

Each run receives a fixed, immutable set of event contracts prepared by the Coordinator before execution. A contract identifies its event type and version, the authorized sources, and a validator for its data. The Coordinator creates source-bound emitter handles and distributes only the relevant handle to each component. An emitter does not provide a freely chosen `source` when recording an event. This is an in-process architectural integrity boundary, not cryptographic authentication against malicious code executing in the same Python process.

The stream validates the event type, emitter authorization, and event data before assigning a sequence. It serializes registrations and prepares event objects before making them visible. In the integrated design, the stream also provides the single per-run commit boundary for a state transition in `ExecutionRecord` or `ExecutionControl` and its associated event batch. The component first validates and prepares the complete next state and all event specifications without mutating current state; the stream validates the complete batch and prepares its global sequence numbers; then the prepared state and event batch become visible within one shared critical section. All public reads of the affected state and event history must respect that same boundary so that no reader can observe only one side of a committed transition. A rejected or failed preparation leaves both state and history unchanged and consumes no sequence. This is an in-process atomicity guarantee, not crash durability or persistence.

Read-only queries expose the complete ordered history, events filtered by type or source, and events from an inclusive sequence number. The Coordinator owns the stream as a per-run resource and decides when administrative finalization is appropriate. For Follow-up finalization, Executor performs the existing atomic record/control/stream close transaction at the Coordinator's request; Coordinator advances its administrative lifecycle only after that transaction succeeds. For ordinary completion, Coordinator closes the stream after Executor has closed the record and control state. Closure preserves history and rejects later registrations without consuming a sequence. The stream is in-memory; persistence and retention remain open.

**Current Python implementation:** `coordinator/event_stream.py` provides `EventContract`, `ExecutionEvent`, `EventEmitter`, `PreparedTransition`, `PreparationResult`, `PreparedEventBatch`, `StateCell`, `EventStreamSnapshot`, and `EventStream`. A per-run lock protects state registration, coherent snapshots, and atomic commits. `ExecutionRecord` and `ExecutionControl` each hold one immutable state in a registered StateCell and expose typed projections of their events from the canonical stream; neither maintains a separate event history or sequence. Their preparation methods are pure, and their compatibility façades commit through EventStream. `coordinator/executor.py` provides sequential plan orchestration in E3 as well as the atomic transition boundary. Its `begin_follow_up()` operation takes one coherent stream snapshot, runs the pending-work detector against that snapshot, and commits the record and control follow-up windows together. Coordinator supplies the start and deadline according to its duration policy. `finalize_follow_up(timestamp)` uses a coherent pending-work snapshot, derives technical status from the acknowledged interruption cause, and atomically closes record, control scope, and EventStream. `finalize_interrupted(timestamp)` applies typed resolutions without opening a Follow-up window and atomically closes record/control while leaving EventStream open. E5.3 coordinates eligibility, bounded waiting, and administrative closure. The work-admission ledger distinguishes immutable states `admitted`, `started`, and `completed`; effective execution follows `admitted -> started -> completed`, while work abandoned before execution may transition directly from `admitted` to `completed`. The `work_started` event is committed atomically alongside the updated `ExecutionControlState`. Starting work requires the original run-scoped permit and its canonical admission event; repeated starts, forged permits, and starts after interruption are rejected. The root Executor gate alone exposes stage and child-work start operations; stage-scoped gates remain limited to admitting and completing child work. `ExecutionControl.snapshot()` exposes a coherent immutable admission-and-event snapshot. `coordinator/pending_work.py` consumes that snapshot with an `ExecutionRecordView` to produce a typed pending-work inventory without mutation; Executor uses that inventory for Follow-up eligibility and finalization.


### 7.9 Coordinator component contracts and ownership

The coordinator is composed from explicit collaborators. This section defines responsibility boundaries independently of implementation status. The implementation notes below identify which components are currently present without changing the conceptual contracts.

#### DispatchResult

Dispatcher returns one immutable `DispatchResult` for an attempted dispatch. It distinguishes implementation selection, the invoker's response, and the overall outcome of dispatch.

Its fields are:

| Field | Meaning |
|---|---|
| `plan_operation_id` | Identifies the operation occurrence in the plan. |
| `operation_id` | Identifies the semantic operation definition. |
| `implementation_id` | Selected implementation identifier; absent if no implementation was selected. |
| `invocation_response` | Immutable `InvocationResponse`; absent if invocation did not produce a response. |
| `status` | Overall dispatch outcome: `succeeded`, `failed`, or `indeterminate`. |
| `reason` | Optional sanitized reason code explaining a dispatch outcome. |

The overall status is `succeeded` when the invoker returns `InvocationResponse.status = succeeded`; it is `failed` when dispatch cannot proceed or the invoker returns `failed`; and it is `indeterminate` when invocation began but its outcome cannot be determined. A dispatch failure before invocation has no selected implementation or invocation response. An exception or timeout after invocation may have begun is indeterminate unless a structured response establishes a known failure.

A failed or indeterminate dispatch may still have produced effects. The Executor therefore determines whether verification is required from the operation's dispatch history and declared effects; a failed status is not proof that no effect occurred. DispatchResult does not contain a verification conclusion. Verification remains a separate evaluator responsibility.

#### ExecutionControlView

`ExecutionControlView` is an immutable, read-only projection of the authoritative per-run control state. It provides information needed by the Executor and its collaborators without granting authority to request, withdraw, or acknowledge interruption.

Its agreed fields are:

| Field | Meaning |
|---|---|
| `run_id` | Execution to which the view applies. |
| `state` | `active`, `cancellation_pending`, `interrupted`, or `closed`. |
| `interruption_cause` | `cancellation`, `timeout`, or absent if no interruption has been acknowledged. |
| `interruption_sequence` | Sequence of the first acknowledged interruption, if any. |
| `remaining_time_seconds` | Remaining applicable time budget, when one applies. |
| `scope` | `plan_execution`, `interrupted` (acknowledged, follow-up not yet started), `post_interruption_follow_up`, or `closed`. |

The view exposes no cancellation or withdrawal methods, acknowledgement authority, deadline mutation, event mutation, or ExecutionRecord mutation. It does not expose concurrency primitives or other control internals. It is produced from ExecutionControl's authoritative state and scoped to the work currently permitted.

`cancellation_pending` is distinct from `interrupted`: pending cancellation prevents the start of another stage while allowing an already active stage to finish; acknowledged interruption is irreversible and prevents new plan work. Immediately after acknowledgement, scope is `interrupted`; it changes to `post_interruption_follow_up` only when the bounded follow-up window has been atomically started in both ExecutionControl and ExecutionRecord. That scope permits only the bounded handling and verification of work that had already been dispatched, as specified in section 7.7.

#### ExecutionRecord ownership and read-only view

ExecutionRecord is the authoritative record for one run. It is created in `pending`, remains mutable while open, and becomes immutable at definitive closure. Its fields and lifecycle are specified in section 7.5 and the operation-result lifecycle in sections 7.4 and 7.7.

The Executor is the sole component authorized to incorporate collaborator results into the record and to change its execution lifecycle state. Collaborators receive immutable requests and restricted read-only context/control views. They return immutable results; they do not receive a mutable ExecutionRecord, update it, or decide plan progression. ExecutionControl independently manages per-run interruption state and requests state transitions through the shared EventStream commit boundary. It does not own event sequencing or history, decide plan progression, or mutate ExecutionRecord.

A separate read-only ExecutionRecord view is available to consumers that need to inspect an execution. The view does not expose mutation operations or mutable internal collections. The concrete Python representation and serialization of this view remain implementation decisions.

All collaborator result objects are immutable at their public contract boundary. The Executor is responsible for incorporating their values into the record through its internal recording operations. This prevents evaluators, availability probes, dispatchers, invokers, verifiers, and adapters from altering the execution history indirectly.

#### Dependency composition and Executor interface

The application composition root constructs shared collaborators and a `Coordinator`; the Coordinator administers individual plan executions. The existing `coordinator/main.py` remains the procedural CLI for the initial HTTP-agent experiment. The separate `ConsoleApplication` entry point uses the general Coordinator implementation described below. The logical Coordinator receives an execution request, assigns a `run_id`, creates the per-run `EventStream`, registers its immutable event contracts and source-bound emitters, creates the per-run `ExecutionRecord` and `ExecutionControl`, and supplies the run-specific dependencies to a new Executor. It retains logical ownership of the stream and the administrative decision to finalize. For ordinary completion it closes the stream after Executor has closed record/control state; for Follow-up it requests the existing Executor transaction that atomically closes record, control scope, and stream. It does not decide plan progression.

The application composition root constructs the per-run Executor with its `ExecutionRecord`, `ExecutionControl`, `EventStream`, root admission gate, and injected sequential collaborators. The E3 execution call is:

```python
record = executor.execute(
    plan=plan,
    execution_context=execution_context,
    runtime_context=runtime_context,
    timeout_seconds=60,
)
```

The E3 implementation now provides `Executor.execute(plan, execution_context, runtime_context, timeout_seconds)` and receives the per-run `ExecutionRecord`, `ExecutionControl`, `EventStream`, root admission gate, and explicitly injected sequential collaborators. It owns validation, sequential plan progression, result recording, interruption-aware stopping, and the plan-level terminal status. The atomic-only constructor remains compatible for callers using only commit and Follow-up operations. Coordinator-driven Follow-up verification and administrative lifecycle integration are not part of E3; their contract is specified in [Follow-up E4](follow-up-e4.md). Each execution retains its own Executor, ExecutionRecord, ExecutionControl, and EventStream. Availability and Dispatcher may reuse shared collaborators only when they are safe for concurrent use and do not retain state belonging to a particular `run_id`.

The Executor is the sole owner of plan lifecycle and progression. It validates the complete plan, processes operations sequentially, invokes the readiness evaluators, Availability, Dispatcher, and verifier in the agreed order, incorporates immutable results into ExecutionRecord through the shared commit boundary, observes ExecutionControl at stage boundaries, and determines the global outcome. No evaluator, Registry, Availability, Dispatcher, invoker, verifier, adapter, ExecutionRecord, or ExecutionControl independently advances the plan.

#### Public Coordinator contract

The Coordinator receives the shared collaborators from the application composition root. A caller requesting an execution supplies the plan; it does not construct or select the Coordinator's internal collaborators.

The agreed logical public operations are:

- `create_execution(plan) -> run_id`: allocates a unique identifier, creates the isolated per-run context, creates its EventStream and fixed event contracts, creates ExecutionRecord and ExecutionControl, and prepares one Executor. It does not start plan processing. The identifier is allocated before initialization; if initialization subsequently fails, the call still returns that `run_id` and the failed run remains queryable.
- `execute(run_id)`: requests the one permitted start of that execution and returns without waiting for plan completion. It is asynchronous in behavior; the concrete concurrency mechanism is not prescribed.
- `cancel_execution(run_id)`: requests cancellation for that run through its ExecutionControl, subject to the lifecycle rules below.
- `get_execution(run_id)`: returns an immutable administrative view, including the run identifier, lifecycle state, administrative result when determined, creation/start/finalization timestamps, sanitized failure information when applicable, the immutable `ExecutionRecordView` when a record exists, and the canonical event history available for that run. It does not expose Executor, mutable ExecutionRecord or ExecutionControl objects, EventStream, or other mutable internals.
- `get_active_executions()`: returns immutable views for runs in `created`, `starting`, `running`, or `finalizing`.
- `retry_finalization(run_id)`: retries only an incomplete administrative closure of a run left in `finalizing`; it never restarts the Executor or plan. If the Follow-up atomic close transaction has already closed EventStream, retry must not attempt a second close.

An unknown `run_id` supplied to an operation requiring an existing run is rejected explicitly and does not mutate Coordinator state. Each run may be started at most once; repeated `execute` calls are rejected without changing the run. Repeated cancellation requests while one is pending do not create duplicate accepted-request events; the original request remains authoritative and the caller is told that cancellation is already pending. Rejected requests do not mutate execution state or canonical history.

The administrative view distinguishes Coordinator lifecycle from the detailed `ExecutionRecord`. Its lifecycle states are:

- `created`: the run entry and per-run context have been created and the Executor is prepared, but start has not been requested.
- `starting`: start has been requested; the Coordinator is completing the start handshake and launching or entering the Executor.
- `running`: the Executor has confirmed that it has begun processing. This confirmation is distinct from `ExecutionRecord.started_at`, which remains the time at which the validated plan enters its own `running` state.
- `finalizing`: the Executor has stopped and closed ExecutionRecord, and the Coordinator is completing administrative finalization.
- `finished`: the EventStream has been definitively closed and the Coordinator lifecycle is complete.

The administrative result is a separate field and is one of `succeeded`, `failed`, `cancelled`, or `initialization_failed`. `finished` does not imply success. The result is determined as follows: ExecutionRecord `success` maps to `succeeded`; `cancelled` maps to `cancelled`; every other terminal plan result maps to `failed`; and a failure before Executor processing begins maps to `initialization_failed`. The detailed ExecutionRecord result is retained and is never replaced by this administrative classification.

The Coordinator view has `created_at`, `start_requested_at`, `started_at`, and `finished_at`. The Coordinator's `started_at` is set when Executor confirms that it has begun processing; ExecutionRecord's separate `started_at` retains its existing meaning of entry into plan execution after successful validation. `finished_at` is set only when administrative finalization succeeds.

#### Coordinator lifecycle and per-run isolation

The Coordinator is the logical owner of execution administration, not of plan progression. It may administer multiple executions concurrently. Every execution has a unique `run_id` and an isolated per-run context containing its own Executor, ExecutionRecord, ExecutionControl, and EventStream. A component belonging to one run must not mutate another run's state or history.

The lifecycle is:

1. **Create:** allocate the `run_id`, create and register the per-run context, and prepare the Executor. The Executor is not started.
2. **Start request:** `execute(run_id)` atomically changes `created` to `starting`. The start request is one-shot.
3. **Start confirmation:** the Executor confirms that it has begun processing; the Coordinator changes `starting` to `running`. Plan validation may still be in progress. The ExecutionRecord enters its own `running` state only after successful validation.
4. **Execute:** Executor owns all plan progression. Coordinator observes lifecycle and control outcomes but does not orchestrate operations.
5. **Finalize:** Coordinator determines the administrative result and changes the run to `finalizing` after plan execution and any permitted Follow-up have reached a definitive outcome. For ordinary completion, Coordinator closes EventStream after Executor has closed record/control state. For Follow-up finalization, Executor's existing atomic transaction closes record, control scope, and EventStream together at Coordinator's request. Successful technical and administrative finalization changes the lifecycle to `finished`.
6. **Retain:** finished runs remain queryable by `run_id` for the lifetime of the Coordinator process. No automatic in-memory eviction or `run_id` reuse occurs in the initial contract.

The Coordinator's state transition and the corresponding start/cancel decision must be serialized so a start/cancel race has exactly one outcome. If cancellation takes effect before start is confirmed, the Executor must not begin plan processing. If start is confirmed first, cancellation is submitted to ExecutionControl and follows the established pending/acknowledgement semantics.

Cancellation while `created` is resolved without starting Executor: the Coordinator submits and acknowledges a cancellation request through that run's ExecutionControl, closes the pending ExecutionRecord with `cancelled`, then performs administrative finalization. This requires ExecutionRecord to support terminal closure from `pending` without setting `started_at` or creating operation-result slots. Cancellation during `starting` is serialized against start confirmation: if cancellation wins, it is acknowledged before plan processing and the Executor start gate rejects entry; if start wins, the request remains governed by ExecutionControl. During `running`, cancellation uses the existing `ExecutionControl` contract. During `finalizing` or `finished`, cancellation is rejected and cannot alter the determined result.

The existing ExecutionControl semantics remain authoritative: `cancellation_pending` is distinct from acknowledged `interrupted`; a pending request blocks new stages while allowing an already active stage to finish; withdrawal is permitted only before acknowledgement; timeout and cancellation races use the canonical event sequence; and the first acknowledged interruption cause cannot be replaced. Pre-start cancellation uses the same request and acknowledgement model but has no in-flight plan work to interrupt.

#### Failure handling

- **Context or Executor initialization failure:** once a `run_id` has been allocated, the run remains queryable. If an ExecutionRecord exists, it is closed from `pending` with `initialization_failed`; if no record could be created, the Coordinator view retains the administrative result and sanitized diagnostic outside the unavailable record/stream. If EventStream exists, its available history is retained and the Coordinator attempts to close it. An initialization failure alone does not leave the run active; if stream closure itself remains incomplete, the run stays in `finalizing` and is active only for that administrative reason.
- **Executor launch failure:** if start was requested but Executor never confirms that it began processing, the lifecycle does not enter `running`. The Coordinator records `initialization_failed`, retains the context and history needed for diagnosis, closes any open pending ExecutionRecord with that status, and attempts administrative finalization.
- **Plan execution failure:** after Executor has begun processing, an unrecoverable plan outcome is recorded and closed by Executor using the applicable detailed ExecutionRecord status. Coordinator maps that terminal result to its administrative result and closes EventStream after permitted follow-up.
- **Finalization failure:** failure to close EventStream does not rewrite the plan outcome, administrative result, or closed ExecutionRecord. The lifecycle remains `finalizing`, the run remains in `get_active_executions()`, and the available history and result remain queryable. `retry_finalization(run_id)` retries only stream closure; it is idempotent and does not rerun plan work. The run becomes `finished` only after successful closure.

A failure in one run must not compromise the Coordinator or other runs. The Coordinator isolates per-run state while reusing shared collaborators only when they are safe for concurrent use and do not retain run-specific mutable state. This contract does not prescribe threads, processes, asynchronous tasks, or a synchronization primitive. The shared EventStream commit boundary guarantees in-process atomic visibility only, not crash durability. The initial retention guarantee is process-local; persistence across process failure and a durable retention/deletion policy remain outside this increment.

#### Implemented application composition and console entry point

The current branch includes an application-level composition layer:

- `coordinator/application.py` is the composition root. `CoordinatorApplicationConfig` holds the agent endpoints and Coordinator runtime settings; `build_coordinator()` constructs the shared providers, evaluators, Registry, and Coordinator.
- `coordinator/local_providers.py` supplies local policy, explicit console consent, Windows environment checks, and HTTP-backed verification.
- `coordinator/request_interpreter.py` interprets the supported initial natural-language request deterministically. It does not create operations or bypass the catalog.
- `coordinator/catalog_resolver.py` resolves the interpretation against the operation catalog, validates parameters, and produces a validated Plan.
- `coordinator/console.py` provides `ConsoleApplication`, which collects a request, resolves and presents the plan, obtains plan approval and effects consent separately, and then creates and monitors an execution through Coordinator.

The console is an application entry point, not an alternative execution authority. Plan validation, authorization, execution, interruption handling, verification, and finalization remain within their established components. The initial interpreter supports the `create_slide_from_text` operation; language-model interpretation and voice interaction are not part of this implementation.

`coordinator.main` remains the original procedural entry point for the initial HTTP-agent experiment. `ConsoleApplication` is a separate programmatic entry point; the temporary smoke-test launcher used during validation is not a maintained command-line interface.

The first end-to-end console execution successfully created a PowerPoint file through the Content, PowerPoint, and Verification Agents. The Coordinator reported a successful execution and the Verification Agent reported `verified`. The user also opened the generated presentation and confirmed that it displayed correctly. This validates the tested operation path, not a general-purpose desktop-control capability.

E5.4 adds recovery of interrupted-run finalization from coherent snapshots and idempotent administrative closure retries. It does not resume plan execution, redispatch operations, or repeat verification. Full local validation of E5.4 remains pending.

## 8. Authorization and effects

Technical capability does not imply permission to act. Capability discovery, implementation knowledge, current readiness, and authorization are distinct. Authorization applies to the specific operation instance and its action scope; it must not be inferred merely because an operation is technically possible or appears in the catalog.

The operation contract must make relevant effects, scope, persistence, reversibility, and risks visible before execution. Applicable permission and policy constraints are evaluated for every `PlanOperation`, not once for an entire Task or Plan. An authorization result is scoped to that operation occurrence and is not transferable to another occurrence.

Authorization combines established policies with explicit user consent when required by the operation's declared requirements. Policies may permit or prohibit actions for relevant operations, resources, actors, and contexts. Required consent must be an explicit approval of the particular operation and its disclosed scope. Consent is not inferred from silence, from a broader task request, or from approval of another operation. User consent cannot override a policy prohibition.

Only an `authorized` result permits the lifecycle to continue. The evaluator's operation-level policy outcome covers all applicable rules, including any baseline policy that applies independently of the declared requirements. Each declared requirement also retains its own policy and consent outcome. The complete request/result contract and the fail-closed aggregation rules are specified in section 8.1. A missing consent response is `unknown`, not approval. Both `denied` and `unknown` block the operation and produce the global outcome `authorization_failed`, while retaining their distinct reasons in the per-operation authorization result. A blocked operation is not passed to precondition evaluation, Availability, or Dispatcher.

Authorization is evaluated immediately before preconditions, then availability, dispatch, execution, and verification. A new operation always receives a new authorization evaluation, including when its requirements appear identical to those of an earlier operation. If relevant parameters, target, effects, or context change before dispatch, the authorization decision must be evaluated against the changed operation scope rather than reused.

The `AuthorizationEvaluator` is a collaborator separate from the implementation Registry and Availability. Its Python contract is implemented in `coordinator/authorization.py`. It receives an immutable operation-scoped request with resolved parameters, declared authorization requirements and effects, a restricted authorization-context view, and a read-only provider for current interruption state. Its injected policy provider evaluates operation-level baseline policy and each requirement; an optional consent provider obtains explicit approval only when both policy checks permit it and the requirement declares consent necessary. It returns one immutable `AuthorizationResult`; it does not dispatch or mutate the target environment. Timeout, evaluator error, malformed output, or insufficient evidence yields `unknown`, except that valid evidence of prohibition is preserved. Provider implementations and their external policy/consent sources remain composition concerns.


### 8.1 Authorization evaluator contract

The authorization evaluator is invoked once for each PlanOperation, after its parameters have been resolved and immediately before precondition evaluation. Its decision applies only to that operation occurrence and the exact action scope represented by its request. It must not reuse a prior operation's decision. A change to the target, resolved parameters, declared effects, actor, or relevant authorization context requires a new evaluation.

The logical synchronous contract is:

```python
evaluate(
    request: AuthorizationRequest,
    timeout_seconds: float,
) -> AuthorizationResult
```

timeout_seconds must be positive. The evaluator must honor the supplied budget cooperatively. The coordinator's independent interruption control can acknowledge cancellation or plan timeout while the evaluator is running, but cannot assume that an arbitrary synchronous callable can be forcibly stopped.

AuthorizationRequest is an immutable, operation-scoped input containing:

- plan_operation_id and operation_id;
- the resolved parameter values for this operation;
- the complete declared authorization_requirements;
- the declared effects, including scope, persistence, and reversibility;
- a restricted, immutable AuthorizationContextView containing only authorization-relevant actor, resource, application, and environment facts.
- a read-only provider for the latest execution-control view, allowing interruption checks between policy and consent sub-evaluations.

The view must not expose implementation configuration, the implementation Registry, agent endpoints, credentials, access tokens, or unrelated runtime data. Sensitive identity or policy data is supplied only to the extent required to decide the request and is not copied into diagnostic evidence. The evaluator may consult its configured policy source and, when required, invoke an explicit consent interaction. Such an interaction is limited to obtaining a decision; the evaluator does not execute the requested operation or mutate the target application or resource.

Each AuthorizationRequirement must have a stable requirement_id, a human-readable description, and an explicit boolean consent_required declaration. The identifier is the machine-stable key used to associate a requirement with applicable policy rules and to preserve traceability when declaration order changes. The description is explanatory, not an executable policy expression. The evaluator must not infer permission or consent requirements merely by interpreting free text. The initial `create_slide_from_text` catalog entry sets `consent_required=True` for `source_read_destination_write`, so its persistent output-file creation requires explicit consent after policy permission has been established.

The evaluator assesses every declared requirement and returns one aggregate AuthorizationResult for the operation. Its result contains:

- plan_operation_id and operation_id;
- aggregate status: authorized, denied, or unknown;
- operation-level policy_status: permitted, prohibited, or unknown, including applicable baseline policies;
- sanitized operation-level policy_evidence;
- aggregate consent_status: not_required, not_requested, approved, denied, or unknown;
- an ordered requirements collection, with one AuthorizationRequirementResult per declared requirement;
- an optional sanitized reason code.

Each AuthorizationRequirementResult contains requirement_id, policy_status (permitted, prohibited, or unknown), consent_status (not_required, not_requested, approved, denied, or unknown), sanitized evidence, and an optional stable reason code.

Policy aggregation is fail-closed: any applicable prohibition yields prohibited; otherwise, any unresolved applicable policy yields unknown; only explicit permission from all applicable policy checks yields permitted. No matching rule or missing policy data is unknown, unless the policy source explicitly defines an applicable permissive baseline. The evaluator completes the operation-level and every declared requirement policy check before starting any consent interaction. Consent is requested only when all applicable policy checks permit the operation and the individual requirement declares it necessary. If policy is prohibited or unknown, consent is not_requested; if consent is not required, it is not_required. A missing or inconclusive consent response is unknown, never approval. Consent cannot override a policy prohibition.

The aggregate authorization status is denied if operation-level policy is prohibited, any requirement is prohibited, or any required consent is explicitly denied; otherwise it is unknown if operation-level policy is unknown, any requirement policy is unknown, or any required consent is unknown; otherwise it is authorized. Aggregate consent_status is denied if any required consent is denied; unknown if any required consent response is inconclusive; not_requested if consent was required but policy did not permit requesting it; approved if at least one consent was required and all such consents were approved; not_required if no requirement calls for consent. An operation with no declared authorization requirements is not exempt from applicable policy checks: the policy source must still establish permission, including through an explicitly configured permissive baseline, or the result is unknown. In that case, consent_status is not_required.

An exception, timeout, malformed response, or insufficient evidence produces unknown, unless valid evidence already establishes a prohibition. The evaluator returns sanitized evidence and stable reason codes only. Raw exception text, credentials, secrets, and sensitive values must not enter the ExecutionRecord. If interruption is acknowledged while evaluation is running, the operation remains blocked; a late result may be recorded during follow-up but cannot authorize progression.

### 8.2 Condition evaluator contract

The condition evaluator assesses one declared precondition at a time. The Executor invokes it for each condition of the current operation, after authorization has succeeded and before Availability begins. This granularity preserves individual evidence and failure reasons, allows bounded evaluation of each condition, and makes interruption between condition checks explicit.

The logical synchronous contract is:

```python
evaluate(
    request: ConditionEvaluationRequest,
    timeout_seconds: float,
) -> ConditionEvaluation
```

timeout_seconds must be positive. The evaluator must honor the supplied budget cooperatively. As with authorization, cancellation and plan timeout are controlled independently; a synchronous evaluation is not assumed to be forcibly interruptible.

ConditionEvaluationRequest is an immutable input containing:

- plan_operation_id and operation_id;
- the ConditionDefinition being evaluated;
- the current operation's resolved parameters;
- a restricted, immutable ConditionContextView containing only environment, resource, and application facts relevant to the condition; and
- a read-only provider for the latest execution-control view, so interruption is checked immediately before the observation.

The view is read-only and must not expose implementation configuration, credentials, unrelated runtime data, or mutation methods. The evaluator may use configured read-only observation sources to establish current facts, such as file existence, permissions, application availability, or environment properties. It must not create, modify, delete, launch, or otherwise change the resource or application whose state it is checking. It must not consult or invoke implementation candidates.

Each ConditionDefinition must have a stable condition_id in addition to its human-readable description. The identifier is unique within its OperationDefinition and remains stable when the condition's declaration order changes. The description is explanatory; it is not executable code or sufficient evidence by itself. A condition identifier that the evaluator does not recognize, or for which no concrete read-only check is configured, produces unknown. The evaluator must not infer that a condition is satisfied solely from its wording.

A ConditionEvaluation contains plan_operation_id, operation_id, condition_id, status (satisfied, not_satisfied, or unknown), sanitized evidence, and an optional stable reason code. Timeout, evaluator error, malformed output, or insufficient evidence yields unknown, unless independent valid evidence establishes not_satisfied.

The Executor constructs one PreconditionResult per operation. It contains plan_operation_id, operation_id, aggregate status, and the ordered individual ConditionEvaluation results. All declared conditions are evaluated in catalog declaration order even after one returns not_satisfied, so the record preserves the complete assessment; an acknowledged interruption prevents starting further condition evaluations. Aggregation is deterministic: any not_satisfied result makes the aggregate not_satisfied; otherwise, any unknown makes it unknown; otherwise it is satisfied. An operation with no declared preconditions is satisfied by definition and does not require an evaluator call. Both not_satisfied and unknown block Availability and dispatch.

The evaluator is observational only. It does not decide authorization, select an implementation, dispatch an operation, mutate shared context, or update the ExecutionRecord. `coordinator/conditions.py` implements immutable request, check-result, evaluation, and aggregate-result contracts; `ConditionEvaluator` maps stable condition identifiers to injected read-only checkers. The checker registry is independent of the implementation Registry. `aggregate_precondition_result` preserves catalog order, fills unstarted conditions with `unknown`, and applies deterministic aggregate precedence. Evidence and diagnostics follow the sensitive-data handling rules. If interruption is acknowledged while a condition is being evaluated, no later condition or readiness stage may start. A late result may be recorded during follow-up but cannot resume the plan.

## 9. Context, evidence, and execution records

Observations are evidence about a particular context and time. They must not be treated as permanently valid. Preconditions are evaluated immediately before each operation against the current state, including changes caused by earlier operations. Result-reference validation and resolution are part of the broader plan model but are not implemented in the current literal-only validator increment.

Execution records should preserve enough information to reconstruct what was requested and what happened, including as applicable:

- task/run identity;
- interpreted goal and plan;
- operations and parameters;
- resolved references;
- validation decisions;
- per-operation authorization and precondition evaluations;
- availability assessments and implementation selections;
- execution attempts and agent results;
- verification requests, observations, and evidence;
- failures, limitations, and final outcome.

The initial in-memory Python representation is implemented as described in section 11. Persistence mechanism and retention policy remain open.

## 10. Project-specific scope versus broader reference concepts

The following concepts from `adaptive-application-agent/docs/concepts.md` are useful foundations for this project: modality-independent semantic intent, the distinction between actions/operations/procedures, capability versus implementation/provider, semantic contracts, capability knowledge and validation, contextual availability, provenance, authorization, and evidence-based verification.

They are adapted to this laboratory's narrower coordinator-and-agents experiment. Their inclusion does not mean that every responsibility or mechanism described in the source project is adopted here.

In particular, the following remain outside the initial agreed scope unless separately decided:

- strategic goal decomposition and a complete goal lifecycle;
- conditional or branching plans;
- loops and parallel execution;
- autonomous replanning and adaptive recovery;
- learning from execution history;
- a generalized discovery protocol for arbitrary applications;
- distributed execution across machines.

The initial linear-plan constraint takes precedence over broader planning possibilities described in the reference project.

## 11. Physical organization of the coordinator

The coordinator's logical responsibilities are organized into the following modules and packages:

```text
coordinator/
├── main.py
├── plan.py
├── invocation.py
├── catalog.py
├── authorization.py
├── conditions.py
├── validator.py
├── availability.py
├── dispatcher.py
├── executor.py
├── execution_record.py
├── execution_control.py
├── event_stream.py
├── implementations/
│   ├── registry.py
│   └── fixed_http_agent_workflow.py
└── adapters/
    ├── __init__.py
    └── http.py
```

The coordinator modules retain the responsibilities and dependency boundaries defined in the coordinator design:

- `plan.py`: plan and operation representations.
- `catalog.py`: authoritative operation definitions. The initial implementation is a static, read-only mapping keyed by `operation_id`; `get_operation_definition` returns the definition or `None` when the identifier is unknown. It contains the initial `create_slide_from_text` definition. Dynamic registration and discovery are not part of this increment.
- `authorization.py`: immutable operation-scoped authorization requests/results, policy and consent provider protocols, and fail-closed authorization evaluation.
- `conditions.py`: immutable one-condition evaluation contracts, injected read-only checkers, interruption-aware evaluation, and deterministic precondition aggregation.
- `validator.py`: complete plan validation.
- `availability.py`: contextual implementation availability checks.
- `dispatcher.py`: selection of an available implementation and invocation; returns an immutable `DispatchResult` and does not update ExecutionRecord.
- `executor.py`: sole owner of sequential plan lifecycle, stage orchestration, and progression decisions.
- `execution_record.py`: authoritative per-run state, results, evidence, and a read-only projection of relevant canonical EventStream events; it records outcomes but does not coordinate execution or sequence events.
- `execution_control.py`: per-run cancellation, interruption acknowledgement, and deadline state; it requests atomic state/event transitions through EventStream and exposes read-only projections, but does not own event sequencing or decide plan progression.
- `event_stream.py`: per-run event contracts, source-bound emitters, global sequence, canonical event history, and the shared state/event commit boundary.
- `Coordinator` (logical responsibility; physical module placement open): creates and tracks isolated per-run execution contexts, owns each EventStream, and controls definitive stream closure.

The `implementations/registry.py` module maintains the common implementation registry used by availability assessment and dispatch. Each implementation definition has a unique `implementation_id`, an integer `priority`, a declarative configuration specification, an invocation object, and an optional availability probe. Duplicate identifiers and invalid configuration specifications are rejected; registration does not silently overwrite an existing definition. The registry stores implementation definitions, not environment-specific runtime configuration. The `adapters/http.py` module encapsulates HTTP communication with the existing agents. `main.py` remains the application entry point and does not absorb the coordinator's execution responsibilities.

The future application composition root constructs shared collaborators and the Coordinator; the Coordinator creates run-specific components and injects them into Executor. The current `main.py` remains the entry point for the initial procedural HTTP workflow, not the general Coordinator implementation. Availability and Dispatcher may share the same Registry instance when it is safe for concurrent use. ExecutionControl maintains independent state per `run_id`.

The existing `agents/` and `shared/` boundaries remain unchanged. Agent communication contracts stay in `shared/`; coordinator-domain models remain within the coordinator. This is the approved physical organization for the initial declarative-plan increment. It does not introduce additional runtime behavior or change the agreed logical contracts.

**Current Python representation:** `Plan`, `PlanOperation`, the operation-catalog contracts, `ValidationIssue`, and `ValidationResult` are represented by frozen dataclasses. `ConditionDefinition` carries a stable `condition_id`; `AuthorizationRequirement` carries a stable `requirement_id` and explicit `consent_required` flag. The catalog remains a static read-only mapping, and `validate_plan` validates literal parameter values only. The catalog's collection fields are not necessarily deeply immutable.

`coordinator/execution_record.py` implements `ExecutionRecord` as a public facade over an immutable `ExecutionRecordState` stored in a `StateCell` registered with the run's `EventStream`. It provides immutable `ExecutionRecordView`, `OperationResult`, `VerificationResult`, and validation snapshots. Preparation methods build state transitions and event specifications; publication occurs through `EventStream.commit()`. Public event history is projected from canonical EventStream snapshots. The temporary mutable draft used during preparation is not an independent authority or event history. The record begins in `pending`; successful validation followed by `start(plan)` moves it to `running` and creates one ordered `not_started` result slot per plan operation. Failed validation closes it as `validation_failed` without operation slots. It supports authorization, precondition, and availability stage-result collections, operation and verification results, follow-up windows, and definitive closure. A `success` closure requires every operation to have a `verified` result. The validated plan's immutable operation snapshot and semantic signature are retained in `ExecutionRecordState`. Startup accepts a plan whose `plan_id` and semantic signature match that snapshot; object identity is not part of the contract. A changed plan is rejected.

**Validated-plan binding:** the immutable validated-plan snapshot and semantic signature are stored in `ExecutionRecordState`. The compatibility façade and direct prepared-transition commit path therefore preserve the same binding without post-commit external metadata. Startup accepts a semantically equivalent Plan instance with the same `plan_id`; changed content is rejected. This behavior is implemented and covered by the ExecutionRecord tests.
 
The normative [atomic state and event commit contract](atomic-state-event-commit-contract.md) documents the implemented transaction boundary, immutable state model, validated-plan binding, preparation methods and compatibility façades, coherent `EventStreamSnapshot`, canonical event projections, and exceptional pending closure rules.

### 11.1 Module contracts and dependency boundaries

The coordinator modules interact through explicit inputs and outputs. The contracts below include the Python-level interfaces for RuntimeContext, invocation messages, implementation definitions, authorization, condition evaluation, and the HTTP adapter, together with the agreed ownership boundaries for execution. Concrete policy, consent, and observation providers remain injected composition dependencies.

| Module | Input | Output or responsibility |
|---|---|---|
| `plan` | Operation descriptions and parameters | Represents a `Plan` and its `PlanOperation` entries. |
| `catalog` | Operation identifier | Returns the corresponding `OperationDefinition`, if defined. |
| `validator` | Complete plan | Returns a `ValidationResult` containing validity, errors, warnings, and the validated plan when valid. The current increment validates literal parameters only. |
| `availability` | Current plan operation, implementation registry, and the plan execution's immutable runtime context | `coordinator/availability.py` validates and normalizes each candidate's configuration, builds restricted context views, evaluates every declared candidate in lexical identifier order, and returns immutable candidate and operation-level results. It does not select or invoke implementations. |
| `authorization` | `AuthorizationRequest`, positive timeout, injected policy provider, optional consent provider | `AuthorizationEvaluator` checks baseline policy and each requirement, obtains consent only when explicitly required and permitted, and returns immutable `AuthorizationResult` with ordered per-requirement outcomes. It fails closed and does not access the implementation Registry or dispatch. |
| `conditions` | `ConditionEvaluationRequest`, positive timeout, checker selected by stable `condition_id` | `ConditionEvaluator` invokes at most one configured read-only checker and returns one immutable `ConditionEvaluation`. `aggregate_precondition_result` constructs the ordered `PreconditionResult`; neither operation accesses the implementation Registry, mutates context, or dispatches. |
| `dispatcher` | Plan operation, availability result, resolved parameters, runtime context, and Registry | `coordinator/dispatcher.py` validates the matching availability assessment, selects the available candidate with the highest priority (lexicographically smallest identifier breaks ties), invokes it, sanitizes its response, and returns an immutable `DispatchResult`. If no candidate is available, invokes nothing. It does not create or update `OperationResult`. |
| `executor` | Plan, runtime context, and explicitly injected collaborators | Solely coordinates validation, authorization, preconditions, Availability, sequential dispatch, verification, interruption-aware progression, result recording, and final execution state; returns an `ExecutionRecord`. |
| `execution_record` | Executor-authorized state transitions and results | Implements the per-run record and immutable read-only snapshots; exposes relevant events as a typed projection of EventStream history; it does not own event sequencing or coordinate execution. |
| `execution_control` | Per-run control requests, work admissions, completion reports, and deadline events | Maintains independent interruption, admission-ledger, dispatch-provenance, and deadline state per `run_id`; prepares state transitions and associated event batches for atomic commit through EventStream; it does not own event sequencing or decide plan progression. The restricted root, stage-scoped, and post-interruption verification admission gates are implemented. `WorkAdmissionRunner` is the Executor-owned bridge for normal stage child work: it admits through the stage capability, starts through the root gate, invokes one callback, and completes the admission. Authorization, consent, condition checking, availability probing, dispatch invocation, and verification provider calls accept a runner and map rejected admissions to their existing fail-closed result contracts. E3 creates and passes stage-scoped runners for these normal execution stages. |
| `Coordinator` (logical) | Execution request and shared collaborators | Creates and tracks isolated per-run components and owns each EventStream. The Executor's final atomic Follow-up transaction closes the record, control scope, and EventStream together. Physical module placement remains open. |
| `invocation` | Resolved operation parameters and one implementation's normalized configuration | Defines immutable `InvocationRequest` and `InvocationResponse` contracts. |
| `implementations.registry` | Implementation identifier | Returns the corresponding `ImplementationDefinition`, if registered; provides the common candidate definitions used by Availability and Dispatcher, including priority and the optional availability probe. |
| `implementations.fixed_http_agent_workflow` | `InvocationRequest` or restricted `RuntimeContextView`, plus timeout budget | Provides the initial invoker and its paired availability probe. The probe checks Content Agent and PowerPoint Agent health only; it does not probe Verification Agent. A factory builds the `ImplementationDefinition` with required endpoint configuration. The invoker executes extraction and slide creation without artifact verification. |
| `verification` | One dispatched operation, its declared criteria, restricted observations, and control view | Defines immutable verification requests, provider evidence/observation contracts, and the evaluator that aggregates evidence into the existing `VerificationResult`. The evaluator accepts a narrow `VerificationWorkRunner` protocol implemented by the normal Executor runner and the restricted Follow-up adapter. It does not mutate execution state or decide plan progression. |
| `adapters.http` | Agent endpoint, JSON payload, and timeout | Performs HTTP/JSON transport and translates the existing agent endpoint envelopes. It exposes verification transport for the separate verification stage. |

The following dependency boundaries apply:

- `plan` and `catalog` do not depend on execution modules.
- `validator` consults `catalog`, but does not consult the implementation registry.
- `authorization` consults only its injected policy and consent providers; `conditions` consults only its injected read-only checkers; `verification` consults only its injected verification provider and restricted request/control views. None of these evaluators depends on the implementation Registry or Availability.
- `availability` consults the implementation registry and runtime context to assess registration and contextual readiness; it evaluates every candidate and does not select or invoke implementations.
- `dispatcher` consults the same registry to resolve the selected implementation and its adapter.
- `executor` is the sole owner of plan progression and coordinates the authorization and condition evaluators, per-operation availability assessment, dispatcher, verification evaluator, ExecutionControl, and ExecutionRecord.
- `execution_record` accepts state-transition requests only from Executor, exposes a read-only view to other consumers, and does not coordinate execution or own event history.
- `execution_control` owns interruption, deadline, and work-admission state independently per run; it retains an immutable admission ledger and dispatch-admission provenance, prepares admission/completion transitions, and commits their events through the per-run EventStream. `work_admission.py` supplies restricted Executor-root and stage-scoped admission capabilities plus the scoped `WorkAdmissionRunner` used to execute separately admitted child units.
- `event_stream` is the sole authority for per-run event contracts, source authorization, global sequence, canonical history, and the atomic state/event commit boundary.
- `Coordinator` creates and tracks per-run contexts and owns their EventStreams. For ordinary completion, it closes the stream after Executor has closed the record/control state. For Follow-up finalization, it requests the existing Executor transaction that atomically closes record, control scope, and stream; see [Follow-up E4](follow-up-e4.md).
- All collaborator requests and returned results are immutable at their public contract boundaries. Executor alone incorporates returned results into ExecutionRecord.
- The HTTP adapter encapsulates transport details and agent-specific request/response translation. Other coordinator modules do not depend on HTTP endpoints or transport details. The adapter returns immutable contract results and does not update ExecutionRecord.
- `availability` and `dispatcher` share the immutable Registry and normalize the selected implementation's configuration independently at their respective boundaries. Availability invokes probes only; Dispatcher invokes implementation callables only. `sanitization` removes direct textual occurrences of known sensitive configuration values from returned structured data and diagnostics; it is defense in depth, not a sandbox.

The validator checks that catalog entries exist and that their declared implementation references are structurally valid according to the catalog definition. It does not establish that those implementations are registered or usable. Availability performs those environment-dependent checks. This separation avoids duplicating registry knowledge in the validator.

Authorization and precondition evaluation are separate collaborators in the execution lifecycle and are independent of the implementation Registry and Availability. Their contracts are described in sections 7 and 8 and are implemented in `coordinator/authorization.py` and `coordinator/conditions.py`. Policy, consent, and read-only observation providers are injected; no concrete external policy service, consent UI, or environment-specific condition checker is selected by these modules.

### 11.2 Coordinator runtime ownership

The module tree above describes the intended physical organization. `coordinator/coordinator.py` implements the E5 lifecycle increment: isolated per-run composition, immutable administrative views, asynchronous start/cancel arbitration, bounded Follow-up policy and waiting, interrupted-run technical finalization, administrative result mapping, and finalization retry. This implementation remains distinct from the procedural `coordinator/main.py` workflow. The application composition root constructs shared collaborators and a Registry; Coordinator creates per-run execution contexts, including one immutable RuntimeContext per execution, and injects them into Executor.

**Current Python implementation:** `coordinator/runtime_context.py` provides `RuntimeContext`, `RuntimeContextView`, and their factories. `coordinator/authorization.py` provides immutable operation-scoped authorization contracts, policy/consent provider protocols, and fail-closed evaluation. `coordinator/conditions.py` provides immutable single-condition contracts, injected read-only checkers, interruption-aware evaluation, and precondition aggregation. `coordinator/verification.py` provides stable criterion contracts, immutable verification requests/context/evidence, a provider protocol, and deterministic `VerificationEvaluator` aggregation; E3 integrates it as the independent verification stage. `coordinator/invocation.py` provides deeply immutable `InvocationRequest` and `InvocationResponse` messages. `coordinator/implementations/registry.py` provides immutable implementation definitions, configuration specifications, and the read-only `Registry`. `coordinator/adapters/http.py` provides HTTP/JSON communication with the existing agent endpoints, and `coordinator/implementations/fixed_http_agent_workflow.py` provides the initial invoker and paired availability probe for `create_slide_from_text`, plus a factory for its Registry definition. The probe checks Content Agent and PowerPoint Agent health; artifact verification remains a separate stage. `coordinator/availability.py` implements candidate configuration normalization, probe execution, candidate assessments, and aggregate availability. `coordinator/dispatcher.py` implements deterministic selection and invocation. `coordinator/sanitization.py` provides recursive redaction of known sensitive configuration values from structured outputs. E3 implements sequential plan orchestration. E4 provides coherent pending-work snapshots and restricted Follow-up verification. E5.3 integrates Coordinator-owned bounded Follow-up scheduling and the no-eligible-verification finalization path; the implementation and local validation status are tracked in [Coordinator E5](coordinator-e5.md).

## 12. Relationship to the current implementation

**Implemented and verified in the initial experiment:**

- a coordinator and three specialized agents running as independent processes;
- local HTTP/JSON communication;
- deterministic content extraction from a local text file;
- creation of one PowerPoint slide through PowerPoint COM;
- independent inspection of the saved `.pptx` artifact;
- a fixed coordinator workflow with execution logging.

The initial workflow has been executed successfully in the owner's Windows environment with PowerPoint 2013. The recorded validation is in [Experiment validation](experiment-validation.md).

**Implemented in the current code, but limited to the initial increment:**

- `Plan` and `PlanOperation` data structures;
- a static authoritative operation catalog containing the initial `create_slide_from_text` definition;
- structural plan validation against catalog parameters, accepting literal values only and rejecting result references;
- stable `condition_id` and `requirement_id` identifiers, plus explicit `consent_required` declarations, in catalog definitions;
- immutable per-execution `RuntimeContext` and restricted `RuntimeContextView`, including recursive freezing and defensive copying of supported data;
- immutable `ImplementationDefinition`, declarative configuration specifications, field constraints, default validation, and a duplicate-safe read-only `Registry`;
- deeply immutable `InvocationRequest` and `InvocationResponse` contracts;
- an HTTP/JSON adapter for the existing Content, PowerPoint, and Verification Agent endpoints;
- the initial `fixed_http_agent_workflow` invoker and paired availability probe, plus a factory for its Registry definition; the probe checks Content Agent and PowerPoint Agent, while verification remains separate;
- operation-level `Availability` with normalized configuration, restricted probe views, complete candidate evaluation, and deterministic aggregation;
- `Dispatcher` with explicit-priority selection, deterministic tie-breaking, immutable invocation messages, and sanitized invocation results;
- operation-scoped `AuthorizationEvaluator` with immutable context/request/result models, injected policy and consent provider protocols, fail-closed aggregation, bounded cooperative evaluation, and interruption checks between sub-evaluations;
- single-condition `ConditionEvaluator` with immutable context/request/result models, injected read-only checker protocols, bounded cooperative evaluation, interruption checks, and ordered precondition aggregation;
- shared diagnostic sanitization for sensitive configuration values;
- transactional `ExecutionRecord` and `ExecutionControl` state integrated with the canonical `EventStream`;
- the first `ExecutionControl` work-admission increment: immutable stage/child admission ledger, capability-bound run-scoped permits, completion tracking, cancellation/interruption admission rules, invocation provenance, and closure rejection while work remains admitted;
- the restricted `WorkAdmissionGate` with an Executor-root capability and non-expandable stage-scoped child capabilities;
- the `WorkAdmissionRunner`, an Executor-owned bridge that performs child admission, effective start through the root gate, callback execution, and completion; collaborator APIs accept this scoped runner for each independently admitted unit of external work;
- coherent EventStream snapshots and atomic multi-owner state/event commits;
- the minimal Executor bridge that commits prepared ExecutionRecord and ExecutionControl transitions atomically; it does not yet orchestrate plan execution.

**Not yet implemented:**

- natural-language interpretation;
- multi-operation execution;
- internal/external composition as general mechanisms;
- result references between operations;
- generic capability registration;
- concrete provider composition for `VerificationEvaluator` in each application deployment;
- concrete external policy and consent providers, including a user-facing consent interaction;
- environment-specific read-only condition checkers and observation sources;
- durable persistence and recovery of multi-run Coordinator state across process failure;
- concrete provider composition for application-specific Follow-up verification and observation sources.

The current `SlideContent` and agent request/response contracts are specific to the first PowerPoint experiment. They must not be mistaken for the final general-purpose operation or plan model.

## 13. Reference

Conceptual source adapted from the separate project:

## 7.10 Sequential Executor E3

The E3 implementation contract is recorded in [Executor E3](executor-e3.md). E3 implements sequential orchestration; Executor owns plan progression, stage admission, and plan-level ExecutionStatus. E4 adds coherent pending-work detection and restricted verification processing. E5.1 composes isolated per-run components and immutable views; E5.2 adds asynchronous start/cancel arbitration; E5.3 integrates bounded Follow-up, typed finalization without a Follow-up window, and end-to-end administrative closure. Coordinator owns Follow-up duration and waiting policy. Executor derives the technical terminal status from the acknowledged interruption cause and performs the required atomic technical closure. The implementation and user validation status are tracked in [Coordinator E5](coordinator-e5.md).

The implementation uses an explicit immutable `ExecutionContext` with six scopes: `actor`, `resources`, `application`, `environment`, `observations`, and `evidence_sources`. `ExecutionContext.environment` is canonical. While the existing `RuntimeContext` continues to expose an environment mapping to availability probes, the Executor must enforce equality between the two views at entry. `RuntimeContext.implementation_config` remains the separate per-implementation configuration source.
