# Agent Coordination Lab

A minimal experimental platform for coordinating independent agents that interact with real desktop applications.

## Purpose

Explore how a coordinator can delegate work to independent agents, combine their results, and verify an operation performed in a desktop application.

The first experiment is intentionally narrow: create one PowerPoint slide from a local text file.

## Experiment

Given an input file such as `informe.txt`, the intended flow is:

1. Receive a request to create a slide.
2. Ask the **Content Agent** to read the file and extract a title, summary, and key points.
3. Pass that structured content to the **PowerPoint Agent**.
4. Have the PowerPoint Agent create and save a slide in PowerPoint.
5. Receive execution evidence and verify the resulting slide.

## Components

- **Coordinator** — receives the request, delegates tasks, passes results between agents, and verifies the final outcome.
- **Content Agent** — reads a text file and returns structured slide content.
- **PowerPoint Agent** — validates structured slide content, creates one slide through PowerPoint COM, saves a `.pptx` file, and returns execution evidence.

The agents are intended to run independently. The coordinator does not perform their specialized tasks itself.

## Current implementation status

- **Content Agent:** implemented as a deterministic command-line process. It takes the first non-empty line as the title, the first prose paragraph as the summary, and explicitly marked list items as key points. It emits JSON. Local verification completed: 4 unit tests passed.
- **PowerPoint Agent:** implemented as an independent command-line process. It accepts a JSON file containing `title`, `summary`, and `key_points`; validates the payload; creates one slide using PowerPoint COM; saves the presentation; and emits JSON evidence including the output path, slide index, title, and inserted body text. Its unit tests cover validation and text construction. Real COM execution remains pending local verification.
- **Coordinator:** entry-point placeholder; not implemented yet.
- **Inter-process communication:** not implemented yet.

The Content Agent does not perform semantic summarization or rewrite text. It extracts existing document structure so that the first coordination experiment can be tested without an LLM.

## Requirements

- Python 3.10 or newer.
- Windows.
- Microsoft PowerPoint installed.
- Dependencies from `requirements.txt` (`pywin32`).

Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

## Run the Content Agent

From the repository root:

```powershell
python -m agents.content_agent.main examples/informe.txt
```

To save its JSON output for the next agent:

```powershell
python -m agents.content_agent.main examples/informe.txt > logs/slide-content.json
```

## Run the PowerPoint Agent

Pass the JSON file generated in the previous step and choose the destination presentation:

```powershell
python -m agents.powerpoint_agent.main logs/slide-content.json --output output/resultado.pptx
```

On success, the agent prints a JSON result and leaves the newly created presentation open in PowerPoint. It starts a separate PowerPoint instance; it does not attach to or close presentations already open in the user's session.

## Run unit tests

```powershell
python -m unittest discover -s tests -v
```

The PowerPoint unit tests do not require PowerPoint because they test input validation and slide-body construction. Actual slide creation requires Windows and an installed PowerPoint application.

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
