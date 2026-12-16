"""Tests for per-execution context construction."""

from __future__ import annotations

import unittest

from coordinator.application import CoordinatorApplicationConfig
from coordinator.context_factory import ContextFactory
from coordinator.execution_context import ExecutionContext
from coordinator.runtime_context import RuntimeContext


class ContextFactoryTests(unittest.TestCase):

    def setUp(self):
        self.config = CoordinatorApplicationConfig(
            content_agent_url="http://localhost:8765",
            powerpoint_agent_url="http://localhost:8766",
            verification_agent_url="http://localhost:8767",
        )
        self.factory = ContextFactory(self.config)

    def test_builds_execution_context_with_empty_environment(self):
        context = self.factory.build_execution_context()

        self.assertIsInstance(context, ExecutionContext)
        self.assertEqual(dict(context.environment), {})

    def test_builds_runtime_context_with_expected_configuration(self):
        context = self.factory.build_runtime_context()

        self.assertIsInstance(context, RuntimeContext)
        self.assertEqual(dict(context.environment), {})

        configuration = context.implementation_config[
            "fixed_http_agent_workflow"
        ]

        self.assertEqual(
            configuration["content_agent_url"],
            "http://localhost:8765",
        )
        self.assertEqual(
            configuration["powerpoint_agent_url"],
            "http://localhost:8766",
        )

        self.assertNotIn(
            "verification_agent_url",
            configuration,
        )

    def test_contexts_have_equivalent_independent_environments(self):
        execution_context = self.factory.build_execution_context()
        runtime_context = self.factory.build_runtime_context()

        self.assertEqual(
            dict(execution_context.environment),
            dict(runtime_context.environment),
        )

    def test_each_call_builds_a_new_context(self):
        first = self.factory.build_execution_context()
        second = self.factory.build_execution_context()

        self.assertIsNot(first, second)

    def test_invalid_config_is_rejected(self):
        with self.assertRaises(TypeError):
            ContextFactory(None)


if __name__ == "__main__":
    unittest.main()
