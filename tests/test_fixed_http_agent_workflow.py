"""Tests for the separate HTTP-backed extraction and slide operations."""

import unittest
from unittest.mock import Mock, patch

from coordinator.implementations.fixed_http_agent_workflow import (
    FixedHttpAgentWorkflowInvoker,
)
from coordinator.invocation import InvocationRequest


CONTENT = {
    "title": "Title",
    "summary": "Summary",
    "key_points": ["Point"],
}


class FixedHttpAgentWorkflowInvokerTests(unittest.TestCase):
    def setUp(self):
        self.adapter = Mock()
        self.adapter.extract_content.return_value = CONTENT
        self.adapter.create_slide.return_value = {
            "status": "success",
            "output_path": "C:/output/result.pptx",
        }
        self.invoker = FixedHttpAgentWorkflowInvoker(self.adapter)
        self.configuration = {
            "content_agent_url": "http://127.0.0.1:8765",
            "powerpoint_agent_url": "http://127.0.0.1:8766",
        }

    def test_extraction_operation_only_reads_and_returns_structured_content(self):
        request = InvocationRequest(
            operation_id="extract_slide_content",
            plan_operation_id="extract",
            parameters={"input_path": "input.txt"},
            implementation_config=self.configuration,
        )

        response = self.invoker(request, 10)

        self.assertEqual(response.status, "succeeded")
        self.assertEqual(response.data["content"]["title"], CONTENT["title"])
        self.assertEqual(response.data["content"]["summary"], CONTENT["summary"])
        self.assertEqual(response.data["content"]["key_points"], tuple(CONTENT["key_points"]))
        self.assertTrue(response.data["input_path"].replace("\\", "/").endswith("input.txt"))
        self.adapter.extract_content.assert_called_once()
        self.adapter.create_slide.assert_not_called()
        self.adapter.verify_artifact.assert_not_called()

    def test_creation_consumes_supplied_content_without_reading_source_file(self):
        request = InvocationRequest(
            operation_id="create_slide_from_text",
            plan_operation_id="create",
            parameters={"content": CONTENT, "output_path": "output/result.pptx"},
            implementation_config=self.configuration,
        )
        with patch(
            "coordinator.implementations.fixed_http_agent_workflow.Path.stat",
            return_value=Mock(st_size=123),
        ):
            response = self.invoker(request, 10)

        self.assertEqual(response.status, "succeeded")
        self.assertEqual(response.data["content"]["title"], CONTENT["title"])
        self.assertEqual(response.data["content"]["summary"], CONTENT["summary"])
        self.assertEqual(response.data["content"]["key_points"], tuple(CONTENT["key_points"]))
        self.assertEqual(response.data["output_size_bytes"], 123)
        self.adapter.extract_content.assert_not_called()
        self.adapter.create_slide.assert_called_once()
        self.assertEqual(self.adapter.create_slide.call_args.args[1], CONTENT)
        self.adapter.verify_artifact.assert_not_called()

    def test_creation_normalizes_immutable_referenced_key_points(self):
        content = {
            "title": "Title",
            "summary": "Summary",
            "key_points": ("Point one", "Point two"),
        }
        request = InvocationRequest(
            "create_slide_from_text",
            "create",
            {"content": content, "output_path": "output/result.pptx"},
            self.configuration,
        )
        with patch(
            "coordinator.implementations.fixed_http_agent_workflow.Path.stat",
            return_value=Mock(st_size=123),
        ):
            response = self.invoker(request, 10)

        self.assertEqual(response.status, "succeeded")
        sent_content = self.adapter.create_slide.call_args.args[1]
        self.assertEqual(sent_content["key_points"], ["Point one", "Point two"])

    def test_rejects_another_operation(self):
        request = InvocationRequest(
            "other", "step-1", {}, self.configuration,
        )
        with self.assertRaises(ValueError):
            self.invoker(request, 10)

    def test_requires_positive_timeout(self):
        request = InvocationRequest(
            "extract_slide_content", "extract",
            {"input_path": "input.txt"}, self.configuration,
        )
        with self.assertRaises(ValueError):
            self.invoker(request, 0)

    def test_rejects_malformed_extracted_content(self):
        self.adapter.extract_content.return_value = {"title": "Title"}
        request = InvocationRequest(
            "extract_slide_content", "extract",
            {"input_path": "input.txt"}, self.configuration,
        )
        with self.assertRaises(ValueError):
            self.invoker(request, 10)
        self.adapter.create_slide.assert_not_called()

    def test_rejects_malformed_supplied_content_before_calling_powerpoint(self):
        request = InvocationRequest(
            "create_slide_from_text", "create",
            {"content": {"title": "Title"}, "output_path": "output.pptx"},
            self.configuration,
        )
        with self.assertRaises(ValueError):
            self.invoker(request, 10)
        self.adapter.extract_content.assert_not_called()
        self.adapter.create_slide.assert_not_called()

    def test_preserves_structured_powerpoint_failure(self):
        self.adapter.create_slide.return_value = {"status": "error"}
        request = InvocationRequest(
            "create_slide_from_text", "create",
            {"content": CONTENT, "output_path": "output/result.pptx"},
            self.configuration,
        )
        response = self.invoker(request, 10)
        self.assertEqual(response.status, "failed")
        self.assertEqual(response.error["code"], "powerpoint_agent_reported_failure")


if __name__ == "__main__":
    unittest.main()
