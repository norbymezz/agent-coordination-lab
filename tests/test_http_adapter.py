"""Tests for the HTTP agent adapter."""

import json
import unittest
from unittest.mock import patch

from coordinator.adapters.http import HttpAgentAdapter, HttpAdapterError


class _Response:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


class HttpAgentAdapterTests(unittest.TestCase):
    def setUp(self):
        self.adapter = HttpAgentAdapter()

    @patch("coordinator.adapters.http.urllib.request.urlopen")
    def test_get_health_uses_get_and_decodes_json(self, urlopen):
        urlopen.return_value = _Response({"status": "ok", "agent": "content"})
        result = self.adapter.health("http://127.0.0.1:8765/", 2)

        self.assertEqual(result["agent"], "content")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:8765/health")
        self.assertEqual(request.get_method(), "GET")

    @patch("coordinator.adapters.http.urllib.request.urlopen")
    def test_extract_uses_existing_agent_payload_contract(self, urlopen):
        urlopen.return_value = _Response({
            "status": "success",
            "result": {"title": "Title", "summary": "Summary", "key_points": []},
        })
        result = self.adapter.extract_content("http://content", "input.txt", 3)

        self.assertEqual(result["title"], "Title")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "http://content/extract")
        self.assertEqual(
            json.loads(request.data.decode("utf-8")), {"input_path": "input.txt"}
        )

    @patch("coordinator.adapters.http.urllib.request.urlopen")
    def test_create_slide_translates_existing_request_envelope(self, urlopen):
        urlopen.return_value = _Response({
            "status": "success", "result": {"status": "success"}
        })
        content = {"title": "Title", "summary": "Summary", "key_points": []}
        result = self.adapter.create_slide("http://powerpoint", content, "out.pptx", 3)

        self.assertEqual(result["status"], "success")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "http://powerpoint/create")
        self.assertEqual(
            json.loads(request.data.decode("utf-8")),
            {"content": content, "output_path": "out.pptx"},
        )

    @patch("coordinator.adapters.http.urllib.request.urlopen")
    def test_agent_error_does_not_expose_response_message(self, urlopen):
        urlopen.return_value = _Response({
            "status": "error", "message": "sensitive diagnostic"
        })
        with self.assertRaises(HttpAdapterError) as caught:
            self.adapter.extract_content("http://content", "input.txt", 3)
        self.assertEqual(caught.exception.code, "agent_reported_error")
        self.assertNotIn("sensitive diagnostic", str(caught.exception))

    def test_rejects_invalid_timeout_and_endpoint(self):
        for timeout in (0, -1, True, float("inf")):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                self.adapter.health("http://content", timeout)
        with self.assertRaises(ValueError):
            self.adapter.get_json("http://content", "health", 1)


if __name__ == "__main__":
    unittest.main()
