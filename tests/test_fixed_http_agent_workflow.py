"""Tests for the first HTTP-backed operation invoker."""

import unittest
from unittest.mock import Mock, patch

from coordinator.implementations.fixed_http_agent_workflow import (
    FixedHttpAgentWorkflowInvoker,
)
from coordinator.invocation import InvocationRequest


class FixedHttpAgentWorkflowInvokerTests(unittest.TestCase):
    def setUp(self):
        self.adapter = Mock()
        self.adapter.extract_content.return_value = {
            "title": "Title",
            "summary": "Summary",
            "key_points": ["Point"],
        }
        self.adapter.create_slide.return_value = {
            "status": "success",
            "output_path": "C:/output/result.pptx",
        }
        self.invoker = FixedHttpAgentWorkflowInvoker(self.adapter)
        self.request = InvocationRequest(
            operation_id="create_slide_from_text",
            plan_operation_id="step-1",
            parameters={
                "input_path": "input.txt",
                "output_path": "output/result.pptx",
            },
            implementation_config={
                "content_agent_url": "http://127.0.0.1:8765",
                "powerpoint_agent_url": "http://127.0.0.1:8766",
            },
        )

    def test_extracts_then_creates_and_returns_unverified_invocation_result(self):
        # The HTTP adapter is mocked, so no local artifact exists for stat().
        with patch(
            "coordinator.implementations.fixed_http_agent_workflow.Path.stat",
            return_value=Mock(st_size=123),
        ):
            response = self.invoker(self.request, 10)

        self.assertEqual(response.status, "succeeded")
        self.assertEqual(response.data["content"]["title"], "Title")
        self.assertEqual(response.data["output_size_bytes"], 123)
        self.assertTrue(
            response.data["output_path"].replace("\\", "/").endswith(
                "output/result.pptx"
            )
        )
        self.adapter.extract_content.assert_called_once()
        self.adapter.create_slide.assert_called_once()
        self.adapter.verify_artifact.assert_not_called()

    def test_rejects_another_operation(self):
        request = InvocationRequest(
            "other", "step-1", self.request.parameters,
            self.request.implementation_config,
        )
        with self.assertRaises(ValueError):
            self.invoker(request, 10)

    def test_requires_positive_timeout(self):
        with self.assertRaises(ValueError):
            self.invoker(self.request, 0)

    def test_rejects_malformed_content_before_creating_slide(self):
        self.adapter.extract_content.return_value = {"title": "Title"}
        with self.assertRaises(ValueError):
            self.invoker(self.request, 10)
        self.adapter.create_slide.assert_not_called()

    def test_preserves_structured_powerpoint_failure(self):
        self.adapter.create_slide.return_value = {"status": "error"}
        response = self.invoker(self.request, 10)
        self.assertEqual(response.status, "failed")
        self.assertEqual(response.error["code"], "powerpoint_agent_reported_failure")


if __name__ == "__main__":
    unittest.main()
