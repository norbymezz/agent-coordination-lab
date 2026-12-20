"""Tests for the immutable explicit execution context."""

import unittest
from dataclasses import FrozenInstanceError

from coordinator.execution_context import ExecutionContext, build_execution_context


class ExecutionContextTests(unittest.TestCase):
    def test_defaults_to_six_independent_empty_scopes(self):
        context = ExecutionContext()
        for name in (
            "actor", "resources", "application", "environment",
            "observations", "evidence_sources", "operation_results",
        ):
            with self.subTest(scope=name):
                self.assertEqual(dict(getattr(context, name)), {})

    def test_factory_copies_and_recursively_freezes_all_scopes(self):
        actor = {"identity": {"roles": ["operator"]}}
        observations = {"desktop": {"windows": [1, 2]}}
        context = build_execution_context(actor=actor, observations=observations)
        actor["identity"]["roles"].append("admin")
        observations["desktop"]["windows"].append(3)
        self.assertEqual(context.actor["identity"]["roles"], ("operator",))
        self.assertEqual(context.observations["desktop"]["windows"], (1, 2))
        with self.assertRaises(TypeError):
            context.actor["identity"]["new"] = True

    def test_verified_operation_result_returns_new_immutable_context(self):
        original = ExecutionContext()
        updated = original.with_operation_result(
            "read-source", {"content": "hello", "metadata": {"lines": [1, 2]}},
        )
        self.assertEqual(dict(original.operation_results), {})
        self.assertEqual(
            updated.operation_results["read-source"]["content"], "hello",
        )
        self.assertEqual(
            updated.operation_results["read-source"]["metadata"]["lines"],
            (1, 2),
        )
        with self.assertRaises(TypeError):
            updated.operation_results["read-source"]["content"] = "changed"

    def test_rejects_invalid_operation_result_entries(self):
        with self.assertRaises(TypeError):
            ExecutionContext(operation_results={"read-source": "not-a-mapping"})

    def test_dataclass_is_frozen(self):
        context = ExecutionContext()
        with self.assertRaises(FrozenInstanceError):
            context.environment = {}  # type: ignore[misc]

    def test_rejects_non_mapping_scope(self):
        with self.assertRaises(TypeError):
            ExecutionContext(actor=[])  # type: ignore[arg-type]

    def test_rejects_unsupported_or_cyclic_values(self):
        with self.assertRaises(TypeError):
            ExecutionContext(resources={"handle": object()})
        cyclic = {}
        cyclic["self"] = cyclic
        with self.assertRaises(ValueError):
            ExecutionContext(application=cyclic)


if __name__ == "__main__":
    unittest.main()
