# Verified operation result references

Plans may pass a field produced by an earlier operation to a later operation
using a top-level parameter value of the form:

```json
{
  "input_path": {
    "$ref": "prepare-source.output_path"
  }
}
```

The reference identifies a plan-operation instance id followed by a field
declared in that operation's catalog `result_schema`. The source operation
must occur earlier in the same linear plan. The declared source field type
must match the destination parameter type; an integer result may be used
where a number is expected.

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
completed successfully and its verification status is
`verified`, the Executor creates a new context containing only the fields
declared in that operation's result schema. The next operation receives that
new context. Failed, indeterminate, or unverified outputs are not published
for reference resolution. If a reference cannot be resolved at runtime (for
example, because its source operation failed), execution stops with
`execution_failed`; static plan validation has already completed at that
point.

The complete invocation result remains available in the `ExecutionRecord`
for verification and audit. The context's `operation_results` scope is the
separate, restricted data-transfer interface; it is not an execution log or
resource lifecycle manager.
