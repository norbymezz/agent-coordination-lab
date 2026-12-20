"""Invoker for the first create_slide_from_text implementation."""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any, Mapping

from coordinator.adapters.http import HttpAgentAdapter
from coordinator.invocation import InvocationRequest, InvocationResponse
from coordinator.implementations.registry import (
    ConfigFieldDefinition,
    ImplementationDefinition,
)


class FixedHttpAgentWorkflowInvoker:
    """Extract slide content and create a slide; verification remains separate."""

    def __init__(self, adapter: HttpAgentAdapter | None = None) -> None:
        self._adapter = adapter or HttpAgentAdapter()

    def __call__(
        self, request: InvocationRequest, timeout_seconds: float
    ) -> InvocationResponse:
        if not isinstance(request, InvocationRequest):
            raise TypeError("request must be an InvocationRequest.")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be a positive finite number.")
        if request.operation_id != "create_slide_from_text":
            raise ValueError("Unsupported operation for fixed_http_agent_workflow.")

        input_path = request.parameters.get("input_path")
        output_path = request.parameters.get("output_path")
        if not isinstance(input_path, str) or not input_path.strip():
            raise ValueError("input_path must be a non-empty string.")
        if not isinstance(output_path, str) or not output_path.strip():
            raise ValueError("output_path must be a non-empty string.")

        content_url = self._required_url(
            request.implementation_config, "content_agent_url"
        )
        powerpoint_url = self._required_url(
            request.implementation_config, "powerpoint_agent_url"
        )
        source = str(Path(input_path).expanduser().resolve())
        target = str(Path(output_path).expanduser().resolve())

        deadline = time.monotonic() + float(timeout_seconds)
        content = self._adapter.extract_content(
            content_url, source, self._remaining(deadline)
        )
        self._validate_content(content)
        slide = self._adapter.create_slide(
            powerpoint_url, content, target, self._remaining(deadline)
        )
        if slide.get("status") == "error":
            return InvocationResponse(
                status="failed",
                data={"content": content, "powerpoint": slide, "output_path": target},
                evidence=("content_agent_returned_structured_content",),
                error={"code": "powerpoint_agent_reported_failure"},
            )
        if slide.get("status") != "success":
            raise ValueError("PowerPoint Agent returned an invalid slide result.")

        return InvocationResponse(
            status="succeeded",
            data={
                "content": content,
                "powerpoint": slide,
                "output_path": target,
                "output_size_bytes": Path(target).stat().st_size,
            },
            evidence=(
                "content_agent_returned_structured_content",
                "powerpoint_agent_reported_slide_creation",
            ),
        )

    @staticmethod
    def _required_url(configuration: Mapping[str, Any], name: str) -> str:
        value = configuration.get(name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be configured as a non-empty string.")
        return value.rstrip("/")

    @staticmethod
    def _remaining(deadline: float) -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Invocation time budget expired.")
        return remaining

    @staticmethod
    def _validate_content(content: dict[str, Any]) -> None:
        title = content.get("title")
        summary = content.get("summary")
        points = content.get("key_points")
        if (
            not isinstance(title, str)
            or not title.strip()
            or not isinstance(summary, str)
            or not isinstance(points, list)
            or not all(isinstance(point, str) for point in points)
        ):
            raise ValueError("Content Agent returned malformed slide content.")
        if not summary.strip() and not any(point.strip() for point in points):
            raise ValueError("Content Agent returned no slide body content.")



class FixedHttpAgentWorkflowAvailabilityProbe:
    """Check both agents required by slide creation; verification is separate."""

    def __init__(self, adapter: HttpAgentAdapter | None = None) -> None:
        self._adapter = adapter or HttpAgentAdapter()

    def __call__(self, context: Any, timeout_seconds: float):
        import math
        import time

        from coordinator.availability import ProbeResult
        from coordinator.runtime_context import RuntimeContextView

        if not isinstance(context, RuntimeContextView):
            raise TypeError("context must be a RuntimeContextView.")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be a positive finite number.")

        endpoints = (
            ("content_agent", context.implementation_config.get("content_agent_url")),
            ("powerpoint_agent", context.implementation_config.get("powerpoint_agent_url")),
        )
        deadline = time.monotonic() + float(timeout_seconds)
        evidence: list[str] = []
        unavailable = False
        unknown = False
        for name, base_url in endpoints:
            if not isinstance(base_url, str) or not base_url.strip():
                unknown = True
                evidence.append(f"{name}:configuration_missing")
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                unknown = True
                evidence.append(f"{name}:probe_budget_exhausted")
                continue
            try:
                response = self._adapter.get_json(base_url, "/health", remaining)
                status = response.get("status")
                if status == "ok":
                    evidence.append(f"{name}:healthy")
                elif isinstance(status, str) and status:
                    unavailable = True
                    evidence.append(f"{name}:reported_unhealthy")
                else:
                    unknown = True
                    evidence.append(f"{name}:invalid_health_response")
            except Exception as exc:
                unknown = True
                evidence.append(f"{name}:probe_error:{type(exc).__name__}")

        if unavailable:
            return ProbeResult("unavailable", tuple(evidence), "required_agent_unhealthy")
        if unknown:
            return ProbeResult("unknown", tuple(evidence), "required_agent_health_unknown")
        return ProbeResult("available", tuple(evidence))


def build_fixed_http_agent_workflow_definition(
    priority: int,
    adapter: HttpAgentAdapter | None = None,
) -> ImplementationDefinition:
    """Build the registered definition for the initial two-agent slide workflow."""
    shared_adapter = adapter or HttpAgentAdapter()
    configuration = {
        "content_agent_url": ConfigFieldDefinition("string", required=True),
        "powerpoint_agent_url": ConfigFieldDefinition("string", required=True),
    }
    return ImplementationDefinition(
        implementation_id="fixed_http_agent_workflow",
        priority=priority,
        invoker=FixedHttpAgentWorkflowInvoker(shared_adapter),
        configuration=configuration,
        availability_probe=FixedHttpAgentWorkflowAvailabilityProbe(shared_adapter),
    )
