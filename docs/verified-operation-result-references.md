# Verified operation result references

Plans may pass a field produced by an earlier operation to a later operation
using a top-level parameter value of the form:

```json
{
  "content": {
    "$ref": "read-source.content"
  }
}
```

The reference identifies a plan-operation instance id followed by a field
declared in that operation's catalog `result_schema`. The source operation
must occur earlier in the same linear plan. The declared source field type
must match the destination parameter type; an integer result may be used
where a number is expected.

## Initial composed workflow: text file to PowerPoint

The deterministic request interpreter identifies the initial goal as
`create_powerpoint_from_text_file`. The catalog resolver expands that goal
into the following two-operation plan:

1. `extract_slide_content` receives `input_path`, invokes the Content Agent,
   and returns the structured `content` object (title, summary, and key points).
2. `create_slide_from_text` receives that object through
   `{"$ref": "read-source.content"}` plus an `output_path`, and invokes only
   the PowerPoint Agent. It does not reopen or reread the source text file.

Example plan:

```json
{
  "plan_id": "text-to-powerpoint",
  "operations": [
    {
      "id": "read-source",
      "operation": "extract_slide_content",
      "parameters": {
        "input_path": "artifacts/source.txt"
      }
    },
    {
      "id": "create-slide",
      "operation": "create_slide_from_text",
      "parameters": {
        "content": {"$ref": "read-source.content"},
        "output_path": "artifacts/result.pptx"
      }
    }
  ]
}
```

The extraction operation's verification checks the returned content schema
before publishing it for downstream use. This is a structural check; it does
not independently establish semantic fidelity to the source text. The slide
creation operation is verified separately against the saved PowerPoint
artifact by the Verification Agent.

References are validated statically with the plan. The initial implementation
does not support nested references, expressions, transformations, or
references to arbitrary internal invocation data.

At runtime, the Executor resolves each operation's parameters immediately
before authorization and precondition evaluation. The resolved values are
then used consistently for authorization, preconditions, invocation, and
verification.

Each execution starts with its own immutable `ExecutionContext`; its
`operation_results` scope must be empty at Executor entry, preventing data
from another execution from satisfying a reference. After an operation has
completed successfully and its verification status is `verified`, the
Executor creates a new context containing only the fields declared in that
operation's result schema. The next operation receives that new context.
Failed, indeterminate, or unverified outputs are not published for reference
resolution. If a reference cannot be resolved at runtime (for example,
because its source operation failed), execution stops with
`execution_failed`; static plan validation has already completed at that
point.

The complete invocation result remains available in the `ExecutionRecord`
for verification and audit. The context's `operation_results` scope is the
separate, restricted data-transfer interface; it is not an execution log or
resource lifecycle manager.
