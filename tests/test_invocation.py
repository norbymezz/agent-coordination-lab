"""Tests for immutable invocation request and response contracts."""

import unittest
from dataclasses import FrozenInstanceError

from coordinator.invocation import InvocationRequest, InvocationResponse


class InvocationRequestTests(unittest.TestCase):
    def test_request_copies_and_recursively_freezes_inputs(self):
        parameters = {"nested": {"items": ["original"]}}
        configuration = {"endpoint": "http://127.0.0.1:8765"}
        request = InvocationRequest("operation", "step-1", parameters, configuration)
        parameters["nested"]["items"][0] = "changed"
        configuration["endpoint"] = "changed"

        self.assertEqual(request.parameters["nested"]["items"], ("original",))
        self.assertEqual(
            request.implementation_config["endpoint"], "http://127.0.0.1:8765"
        )
        with self.assertRaises(TypeError):
            request.parameters["nested"]["new"] = True

    def test_request_is_frozen_and_validates_identifiers(self):
        request = InvocationRequest("operation", "step-1", {}, {})
        with self.assertRaises(FrozenInstanceError):
            request.operation_id = "other"  # type: ignore[misc]
        for value in ("", " operation", "operation "):
            with self.subTest(value=value), self.assertRaises(ValueError):
                InvocationRequest(value, "step-1", {}, {})

    def test_request_requires_mapping_inputs(self):
        with self.assertRaises(TypeError):
            InvocationRequest("operation", "step-1", [], {})  # type: ignore[arg-type]


class InvocationResponseTests(unittest.TestCase):
    def test_response_freezes_data_error_and_evidence(self):
        data = {"items": [1, {"value": "original"}]}
        error = {"code": "failure", "details": {"field": "endpoint"}}
        response = InvocationResponse("failed", data, ["stage"], error)
        data["items"][1]["value"] = "changed"
        error["details"]["field"] = "changed"

        self.assertEqual(response.data["items"][1]["value"], "original")
        self.assertEqual(response.error["details"]["field"], "endpoint")
        self.assertEqual(response.evidence, ("stage",))
        with self.assertRaises(TypeError):
            response.data["new"] = True

    def test_response_rejects_invalid_status_and_success_error(self):
        with self.assertRaises(ValueError):
            InvocationResponse("unknown")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            InvocationResponse("succeeded", error={"code": "failure"})

    def test_response_validates_evidence_and_error(self):
        with self.assertRaises(TypeError):
            InvocationResponse("failed", evidence=["ok", 1])  # type: ignore[list-item]
        with self.assertRaises(TypeError):
            InvocationResponse("failed", error="failure")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
