# Agent Coordination Lab

A minimal experimental platform for coordinating independent agents that interact with real desktop applications.

## Purpose

Explore how a coordinator delegates work to independent agents, combines their results, and verifies an operation performed in a desktop application.

The first experiment creates one PowerPoint slide from a local text file.

## Architecture

- **Coordinator:** receives the request, calls the agents, records execution events, and only reports success after independent artifact verification.
- **Content Agent:** extracts a title, the first prose paragraph, and explicitly marked list items from a UTF-8 text file.
- **PowerPoint Agent:** validates structured slide content, creates one slide through PowerPoint COM, saves a `.pptx`, and returns execution evidence.
- **Verification Agent:** independently inspects the saved OOXML package and checks its integrity, slide count, title, and body against the expected content. It is deterministic and does not use a language model.

The agents run as independent processes and communicate through local HTTP using JSON. Each agent owns its specialized logic; the coordinator orchestrates the workflow.

The [conceptual architecture](docs/architecture.md) records the agreed general model, operation and capability distinctions, plan constraints, catalog responsibilities, and the boundary between conceptual agreements and the current implementation.

The existing `coordinator.main` command remains the procedural entry point for the initial HTTP-agent experiment; it is distinct from the general multi-run Coordinator. The declarative-plan core (`EventStream`, `ExecutionRecord`, and `ExecutionControl`) shares one canonical event history and atomic state/event commit boundary. On `main`, `coordinator.executor.Executor` provides the atomic transition bridge. The `feat/sequential-executor-e3` branch extends that Executor with sequential plan orchestration and E4 Executor-side Follow-up verification. E5.1 provides isolated per-run composition and immutable views; E5.2 adds asynchronous start/cancel arbitration; E5.3 integrates bounded Follow-up, no-window interruption finalization, and administrative closure. E5.4 adds recovery of incomplete finalization and idempotent administrative closure retries. E5.3 and E5.4 have been locally validated; the complete test suite passes (437 tests). The asynchronous implementation uses `ThreadPoolExecutor` with configurable `max_workers`.

## Current implementation status

- **Content Agent:** implemented in CLI and HTTP server modes. Its extraction behavior is deterministic and does not summarize or rewrite text semantically.
- **PowerPoint Agent:** implemented in CLI and HTTP server modes. PowerPoint COM execution has been verified locally with Microsoft PowerPoint 2013. Existing output files are never overwritten; choose a new output path for each run.
- **Verification Agent:** implemented in CLI and HTTP server modes. It reads the saved `.pptx` package independently, validates ZIP integrity and OOXML relationships, checks that exactly one slide exists, and compares the extracted title and body with the expected content.
- **Coordinator:** checks the health of all three agents, delegates extraction and slide creation, requests artifact verification, and reports success only when verification passes. Events and durations are recorded in `logs/coordinator.jsonl`.
- **Inter-process communication:** implemented with the Python standard library HTTP server and JSON requests. Services bind to `127.0.0.1` by default.
- **Declarative execution foundation:** immutable per-execution runtime context and restricted implementation views; validated implementation definitions and a read-only Registry; immutable invocation messages; an HTTP/JSON adapter; and a shared HTTP invoker for `extract_slide_content` and `create_slide_from_text`. Operation-level Availability evaluates every candidate and its configuration without invoking it; Dispatcher selects deterministically by priority and invokes only an available candidate. The initial workflow probe checks Content Agent and PowerPoint Agent, while artifact verification remains a separate stage. Full Executor orchestration remains pending on `main`; sequential orchestration is implemented and locally validated on `feat/sequential-executor-e3` (353 tests passed). A generic `VerificationEvaluator` validates immutable provider observations against stable catalog criterion identifiers and produces the existing `VerificationResult`; the E3 sequential Executor now integrates it as the independent verification stage, the current application composition supplies the concrete verification provider. Authorization and precondition evaluation are implemented as independent collaborators: `AuthorizationEvaluator` applies baseline and per-requirement policy, requests consent only when explicitly declared and permitted, and fails closed; `ConditionEvaluator` runs one configured read-only check per stable condition identifier, while `aggregate_precondition_result` preserves declaration order and deterministic aggregation. Both receive restricted immutable context and consult current interruption state. The current application composition supplies local policy, console consent, and Windows environment checks. The E2 collaborator boundary now accepts an Executor-owned `WorkAdmissionRunner`: authorization policy/consent checks, condition checkers, availability probes, implementation invocations, and verification providers each execute as separately admitted child work. The runner commits effective start before invoking the callback and completes the admission even when the callback raises; the E3 branch now includes the immutable seven-scope ExecutionContext and the first sequential Executor orchestration, with local validation complete (353 tests passed); see [Executor E3](docs/executor-e3.md). Per-run interruption control now includes immutable work admissions, explicit effective-start events, and a pure typed detector for unresolved readiness, execution, and verification work. Coordinator opens a bounded Follow-up window only when a terminal dispatched operation has an eligible verification obligation. When no eligible verification exists, Executor finalizes unresolved obligations without creating a Follow-up window. Typed `FollowUpResolution` records represent deadline and no-window finalization as readiness `unknown`, execution `indeterminate`, or verification `not_verifiable`. A restricted `FollowUpAdmissionGate` admits verification only for eligible pre-interruption dispatches; the E4 `FollowUpVerificationRunner` now adapts that capability to the shared `VerificationWorkRunner` protocol, ensuring admission and effective start precede the provider callback. `Executor.finalize_follow_up(timestamp)` resolves remaining obligations at the deadline or closes early when none remain, derives the technical status from the acknowledged interruption cause, finalizes outstanding admissions, and atomically closes record, control scope, and EventStream. `Executor.finalize_interrupted(timestamp)` resolves obligations without opening a Follow-up window when no verification is eligible. Coordinator owns the duration/waiting policy and administrative result. The E3 sequential Executor and E4 Executor-side Follow-up verification integration are locally validated; the user confirmed 360 passing tests. E4 reuses the original plan/context and restricted Follow-up admission runner. E5.1 composes isolated per-run EventStream, ExecutionRecord, ExecutionControl, and Executor instances and exposes immutable run views. E5.2 adds asynchronous start/cancel arbitration, pre-start cancellation, cooperative cancellation requests, worker failure retention, ordinary terminal stream closure, finalization retry, and shutdown. E5.3 implements the bounded Follow-up lifecycle and interrupted-run administrative finalization. E5.4 adds snapshot-based recovery and idempotent finalization retry; it has passed full local validation (437 tests). See [Follow-up E4](docs/follow-up-e4.md) and the [Coordinator E5 technical design and progress](docs/coordinator-e5.md).

