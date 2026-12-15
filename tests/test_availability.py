"""Tests for operation-scoped implementation availability assessment."""

import unittest
from dataclasses import replace

from coordinator.availability import (
    Availability,
    AvailabilityResult,
    CandidateAvailability,
    ProbeResult,
)
from coordinator.catalog import get_operation_definition
from coordinator.implementations.registry import (
    ConfigFieldDefinition,
    ImplementationDefinition,
    Registry,
)
from coordinator.runtime_context import build_runtime_context, RuntimeContextView


def _invoker(*args, **kwargs):
    raise AssertionError("Availability must not invoke implementations.")


class AvailabilityTests(unittest.TestCase):
    def setUp(self):
        self.operation = get_operation_definition("create_slide_from_text")
        self.assertIsNotNone(self.operation)

    def _definition(self, implementation_id, probe=None, configuration=None):
        return ImplementationDefinition(
            implementation_id, 1, _invoker,
            configuration or {}, availability_probe=probe,
        )

    def _context(self, configurations=None):
        return build_runtime_context({}, configurations or {})

    def test_evaluates_every_candidate_in_lexical_order(self):
        calls = []
        operation = replace(
            self.operation,
            implementations=[
                type(self.operation.implementations[0])("zeta"),
                type(self.operation.implementations[0])("alpha"),
            ],
        )

        def probe(name):
            def run(view, timeout):
                calls.append((name, view, timeout))
                return ProbeResult("available", (f"{name}:healthy",))
            return run

        registry = Registry([
            self._definition("zeta", probe("zeta")),
            self._definition("alpha", probe("alpha")),
        ])
        result = Availability().assess(
            operation, "op-1", self._context(), registry, 5
        )

        self.assertEqual(calls[0][0], "alpha")
        self.assertEqual(calls[1][0], "zeta")
        self.assertEqual([item.implementation_id for item in result.candidates], ["alpha", "zeta"])
        self.assertEqual(result.status, "available")

    def test_aggregate_prefers_any_available_over_unknown_or_unavailable(self):
        operation = replace(
            self.operation,
            implementations=[
                type(self.operation.implementations[0])(name)
                for name in ("a", "b", "c")
            ],
        )
        registry = Registry([
            self._definition("a", lambda *_: ProbeResult("unknown")),
            self._definition("b", lambda *_: ProbeResult("unavailable")),
            self._definition("c", lambda *_: ProbeResult("available")),
        ])
        result = Availability().assess(operation, "op", self._context(), registry, 5)
        self.assertEqual(result.status, "available")
        self.assertEqual([item.status for item in result.candidates],
                         ["unknown", "unavailable", "available"])

    def test_all_unavailable_aggregates_to_unavailable(self):
        registry = Registry([
            self._definition("fixed_http_agent_workflow",
                             lambda *_: ProbeResult("unavailable"))
        ])
        result = Availability().assess(
            self.operation, "op", self._context(), registry, 5
        )
        self.assertEqual(result.status, "unavailable")

    def test_no_declared_candidates_is_unavailable(self):
        operation = replace(self.operation, implementations=[])
        result = Availability().assess(
            operation, "op", self._context(), Registry(), 5
        )
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.reason, "no_implementations_declared")
        self.assertEqual(result.candidates, ())

    def test_missing_registry_definition_is_unavailable(self):
        result = Availability().assess(
            self.operation, "op", self._context(), Registry(), 5
        )
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.candidates[0].reason, "implementation_not_registered")

    def test_missing_probe_is_unknown(self):
        registry = Registry([self._definition("fixed_http_agent_workflow")])
        result = Availability().assess(
            self.operation, "op", self._context(), registry, 5
        )
        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.candidates[0].reason, "availability_probe_not_declared")

    def test_missing_required_configuration_skips_probe(self):
        calls = []
        definition = self._definition(
            "fixed_http_agent_workflow",
            lambda *_: calls.append(True) or ProbeResult("available"),
            {"endpoint": ConfigFieldDefinition("string", required=True)},
        )
        result = Availability().assess(
            self.operation, "op", self._context(), Registry([definition]), 5
        )
        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.candidates[0].reason, "implementation_config_missing")
        self.assertEqual(calls, [])

    def test_invalid_configuration_skips_probe(self):
        calls = []
        definition = self._definition(
            "fixed_http_agent_workflow",
            lambda *_: calls.append(True) or ProbeResult("available"),
            {"endpoint": ConfigFieldDefinition("string", required=True)},
        )
        context = self._context({
            "fixed_http_agent_workflow": {"endpoint": "ok", "unexpected": "value"}
        })
        result = Availability().assess(
            self.operation, "op", context, Registry([definition]), 5
        )
        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.candidates[0].reason, "implementation_config_invalid")
        self.assertEqual(calls, [])

    def test_probe_receives_restricted_normalized_configuration(self):
        seen = []
        definition = self._definition(
            "fixed_http_agent_workflow",
            lambda view, timeout: seen.append((view, timeout)) or ProbeResult("available"),
            {
                "content_agent_url": ConfigFieldDefinition("string", required=True),
                "powerpoint_agent_url": ConfigFieldDefinition("string", default="http://ppt"),
            },
        )
        context = build_runtime_context(
            {"machine": "test"},
            {"fixed_http_agent_workflow": {"content_agent_url": "http://content"}},
        )
        Availability().assess(
            self.operation, "op", context, Registry([definition]), 5
        )
        view, timeout = seen[0]
        self.assertIsInstance(view, RuntimeContextView)
        self.assertEqual(dict(view.implementation_config), {
            "content_agent_url": "http://content",
            "powerpoint_agent_url": "http://ppt",
        })
        self.assertEqual(dict(view.environment), {"machine": "test"})
        self.assertGreater(timeout, 0)

    def test_probe_exception_is_unknown_and_sanitized(self):
        def broken(*_):
            raise RuntimeError("sensitive detail")

        registry = Registry([self._definition("fixed_http_agent_workflow", broken)])
        result = Availability().assess(
            self.operation, "op", self._context(), registry, 5
        )
        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.candidates[0].reason, "availability_probe_error:RuntimeError")
        self.assertNotIn("sensitive detail", result.candidates[0].reason)

    def test_sensitive_configuration_is_redacted_from_probe_diagnostics(self):
        secret = "secret-token"
        definition = self._definition(
            "fixed_http_agent_workflow",
            lambda *_: ProbeResult("unknown", (f"token={secret}",), f"failed:{secret}"),
            {"token": ConfigFieldDefinition("string", required=True, sensitive=True)},
        )
        context = self._context({"fixed_http_agent_workflow": {"token": secret}})
        result = Availability().assess(
            self.operation, "op", context, Registry([definition]), 5
        )
        candidate = result.candidates[0]
        self.assertEqual(candidate.evidence, ("token=[REDACTED]",))
        self.assertEqual(candidate.reason, "failed:[REDACTED]")

    def test_rejects_duplicate_candidate_identifiers(self):
        operation = replace(
            self.operation,
            implementations=[
                type(self.operation.implementations[0])("fixed_http_agent_workflow"),
                type(self.operation.implementations[0])("fixed_http_agent_workflow"),
            ],
        )
        with self.assertRaisesRegex(ValueError, "unique"):
            Availability().assess(
                operation, "op", self._context(), Registry(), 5
            )

    def test_result_enforces_candidate_order_and_aggregate(self):
        candidates = (
            CandidateAvailability("b", "available"),
            CandidateAvailability("a", "available"),
        )
        with self.assertRaisesRegex(ValueError, "sorted"):
            AvailabilityResult("op", "operation", "available", candidates)

    def test_rejects_non_positive_timeout(self):
        with self.assertRaises(ValueError):
            Availability().assess(
                self.operation, "op", self._context(),
                Registry([self._definition("fixed_http_agent_workflow")]), 0
            )


if __name__ == "__main__":
    unittest.main()
