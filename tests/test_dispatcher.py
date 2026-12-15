"""Tests for deterministic implementation selection and invocation."""

import unittest
from dataclasses import replace

from coordinator.availability import AvailabilityResult, CandidateAvailability
from coordinator.catalog import get_operation_definition
from coordinator.dispatcher import Dispatcher
from coordinator.implementations.registry import (
    ConfigFieldDefinition,
    ImplementationDefinition,
    Registry,
)
from coordinator.invocation import InvocationResponse
from coordinator.runtime_context import build_runtime_context


class DispatcherTests(unittest.TestCase):
    def setUp(self):
        self.operation = get_operation_definition("create_slide_from_text")
        self.assertIsNotNone(self.operation)
        self.context = build_runtime_context({}, {})

    def _operation(self, identifiers):
        reference_type = type(self.operation.implementations[0])
        return replace(
            self.operation,
            implementations=[reference_type(identifier) for identifier in identifiers],
        )

    def _availability(self, operation, statuses):
        candidates = tuple(
            CandidateAvailability(identifier, status)
            for identifier, status in sorted(statuses.items())
        )
        available = any(item.status == "available" for item in candidates)
        status = "available" if available else (
            "unavailable" if candidates and all(
                item.status == "unavailable" for item in candidates
            ) else "unknown"
        )
        return AvailabilityResult("plan-op", operation.operation_id, status, candidates)

    def test_selects_highest_priority_available_candidate_only(self):
        calls = []

        def invoker(name):
            def invoke(request, timeout):
                calls.append((name, request, timeout))
                return InvocationResponse("succeeded", data={"selected": name})
            return invoke

        operation = self._operation(["low", "high", "unknown"])
        registry = Registry([
            ImplementationDefinition("low", 1, invoker("low")),
            ImplementationDefinition("high", 20, invoker("high")),
            ImplementationDefinition("unknown", 100, invoker("unknown")),
        ])
        availability = self._availability(
            operation, {"low": "available", "high": "available", "unknown": "unknown"}
        )
        result = Dispatcher().dispatch(
            operation, "plan-op", availability, {"input_path": "a.txt"},
            self.context, registry, 10,
        )
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.implementation_id, "high")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "high")
        self.assertEqual(calls[0][1].plan_operation_id, "plan-op")
        self.assertEqual(calls[0][1].parameters["input_path"], "a.txt")

    def test_priority_tie_uses_lexicographically_smallest_identifier(self):
        calls = []

        def invoker(name):
            def invoke(*_):
                calls.append(name)
                return InvocationResponse("succeeded")
            return invoke

        operation = self._operation(["zeta", "alpha"])
        registry = Registry([
            ImplementationDefinition("zeta", 5, invoker("zeta")),
            ImplementationDefinition("alpha", 5, invoker("alpha")),
        ])
        result = Dispatcher().dispatch(
            operation, "plan-op",
            self._availability(operation, {"zeta": "available", "alpha": "available"}),
            {}, self.context, registry, 5,
        )
        self.assertEqual(result.implementation_id, "alpha")
        self.assertEqual(calls, ["alpha"])

    def test_no_available_candidate_does_not_invoke(self):
        calls = []
        operation = self._operation(["candidate"])
        registry = Registry([
            ImplementationDefinition("candidate", 1, lambda *_: calls.append(True))
        ])
        result = Dispatcher().dispatch(
            operation, "plan-op",
            self._availability(operation, {"candidate": "unknown"}),
            {}, self.context, registry, 5,
        )
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.reason, "availability_unknown")
        self.assertIsNone(result.implementation_id)
        self.assertIsNone(result.response)
        self.assertEqual(calls, [])

    def test_rejects_availability_for_another_operation_occurrence(self):
        operation = self._operation(["candidate"])
        availability = self._availability(operation, {"candidate": "available"})
        with self.assertRaisesRegex(ValueError, "another plan operation"):
            Dispatcher().dispatch(
                operation, "other", availability, {}, self.context,
                Registry([ImplementationDefinition("candidate", 1, lambda *_: InvocationResponse("succeeded"))]),
                5,
            )

    def test_rejects_candidate_set_mismatch(self):
        operation = self._operation(["candidate"])
        availability = self._availability(operation, {"other": "available"})
        with self.assertRaisesRegex(ValueError, "exact candidates"):
            Dispatcher().dispatch(
                operation, "plan-op", availability, {}, self.context,
                Registry([ImplementationDefinition("candidate", 1, lambda *_: InvocationResponse("succeeded"))]),
                5,
            )

    def test_invoker_exception_becomes_indeterminate_without_raw_message(self):
        operation = self._operation(["candidate"])

        def broken(*_):
            raise RuntimeError("secret response body")

        registry = Registry([ImplementationDefinition("candidate", 1, broken)])
        result = Dispatcher().dispatch(
            operation, "plan-op",
            self._availability(operation, {"candidate": "available"}),
            {}, self.context, registry, 5,
        )
        self.assertEqual(result.status, "indeterminate")
        self.assertEqual(result.response.error["code"], "invocation_error")
        self.assertEqual(result.response.error["exception_type"], "RuntimeError")
        self.assertNotIn("secret response body", repr(result))

    def test_sensitive_configuration_is_redacted_from_invocation_response(self):
        secret = "private-token"
        operation = self._operation(["candidate"])
        definition = ImplementationDefinition(
            "candidate", 1,
            lambda *_: InvocationResponse(
                "failed", data={"message": f"rejected {secret}"},
                error={"detail": secret},
            ),
            {"token": ConfigFieldDefinition("string", required=True, sensitive=True)},
        )
        context = build_runtime_context({}, {"candidate": {"token": secret}})
        result = Dispatcher().dispatch(
            operation, "plan-op",
            self._availability(operation, {"candidate": "available"}),
            {}, context, Registry([definition]), 5,
        )
        self.assertEqual(result.response.data["message"], "rejected [REDACTED]")
        self.assertEqual(result.response.error["detail"], "[REDACTED]")

    def test_invalid_configuration_prevents_invocation(self):
        calls = []
        operation = self._operation(["candidate"])
        definition = ImplementationDefinition(
            "candidate", 1, lambda *_: calls.append(True),
            {"endpoint": ConfigFieldDefinition("string", required=True)},
        )
        context = build_runtime_context({}, {"candidate": {"endpoint": "ok", "extra": "x"}})
        result = Dispatcher().dispatch(
            operation, "plan-op",
            self._availability(operation, {"candidate": "available"}),
            {}, context, Registry([definition]), 5,
        )
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.reason, "implementation_config_invalid")
        self.assertEqual(calls, [])

    def test_rejects_non_positive_timeout(self):
        operation = self._operation(["candidate"])
        with self.assertRaises(ValueError):
            Dispatcher().dispatch(
                operation, "plan-op",
                self._availability(operation, {"candidate": "available"}),
                {}, self.context,
                Registry([ImplementationDefinition("candidate", 1, lambda *_: InvocationResponse("succeeded"))]),
                0,
            )


    def test_invocation_start_callback_runs_after_selection_and_before_invoker(self):
        operation = self._operation(["candidate"])
        calls = []

        def invoker(request, timeout):
            calls.append("invoker")
            return InvocationResponse("succeeded")

        result = Dispatcher().dispatch(
            operation, "plan-op",
            self._availability(operation, {"candidate": "available"}),
            {}, self.context,
            Registry([ImplementationDefinition("candidate", 1, invoker)]),
            5,
            on_invocation_started=lambda: calls.append("started"),
        )

        self.assertEqual(result.status, "succeeded")
        self.assertEqual(calls, ["started", "invoker"])

    def test_invocation_start_callback_is_not_called_when_configuration_blocks_dispatch(self):
        operation = self._operation(["candidate"])
        calls = []
        definition = ImplementationDefinition(
            "candidate", 1,
            lambda *_: InvocationResponse("succeeded"),
            {"endpoint": ConfigFieldDefinition("string", required=True)},
        )

        result = Dispatcher().dispatch(
            operation, "plan-op",
            self._availability(operation, {"candidate": "available"}),
            {}, self.context, Registry([definition]), 5,
            on_invocation_started=lambda: calls.append("started"),
        )

        self.assertEqual(result.status, "failed")
        self.assertIsNone(result.response)
        self.assertEqual(calls, [])

if __name__ == "__main__":
    unittest.main()