## First experiment: validation result

The initial four-process workflow has been executed successfully in the user's Windows environment with PowerPoint 2013.

- Unit tests: **25 passed**.
- Integrated execution: **success**.
- Independent artifact verification: **6 of 6 checks passed**.
- Execution duration: **1.341 seconds**.
- Saved PowerPoint artifact: **40,547 bytes**.

The verifier confirmed file existence, ZIP integrity, presentation structure, one-slide count, title, and body text. This result does not include visual rendering or live-window verification. See [the complete experiment validation record](docs/experiment-validation.md) for scope and details.

## Console application: end-to-end smoke test

The current branch adds a programmatic console application on top of the general Coordinator:

- `coordinator/application.py` composes the shared providers, evaluators, Registry, and Coordinator.
- `coordinator/request_interpreter.py` deterministically interprets the initial supported request.
- `coordinator/catalog_resolver.py` validates the requested operation and parameters against the catalog and produces a Plan.
- `coordinator/local_providers.py` supplies local policy, explicit console consent, Windows environment checks, and HTTP-backed verification.
- `coordinator/console.py` provides `ConsoleApplication`, which presents the plan, obtains plan approval and effects consent separately, and monitors the execution.

The initial supported goal is `create_powerpoint_from_text_file`. The catalog resolver expands it into `extract_slide_content` followed by `create_slide_from_text`, connected through a verified `$ref` to the extracted `content`. The interpreter is deterministic; it does not use an LLM. Voice interaction is not implemented in this repository. A provisional local HTTP interaction API is available for external clients such as GhostLLM; it does not add voice processing to the backend. The original `coordinator.main` command remains available for the initial procedural HTTP-agent workflow. The console smoke-test launcher was temporary and is not a maintained CLI command.

The end-to-end console smoke test successfully:
- interpreted and catalog-validated the request;
- obtained explicit plan approval and effects consent;
- executed the Content Agent, PowerPoint Agent, and Verification Agent workflow;
- created a real `.pptx` file;
- received a successful Coordinator lifecycle result and `verified` from the Verification Agent.

The user opened the generated presentation and confirmed that it displayed correctly. This validates the tested operation path, not general-purpose desktop control.

