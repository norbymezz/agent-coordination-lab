# Agent Coordination Lab

A minimal experimental platform for coordinating independent agents that interact with real desktop applications.

## Purpose

Explore how a coordinator delegates work to independent agents, combines their results, and verifies an operation performed in a desktop application.

The first experiment creates one PowerPoint slide from a local text file.

## Architecture

- **Coordinator:** receives the user's request, calls the agents, records execution events, and verifies the output file.
- **Content Agent:** extracts a title, the first prose paragraph, and explicitly marked list items from a UTF-8 text file.
- **PowerPoint Agent:** validates structured slide content, creates one slide through PowerPoint COM, saves a `.pptx`, and returns execution evidence.

The three components run as independent processes and communicate through local HTTP using JSON. The agents contain their specialized logic; the coordinator orchestrates but does not perform those tasks itself.

## Current implementation status

- **Content Agent:** implemented in CLI and HTTP server modes. Its extraction behavior is deterministic and does not summarize or rewrite text semantically.
- **PowerPoint Agent:** implemented in CLI and HTTP server modes. PowerPoint COM execution has been verified locally with Microsoft PowerPoint 2013: it created and saved a slide, and opened the resulting presentation. Existing output files are never overwritten; choose a new output path for each run.
- **Coordinator:** implemented. It checks agent health, delegates extraction, passes the structured result to PowerPoint, verifies that the output file exists and is non-empty, and records events and durations in `logs/coordinator.jsonl`.
- **Inter-process communication:** implemented with the Python standard library HTTP server and JSON requests. Services bind to `127.0.0.1` by default.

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

**Terminal 3 — Coordinator:**

```powershell
python -m coordinator.main examples/informe.txt --output output/resultado-coordinado.pptx
```

The coordinator executes the complete flow. On success, it prints a JSON report and PowerPoint opens the generated presentation. The coordinator also appends structured events to `logs/coordinator.jsonl`.

Optional coordinator arguments:

- `--content-agent-url` — Content Agent base URL (default `http://127.0.0.1:8765`).
- `--powerpoint-agent-url` — PowerPoint Agent base URL (default `http://127.0.0.1:8766`).
- `--timeout` — HTTP timeout in seconds (default `120`).
- `--log` — execution log path (default `logs/coordinator.jsonl`).

Stop each server with `Ctrl+C` in its terminal.

## Run agents individually

The original command-line modes remain available.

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

The prototype currently supports one operation: create one slide containing a title and text derived from a local text file.

No language model is required. Deterministic behavior makes delegation, communication, execution, and verification observable as separate steps.

The prototype does not include dynamic agent discovery, autonomous task negotiation, shared memory, learning, general-purpose planning, or execution across multiple computers.

## Guiding principle

Keep the coordinator and specialized agents sufficiently independent that agents can later be replaced, extended, or combined without redesigning the entire experiment. Implementation details may evolve as the experiment provides evidence.
