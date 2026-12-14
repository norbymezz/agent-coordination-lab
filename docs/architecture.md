# Conceptual architecture

## Status and purpose

This document records the conceptual model agreed for Agent Coordination Lab and the concepts adapted from the `adaptive-application-agent` project.

It describes intended responsibilities and behavior. It does not prescribe programming languages, frameworks, packages, data structures, protocols, process boundaries, or deployment topology.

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

### 5.5 Initial plan data contract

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
| `parameters` | object | Parameter values, which may be literals or explicit references to earlier operation results. |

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

### 5.4 References between operations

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

## 7. Validation and execution lifecycle

### 7.1 Validation before execution

The complete plan is validated before its first operation is executed.

Validation covers:

- whether every operation is in the authoritative catalog;
- whether required parameters are present and valid;
- whether parameter values satisfy constraints;
- whether result references point to valid earlier results;
- whether dependencies and ordering are coherent;
- whether the catalog definition declares implementation references in the expected form.

The validator does not consult the implementation registry and does not determine whether an implementation is registered, configured, or currently available. Those checks belong to the availability assessment. Authorization remains a separate requirement before dispatch; a general authorization mechanism is not part of the initial declarative-plan increment.

Additional operation-specific checks may still be required during execution because application state and resource availability can change.

### 7.2 Execution and verification are separate

An agent's report that it performed an operation is execution evidence. It is not, by itself, proof that the intended effect occurred.

Verification is an explicit part of the plan. It evaluates observable evidence against the operation's expected result and postconditions.

The system distinguishes at least:
- **Executed:** the responsible agent reports that it attempted or performed the operation.
- **Verified:** independent or otherwise appropriate evidence establishes the required result.
- **Not verifiable:** sufficient evidence could not be obtained to establish the result.

A plan or task must not be reported as successfully completed merely because all execution requests returned without transport errors.

### 7.3 Initial failure behavior

For the initial architecture:

- a failed operation stops the plan;
- later operations are not executed;
- results and evidence from operations already executed are retained;
- the failure identifies the operation and its cause;
- automatic retries are not performed.

The system must preserve the distinction between execution failure, verification failure, and an outcome that cannot be determined.

### 7.4 Cancellation

Cancellation may be requested externally for a specific execution, identified by its `run_id`. The request and its recognition by the executor are distinct events: requesting cancellation does not mean that the plan has already been cancelled.

When a cancellation request is received, the system records a `cancellation_requested` event with its timestamp. The executor checks for pending cancellation before starting each operation. When it detects the request, it records `cancellation_acknowledged`, does not start further operations, and retains all results and evidence collected so far.

A cancellation request may be withdrawn while it is still pending recognition by the executor. Withdrawal is no longer possible once the executor has acknowledged the request. If withdrawal and acknowledgement race, the system must establish a single ordering between them so that only the event that takes effect first determines the outcome.

An operation already in progress is not assumed to be immediately interruptible. The system does not forcibly interrupt it as part of this initial behavior. If its completion can be observed, its result is recorded; otherwise, its outcome is recorded as indeterminate. The exact representation of an indeterminate operation outcome and any technical interruption mechanism remain open.

### 7.5 Timeouts

A timeout is distinct from an external cancellation request. Cancellation expresses a request to stop; a timeout occurs when an established time limit expires.

A time limit may apply to an individual operation or to the plan as a whole. When either limit expires, the executor stops the plan and does not start further operations. Results and evidence already obtained are retained.

If an operation was in progress when its timeout expired and its outcome cannot be determined, that outcome is recorded as indeterminate. Expiration does not imply that the underlying agent or application was successfully interrupted.

Every operation is subject to the plan-level timeout. An individual operation may additionally have its own timeout; this operation-level limit is optional. The plan-level timeout starts when the execution record enters `running`; it does not include time spent in `pending`, validation, or availability checks. When both the plan-level and operation-level timeouts are active, the first one to expire determines the timeout event. Either timeout stops the plan. The actual timeout values, configuration mechanism, and technical interruption mechanism remain open.

## 8. Authorization and effects

Technical capability does not imply permission to act.

Capability discovery, implementation knowledge, current readiness, and authorization are distinct. Authorization applies to the specific task and action scope; it must not be inferred merely because an operation is technically possible or appears in the catalog.

The operation contract should make relevant effects, scope, persistence, reversibility, and risks visible before execution. The coordinator or other responsible core component must apply applicable permission and policy constraints before dispatch.

## 9. Context, evidence, and execution records

Observations are evidence about a particular context and time. They must not be treated as permanently valid. If a material state change invalidates a precondition or result reference, the affected determination must be reassessed before dependent work proceeds.

Execution records should preserve enough information to reconstruct what was requested and what happened, including as applicable:

- task/run identity;
- interpreted goal and plan;
- operations and parameters;
- resolved references;
- validation decisions;
- execution attempts and agent results;
- verification requests, observations, and evidence;
- failures, limitations, and final outcome.