See [Coordinator E5](docs/coordinator-e5.md) and [the architecture contracts](docs/architecture.md#79-coordinator-component-contracts-and-ownership) for the implementation boundaries and status.

## Local HTTP interaction API

The `feat/sequential-executor-e3` branch also provides a provisional local HTTP/JSON API for external interaction clients. The first intended client is [GhostLLM](https://github.com/norbymezz/ghost_llm), which supplies the desktop and voice interface; coordination, plan approval, consent handling, execution, and result verification remain responsibilities of this repository.

The API is an adapter over the interaction application and service. It does not implement speech recognition, voice processing, or a general-purpose desktop-control interface. Its current implementation is intended to enable the first local integration and should not be treated as the final architecture.

- API contract, routes, request/response schemas, authentication, and current limitations: [Local HTTP API](docs/local-http-api.md).
- The default server binding is local loopback (`127.0.0.1:8780`); authenticated endpoints use the configured bearer token.
- Interaction state is currently held in memory. Session and request recovery after a backend restart, durable storage, and multi-instance operation are outside the current scope.
- The initial supported goal is `create_powerpoint_from_text_file`, resolved into the catalog operations `extract_slide_content` and `create_slide_from_text`. The latter receives the verified structured content through the execution context; it does not reread the source file.

The existence of this API does not mean that voice interaction or general-purpose application control is implemented in the backend.

## Declarative text-to-PowerPoint composition

The initial goal `create_powerpoint_from_text_file` resolves into this ordered plan:

1. `extract_slide_content(input_path)` invokes the Content Agent and returns a structured `content` result.
2. `create_slide_from_text(content, output_path)` receives `content` through
   `{"$ref": "read-source.content"}` and invokes the PowerPoint Agent without rereading the source file.

The Executor publishes the extraction result to the per-execution context only after its result-schema verification succeeds. The PowerPoint operation is then verified independently against the saved artifact. The implementation and automated tests are published on `feat/verified-operation-result-refs`; local test-suite execution and a real Windows/PowerPoint composition run remain the next verification steps. See [verified operation result references](docs/verified-operation-result-references.md).

## Requirements

- Python 3.10 or newer.
- Windows.
- Microsoft PowerPoint installed.
- Dependencies from `requirements.txt` (`pywin32`).

Install dependencies from the repository root:

```powershell
python -m pip install -r requirements.txt
```

## Run the coordinated workflow

Start each agent in its own PowerShell terminal, from the repository root.

**Terminal 1 — Content Agent:**

```powershell
python -m agents.content_agent.main --serve
```

It listens on `http://127.0.0.1:8765`.

**Terminal 2 — PowerPoint Agent:**

```powershell
python -m agents.powerpoint_agent.main --serve
```

It listens on `http://127.0.0.1:8766`.

**Terminal 3 — Verification Agent:**

```powershell
python -m agents.verification_agent.main --serve
```

It listens on `http://127.0.0.1:8767`.

**Terminal 4 — Coordinator:**

```powershell
python -m coordinator.main examples/informe.txt --output output/resultado-coordinado.pptx
```

The coordinator executes the complete flow. On success, it prints a JSON report including the verification checks, and PowerPoint opens the generated presentation. The coordinator also appends structured events to `logs/coordinator.jsonl`.

Optional coordinator arguments:

- `--content-agent-url` — Content Agent base URL (default `http://127.0.0.1:8765`).
- `--powerpoint-agent-url` — PowerPoint Agent base URL (default `http://127.0.0.1:8766`).
- `--verification-agent-url` — Verification Agent base URL (default `http://127.0.0.1:8767`).
- `--timeout` — HTTP timeout in seconds (default `120`).
- `--log` — execution log path (default `logs/coordinator.jsonl`).

Stop each server with `Ctrl+C` in its terminal.

## Run agents individually

The command-line modes remain available.

```powershell
python -m agents.content_agent.main examples/informe.txt
python -m agents.powerpoint_agent.main logs/slide-content.json --output output/resultado-individual.pptx
```

The PowerPoint Agent starts an isolated PowerPoint instance. It does not attach to or close presentations already open in the user's session.

## Run unit tests

```powershell
python -m unittest discover -s tests -v
```

The unit tests do not require PowerPoint because COM automation is not invoked by the tests. Real slide creation requires Windows and an installed PowerPoint application.

## Scope and constraints

The prototype currently supports one goal: create one slide containing a title and text derived from a local text file. The goal is composed from two catalog operations: extract structured content from the source file, then create the PowerPoint slide using the verified extraction result.

No language model is required. Deterministic behavior makes interpretation, delegation, execution, and verification observable as separate steps.

The Verification Agent validates the saved file's package structure and text content. It does not verify visual layout, rendering fidelity, or the live state of the PowerPoint window.

The prototype does not include dynamic agent discovery, autonomous task negotiation, shared memory, learning, general-purpose planning, or execution across multiple computers.

## Guiding principle

Keep the coordinator and specialized agents sufficiently independent that agents can later be replaced, extended, or combined without redesigning the entire experiment. Use formal messages for execution and independently observable evidence for verification.


## Local filesystem information resolution

The interaction application can search for files under explicitly configured directories. Set `FILESYSTEM_ALLOWED_ROOTS` before starting `run_http_server.py`; in Windows, separate multiple roots with semicolons. An empty setting disables filesystem search. The initial goal uses this read-only capability to locate a `.txt` source file. See [filesystem resolution](docs/filesystem-resolution.md) for filters, limits, and current boundaries.

## Request interpretation

The supported request interpretation rules and current limitations are documented in [Request Interpreter](docs/request-interpreter.md).

## Interaction testbench

A standalone Tkinter client is available to exercise the local interaction HTTP API
without involving GhostLLM:

```powershell
python run_interaction_testbench.py
```

Start `run_http_server.py` first. Enter the server URL and the Bearer token printed
by the server, then connect to create a session. The testbench can submit requests,
answer parameter questions, inspect the interpreted operation and resolution
evidence, approve or reject plans, start or cancel executions, and answer pending
consent requests.

The testbench is an HTTP client only. It does not call coordinator services or
specialized agents directly. Execution status and results are refreshed on demand.
The execution view includes operation outputs, evidence, independent verification
results, and recorded events. Parameter provenance is shown only when supported by
the explicit interpretation or resolution evidence exposed by the API; otherwise
it is marked as undetermined.

The testbench uses Python's standard library and Tkinter; it adds no third-party
runtime dependency.
