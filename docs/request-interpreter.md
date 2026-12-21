@'
# Request Interpreter

## Purpose

`RequestInterpreter` deterministically identifies the initial supported
PowerPoint-from-text goal and extracts the parameters required by its
catalog resolution.

It is not a general-purpose natural-language understanding component.
It does not use an LLM.

## Supported goal

The initial supported goal is:

`create_powerpoint_from_text_file`

The request must identify:
- creation of a PowerPoint slide;
- a text-file source.

The interpreter extracts explicitly supplied `input_path` and
`output_path` parameters.

## Output path extraction

Besides the explicit `output_path="..."` form, the interpreter accepts
a Windows drive path ending in `.pptx` when it appears in a supported
save instruction.

Recognized save verbs include:
- `guarda`
- `guardar`
- `guardá`
- `guarde`
- `guardes`

It also accepts a destination introduced by `archivo de salida` or
`ruta de salida`.

When multiple matching destinations occur in the accumulated request
and responses, the last matching path is selected. This allows a user
to correct a previously supplied destination.

The natural-language path extraction currently targets Windows drive
paths and `.pptx` destinations. It is not a general path parser.

## Corrections and negation

A correction such as:

`No, no, me equivoqué. Quiero que guardes el archivo en D:/salida/ventas.pptx`

must not be interpreted as cancellation. The interpreter evaluates the
accumulated request and responses and selects the corrected destination.

Explicit cancellation terms and expressions such as `no quiero`,
`no deseo`, or `no necesito` remain rejection signals.

This distinction is intentionally narrow. It does not attempt to infer
arbitrary conversational intent.

## Parameter resolution

The interpreter does not invent missing parameter values.

For the initial PowerPoint goal:
- `input_path` must be supplied explicitly or resolved by the configured
  information-resolution mechanism.
- `output_path` must be supplied by the user.

If a required parameter remains unresolved, the interaction service
must request it before presenting a plan for approval.

Filesystem discovery of an input text file is a separate capability
documented in [Filesystem resolution](filesystem-resolution.md).

## Verification

The interpreter behavior is covered by:
- `tests/test_request_interpreter.py`
- `tests/test_interaction_service.py`

The local full test suite passed with 655 tests after the output-path
correction.

This records the verified local behavior; it does not claim that the
complete voice interaction through GhostLLM has been verified.
'@ | Set-Content -Encoding UTF8 docs/request-interpreter.md

Add-Content -Encoding UTF8 README.md "`r`n## Request interpretation`r`n`r`nThe supported request interpretation rules and current limitations are documented in [Request Interpreter](docs/request-interpreter.md)."