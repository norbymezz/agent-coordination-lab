"""Tests for the fixed HTTP workflow availability probe and registration."""

import unittest

from coordinator.availability import ProbeResult
from coordinator.implementations.fixed_http_agent_workflow import (
    FixedHttpAgentWorkflowAvailabilityProbe,
    build_fixed_http_agent_workflow_definition,
)
from coordinator.runtime_context import build_runtime_context_view


class FakeHealthAdapter:
    def __init__(self, responses=None, errors=None):
        self.responses = responses or {}
        self.errors = errors or {}
        self.calls = []

    def get_json(self, base_url, endpoint, timeout_seconds):
        self.calls.append((base_url, endpoint, timeout_seconds))
        if base_url in self.errors:
            raise self.errors[base_url]
        return self.responses[base_url]


class FixedWorkflowAvailabilityProbeTests(unittest.TestCase):
    def _view(self):
        from coordinator.runtime_context import build_runtime_context

        context = build_runtime_context(
            {},
            {
                "fixed_http_agent_workflow": {
                    "content_agent_url": "http://content",
                    "powerpoint_agent_url": "http://powerpoint",
                }
            },
        )
        from coordinator.runtime_context import build_runtime_context_view

        return build_runtime_context_view(
            context,
            "fixed_http_agent_workflow",
            context.implementation_config["fixed_http_agent_workflow"],
        )

    def test_requires_both_content_and_powerpoint_agents(self):
        adapter = FakeHealthAdapter({
            "http://content": {"status": "ok"},
            "http://powerpoint": {"status": "ok"},
        })
        result = FixedHttpAgentWorkflowAvailabilityProbe(adapter)(self._view(), 5)
        self.assertEqual(result.status, "available")
        self.assertEqual(result.evidence, (
            "content_agent:healthy",
            "powerpoint_agent:healthy",
        ))
        self.assertEqual([call[1] for call in adapter.calls], ["/health", "/health"])

    def test_verification_agent_is_not_probed(self):
        adapter = FakeHealthAdapter({
            "http://content": {"status": "ok"},
            "http://powerpoint": {"status": "ok"},
        })
        FixedHttpAgentWorkflowAvailabilityProbe(adapter)(self._view(), 5)
        self.assertEqual(len(adapter.calls), 2)
        self.assertNotIn("verification", repr(adapter.calls))

    def test_explicit_unhealthy_response_makes_probe_unavailable(self):
        adapter = FakeHealthAdapter({
            "http://content": {"status": "ok"},
            "http://powerpoint": {"status": "error"},
        })
        result = FixedHttpAgentWorkflowAvailabilityProbe(adapter)(self._view(), 5)
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.reason, "required_agent_unhealthy")

    def test_transport_error_is_unknown(self):
        adapter = FakeHealthAdapter(
            {"http://powerpoint": {"status": "ok"}},
            {"http://content": OSError("private transport detail")},
        )
        result = FixedHttpAgentWorkflowAvailabilityProbe(adapter)(self._view(), 5)
        self.assertEqual(result.status, "unknown")
        self.assertNotIn("private transport detail", repr(result))

    def test_invalid_health_response_is_unknown(self):
        adapter = FakeHealthAdapter({
            "http://content": {"unexpected": "shape"},
            "http://powerpoint": {"status": "ok"},
        })
        result = FixedHttpAgentWorkflowAvailabilityProbe(adapter)(self._view(), 5)
        self.assertEqual(result.status, "unknown")

    def test_factory_registers_probe_and_invoker_with_required_urls(self):
        definition = build_fixed_http_agent_workflow_definition(priority=7)
        self.assertEqual(definition.implementation_id, "fixed_http_agent_workflow")
        self.assertEqual(definition.priority, 7)
        self.assertTrue(callable(definition.invoker))
        self.assertTrue(callable(definition.availability_probe))
        self.assertTrue(definition.configuration["content_agent_url"].required)
        self.assertTrue(definition.configuration["powerpoint_agent_url"].required)
        self.assertNotIn("verification_agent_url", definition.configuration)


if __name__ == "__main__":
    unittest.main()
