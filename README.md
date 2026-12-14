# Agent Coordination Lab

A minimal experimental platform for coordinating independent agents that interact with real desktop applications.

## Purpose

Explore how a coordinator can delegate work to independent agents, combine their results, and verify an operation performed in a desktop application.

The first experiment is intentionally narrow: create one PowerPoint slide from a local text file.

## Experiment

Given an input file such as `informe.txt`, the system will:

1. Receive a request to create a slide.
2. Ask the **Content Agent** to read the file and extract a title, summary, and key points.
3. Pass that structured content to the **PowerPoint Agent**.
4. Have the PowerPoint Agent create a slide in PowerPoint.
5. Receive execution evidence and verify the resulting slide.

## Components

- **Coordinator** — receives the request, delegates tasks, passes results between agents, and verifies the final outcome.
- **Content Agent** — reads a text file and returns structured slide content.
- **PowerPoint Agent** — creates a slide from that content and reports the result.

The agents are intended to run independently. The coordinator does not perform their specialized tasks itself.

## Current implementation status

- **Content Agent:** implemented as a deterministic command-line process. It takes the first non-empty line as the title, the first prose paragraph as the summary, and explicitly marked list items as key points. It emits JSON.
- **PowerPoint Agent:** entry-point placeholder; not implemented yet.
- **Coordinator:** entry-point placeholder; not implemented yet.
- **Inter-process communication:** not implemented yet.

The Content Agent does not perform semantic summarization or rewrite text. It extracts existing document structure so that the first coordination experiment can be tested without an LLM.

### Run the Content Agent

From the repository root:

```powershell
python -m agents.content_agent.main examples/informe.txt
```

### Run its tests

```powershell
python -m unittest discover -s tests -v
```

## Initial technical approach

The initial prototype is planned around:

- Python for the processes and agent logic.
- Local HTTP communication between processes.
- JSON messages for requests and responses.
- PowerPoint COM automation through `pywin32`.

No language model is required for this first experiment. Deterministic behavior will make it easier to inspect delegation, communication, execution, and verification separately.

## Initial scope

The first version will support one operation: create a single slide containing a title and text derived from a local text file.

It will record requests, responses, errors, and execution times so that the coordination flow can be inspected.

The prototype will not initially include dynamic agent discovery, autonomous task negotiation, shared memory, learning, general-purpose planning, or execution across multiple computers.

## Guiding principle

Keep the coordinator and specialized agents sufficiently independent that agents can later be replaced, extended, or combined without redesigning the entire experiment.

Implementation details may evolve as the experiment provides evidence.
