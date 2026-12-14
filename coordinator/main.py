"""Coordinate the content, PowerPoint, and verification agents over local HTTP."""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def request_json(url: str, payload: dict[str, Any] | None = None, timeout: int = 30) -> dict[str, Any]:
    """Send or retrieve JSON and return the decoded object."""
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
    request = urllib.request.Request(url, data=data, headers=headers, method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Cannot reach {url}: {exc.reason}") from exc
    if not isinstance(result, dict):
        raise RuntimeError(f"Invalid JSON response from {url}: expected an object.")
    if result.get("status") == "error":
        raise RuntimeError(result.get("message", f"Request failed at {url}"))
    return result


def append_event(log_path: Path, run_id: str, stage: str, status: str, **details: Any) -> None:
    """Append one structured event to the coordinator's JSONL execution log."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "stage": stage,
        "status": status,
        **details,
    }
    with log_path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")


def run_workflow(
    input_path: str | Path,
    output_path: str | Path,
    content_agent_url: str = "http://127.0.0.1:8765",
    powerpoint_agent_url: str = "http://127.0.0.1:8766",
    timeout: int = 120,
    log_path: str | Path = "logs/coordinator.jsonl",
    verification_agent_url: str = "http://127.0.0.1:8767",
) -> dict[str, Any]:
    """Delegate extraction and slide creation, then independently verify the saved artifact."""
    source = Path(input_path).expanduser().resolve()
    target = Path(output_path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Input text file does not exist: {source}")
    if target.suffix.lower() != ".pptx":
        raise ValueError("Output path must have a .pptx extension.")

    log_file = Path(log_path)
    run_id = str(uuid.uuid4())
    started = time.perf_counter()
    append_event(log_file, run_id, "workflow", "started", input_path=str(source), output_path=str(target))

    try:
        content_base = content_agent_url.rstrip("/")
        powerpoint_base = powerpoint_agent_url.rstrip("/")
        verification_base = verification_agent_url.rstrip("/")

        for name, base in (
            ("content_agent", content_base),
            ("powerpoint_agent", powerpoint_base),
            ("verification_agent", verification_base),
        ):
            health = request_json(f"{base}/health", timeout=timeout)
            append_event(log_file, run_id, f"{name}_health", "ok", response=health)

        stage_started = time.perf_counter()
        content_response = request_json(
            f"{content_base}/extract", {"input_path": str(source)}, timeout=timeout
        )
        content = content_response.get("result")
        if not isinstance(content, dict):
            raise RuntimeError("Content Agent returned an invalid result payload.")
        append_event(
            log_file, run_id, "content_extraction", "completed",
            duration_seconds=round(time.perf_counter() - stage_started, 3), result=content,
        )

        stage_started = time.perf_counter()
        slide_response = request_json(
            f"{powerpoint_base}/create",
            {"content": content, "output_path": str(target)},
            timeout=timeout,
        )
        slide_result = slide_response.get("result")
        if not isinstance(slide_result, dict) or slide_result.get("status") != "success":
            raise RuntimeError("PowerPoint Agent did not confirm successful slide creation.")
        append_event(
            log_file, run_id, "slide_creation", "completed",
            duration_seconds=round(time.perf_counter() - stage_started, 3), result=slide_result,
        )

        if not target.is_file() or target.stat().st_size == 0:
            raise RuntimeError(f"PowerPoint Agent reported success, but output file is missing or empty: {target}")

        stage_started = time.perf_counter()
        verification_response = request_json(
            f"{verification_base}/verify",
            {"output_path": str(target), "expected_content": content},
            timeout=timeout,
        )
        verification = verification_response.get("result")
        if not isinstance(verification, dict) or verification.get("status") != "success":
            raise RuntimeError("Verification Agent returned an invalid verification response.")
        append_event(
            log_file, run_id, "artifact_verification",
            "passed" if verification.get("valid") is True else "failed",
            duration_seconds=round(time.perf_counter() - stage_started, 3),
            result=verification,
        )
        if verification.get("valid") is not True:
            details = "; ".join(verification.get("errors", []))
            raise RuntimeError(f"Artifact verification failed: {details or 'one or more checks did not pass.'}")

        total_duration = round(time.perf_counter() - started, 3)
        result = {
            "status": "success",
            "run_id": run_id,
            "message": "Workflow completed. The saved PowerPoint artifact passed independent verification.",
            "input_path": str(source),
            "output_path": str(target),
            "output_size_bytes": target.stat().st_size,
            "content": content,
            "powerpoint": slide_result,
            "verification": verification,
            "duration_seconds": total_duration,
        }
        append_event(
            log_file, run_id, "workflow", "verified",
            duration_seconds=total_duration, output_size_bytes=result["output_size_bytes"],
        )
        return result
    except Exception as exc:
        append_event(
            log_file, run_id, "workflow", "failed",
            error=str(exc), duration_seconds=round(time.perf_counter() - started, 3),
        )
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description="Create and verify a PowerPoint slide through coordinated agents.")
    parser.add_argument("input_file", type=Path, help="Source text file")
    parser.add_argument("--output", type=Path, default=Path("output/resultado.pptx"), help="Destination .pptx file")
    parser.add_argument("--content-agent-url", default="http://127.0.0.1:8765")
    parser.add_argument("--powerpoint-agent-url", default="http://127.0.0.1:8766")
    parser.add_argument("--verification-agent-url", default="http://127.0.0.1:8767")
    parser.add_argument("--timeout", type=int, default=120, help="HTTP timeout in seconds")
    parser.add_argument("--log", type=Path, default=Path("logs/coordinator.jsonl"))
    args = parser.parse_args()

    try:
        result = run_workflow(
            args.input_file,
            args.output,
            content_agent_url=args.content_agent_url,
            powerpoint_agent_url=args.powerpoint_agent_url,
            timeout=args.timeout,
            log_path=args.log,
            verification_agent_url=args.verification_agent_url,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
