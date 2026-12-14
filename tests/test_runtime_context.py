"""Tests for immutable per-execution runtime context."""

import unittest
from dataclasses import FrozenInstanceError

from coordinator.runtime_context import (
    RuntimeContextView,
    build_runtime_context,
    build_runtime_context_view,
)


class RuntimeContextTests(unittest.TestCase):
    def test_factory_copies_and_recursively_freezes_input(self):
        environment = {"nested": {"items": [1, {"value": "original"}]}}
        configs = {"agent-a": {"endpoint": "http://localhost"}}
        context = build_runtime_context(environment, configs)
        environment["nested"]["items"][1]["value"] = "changed"
        configs["agent-a"]["endpoint"] = "changed"

        self.assertEqual(context.environment["nested"]["items"][1]["value"], "original")
        self.assertEqual(context.implementation_config["agent-a"]["endpoint"], "http://localhost")
        self.assertIsInstance(context.environment["nested"]["items"], tuple)
        with self.assertRaises(TypeError):
            context.environment["nested"]["new"] = True

    def test_context_and_view_dataclasses_are_frozen(self):
        context = build_runtime_context({}, {})
        view = RuntimeContextView({}, {})
        with self.assertRaises(FrozenInstanceError):
            context.environment = {}  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            view.environment = {}  # type: ignore[misc]
        with self.assertRaises(TypeError):
            view.environment["nested"] = True

    def test_rejects_non_mapping_roots_and_configuration_values(self):
        with self.assertRaises(TypeError):
            build_runtime_context([], {})  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            build_runtime_context({}, {"agent": []})  # type: ignore[dict-item]

    def test_rejects_non_string_mapping_keys(self):
        with self.assertRaises(TypeError):
            build_runtime_context({1: "value"}, {})  # type: ignore[dict-item]

    def test_rejects_non_finite_floats_and_unsupported_values(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                build_runtime_context({"value": value}, {})
        with self.assertRaises(TypeError):
            build_runtime_context({"value": object()}, {})
        with self.assertRaises(TypeError):
            build_runtime_context({"values": {object()}}, {})

    def test_rejects_cyclic_mappings_and_sequences(self):
        cyclic_mapping = {}
        cyclic_mapping["self"] = cyclic_mapping
        cyclic_sequence = []
        cyclic_sequence.append(cyclic_sequence)
        for value in (cyclic_mapping, cyclic_sequence):
            with self.subTest(value_type=type(value)), self.assertRaises(ValueError):
                build_runtime_context({"value": value}, {})

    def test_freezes_sets(self):
        context = build_runtime_context({"values": {1, 2}}, {})
        self.assertEqual(context.environment["values"], frozenset({1, 2}))

    def test_rejects_invalid_implementation_identifiers(self):
        for identifier in ("", " agent", "agent "):
            with self.subTest(identifier=identifier), self.assertRaises(ValueError):
                build_runtime_context({}, {identifier: {}})

    def test_view_exposes_only_selected_implementation_configuration(self):
        context = build_runtime_context(
            {"platform": "windows"},
            {"agent-a": {"token": "a"}, "agent-b": {"token": "b"}},
        )
        view = build_runtime_context_view(context, "agent-a")

        self.assertIsInstance(view, RuntimeContextView)
        self.assertIs(view.environment, context.environment)
        self.assertIs(view.implementation_config, context.implementation_config["agent-a"])
        self.assertEqual(dict(view.implementation_config), {"token": "a"})
        self.assertNotIn("agent-b", view.implementation_config)

    def test_view_freezes_normalized_configuration_without_exposing_others(self):
        context = build_runtime_context(
            {"platform": "windows"},
            {"agent-a": {"token": "raw"}, "agent-b": {"token": "other"}},
        )
        normalized = {"token": "normalized"}
        view = build_runtime_context_view(context, "agent-a", normalized)
        normalized["token"] = "mutated"

        self.assertEqual(view.implementation_config["token"], "normalized")
        self.assertIs(view.environment, context.environment)
        with self.assertRaises(TypeError):
            view.implementation_config["token"] = "changed"


if __name__ == "__main__":
    unittest.main()