The exact record format, persistence mechanism, and retention policy remain open.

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
├── catalog.py
├── validator.py
├── availability.py
├── dispatcher.py
├── executor.py
├── execution_record.py
├── implementations/
│   └── registry.py
└── adapters/
    └── http.py
```

The seven logical modules retain the responsibilities and dependency boundaries defined in the coordinator design:

- `plan.py`: plan and operation representations.
- `catalog.py`: authoritative operation definitions.
- `validator.py`: complete plan validation.
- `availability.py`: contextual implementation availability checks.
- `dispatcher.py`: implementation resolution and invocation.
- `executor.py`: sequential plan lifecycle and execution control.
- `execution_record.py`: execution state, results, evidence, and events.

The `implementations/registry.py` module maintains the common implementation registry used by availability assessment and dispatch. The `adapters/http.py` module encapsulates HTTP communication with the existing agents. `main.py` remains the application entry point and does not absorb the coordinator's execution responsibilities.

The existing `agents/` and `shared/` boundaries remain unchanged. Agent communication contracts stay in `shared/`; coordinator-domain models remain within the coordinator. This is the approved physical organization for the initial declarative-plan increment. It does not introduce additional runtime behavior or change the agreed logical contracts.

### 11.1 Module contracts and dependency boundaries

The coordinator modules interact through explicit inputs and outputs. These contracts describe responsibilities and information flow; they do not prescribe specific Python classes, function signatures, or storage mechanisms.

| Module | Input | Output or responsibility |
|---|---|---|
| `plan` | Operation descriptions and parameters | Represents a `Plan` and its `PlanOperation` entries. |
| `catalog` | Operation identifier | Returns the corresponding `OperationDefinition`, if defined. |
| `validator` | Complete plan | Returns a `ValidationResult` containing validity, errors, warnings, and the validated plan when valid. |
| `availability` | Validated plan | Returns an `AvailabilityResult` describing the availability of candidate implementations. |
| `dispatcher` | Plan operation, selected implementation, resolved parameters | Invokes the implementation through its adapter and returns an `OperationResult`. |
| `executor` | Plan | Coordinates validation, availability assessment, sequential dispatch, reference resolution, stopping conditions, and final execution state; returns an `ExecutionRecord`. |
| `execution_record` | Execution events, results, evidence, and state changes | Maintains the execution record; it does not decide what to execute. |
| `implementations.registry` | Implementation identifier | Returns the corresponding `ImplementationDefinition`, if registered. |
| `adapters.http` | Agent-specific request data | Performs HTTP communication and returns the agent response in the adapter contract. |

The following dependency boundaries apply:

- `plan` and `catalog` do not depend on execution modules.
- `validator` consults `catalog`, but does not consult the implementation registry.
- `availability` consults the implementation registry to assess registration, configuration, requirements, and contextual readiness.
- `dispatcher` consults the same registry to resolve the selected implementation and its adapter.
- `executor` coordinates the validator, availability assessment, dispatcher, and execution record.
- `execution_record` stores information and exposes record updates; it does not depend on or control the executor.
- The HTTP adapter encapsulates transport details and agent-specific request/response translation. Other coordinator modules do not depend on HTTP endpoints or transport details.

The validator checks that catalog entries exist and that their declared implementation references are structurally valid according to the catalog definition. It does not establish that those implementations are registered or usable. Availability performs those environment-dependent checks. This separation avoids duplicating registry knowledge in the validator.

Authorization remains conceptually distinct from technical capability and availability. The architecture requires applicable authorization before dispatch, but a dedicated authorization module or mechanism has not been designed or implemented in this initial increment.

## 12. Relationship to the current implementation

**Implemented and verified in the initial experiment:**

- a coordinator and three specialized agents running as independent processes;
- local HTTP/JSON communication;
- deterministic content extraction from a local text file;
- creation of one PowerPoint slide through PowerPoint COM;
- independent inspection of the saved `.pptx` artifact;
- a fixed coordinator workflow with execution logging.

The initial workflow has been executed successfully in the owner's Windows environment with PowerPoint 2013. The recorded validation is in [Experiment validation](experiment-validation.md).

**Not yet implemented:**

- natural-language interpretation;
- the authoritative operation catalog;
- general plan representation and validation;
- multi-operation execution;
- internal/external composition as general mechanisms;
- result references between operations;
- generic capability and implementation registration;
- plan-declared verification operations;
- general authorization evaluation.

The current `SlideContent` and agent request/response contracts are specific to the first PowerPoint experiment. They must not be mistaken for the final general-purpose operation or plan model.

## 13. Reference

Conceptual source adapted from the separate project:

- `adaptive-application-agent/docs/concepts.md`
- `adaptive-application-agent/AGENTS.md`
- `adaptive-application-agent/docs/design/text-insert.md`

These references belong to a different repository. This document records only the concepts selected and adapted for Agent Coordination Lab; it does not make the two projects share an implementation or an identical architecture.
