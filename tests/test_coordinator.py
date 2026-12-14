"""Tests for coordinator delegation and output verification."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from coordinator.main import run_workflow


class CoordinatorWorkflowTests(unittest.TestCase):
    def test_delegates_and_verifies_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "input.txt"
            source.write_text("Source text", encoding="utf-8")
            output = root / "result.pptx"
            log = root / "events.jsonl"
            content = {"title": "Title", "summary": "Summary", "key_points": ["Point"]}

            def fake_request(url, payload=None, timeout=30):
                if url.endswith("/health"):
                    return {"status": "ok", "agent": "test"}
                if url.endswith("/extract"):
                    return {"status": "success", "result": content}
                if url.endswith("/create"):
                    self.assertEqual(payload["content"], content)
                    output.write_bytes(b"pptx-test")
                    return {"status": "success", "result": {"status": "success", "output_path": str(output)}}
                self.fail(f"Unexpected URL: {url}")

            with patch("coordinator.main.request_json", side_effect=fake_request):
                result = run_workflow(source, output, log_path=log)

            self.assertEqual(result["status"], "success")
            self.assertEqual(result["output_size_bytes"], len(b"pptx-test"))
            events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(events[-1]["status"], "verified")
            self.assertEqual(events[-1]["stage"], "workflow")

    def test_rejects_missing_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.txt"
            with self.assertRaisesRegex(FileNotFoundError, "does not exist"):
                run_workflow(missing, Path(directory) / "result.pptx")

    def test_rejects_non_pptx_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.txt"
            source.write_text("Source", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "\.pptx"):
                run_workflow(source, Path(directory) / "result.pdf")


if __name__ == "__main__":
    unittest.main()
