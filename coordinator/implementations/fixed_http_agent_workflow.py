"""HTTP-backed invokers for the extraction and slide-creation operations."""

from __future__ import annotations

import math
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from coordinator.adapters.http import HttpAgentAdapter
from coordinator.invocation import InvocationRequest, InvocationResponse
from coordinator.implementations.registry import (
    ConfigFieldDefinition,
    ImplementationDefinition,
)


class FixedHttpAgentWorkflowInvoker:
    """Dispatch one catalog operation to its corresponding specialized agent."""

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

        deadline = time.monotonic() + float(timeout_seconds)
        if request.operation_id == "extract_slide_content":
            return self._extract(request, deadline)
        if request.operation_id == "create_slide_from_text":
            return self._create(request, deadline)
        raise ValueError("Unsupported operation for fixed_http_agent_workflow.")

    def _extract(self, request: InvocationRequest, deadline: float) -> InvocationResponse:
        input_path = request.parameters.get("input_path")
        if not isinstance(input_path, str) or not input_path.strip():
            raise ValueError("input_path must be a non-empty string.")
        content_url = self._required_url(
            request.implementation_config, "content_agent_url"
        )
        source = str(Path(input_path).expanduser().resolve())
        content = self._adapter.extract_content(
            content_url, source, self._remaining(deadline)
        )
        self._validate_content(content)
        return InvocationResponse(
            status="succeeded",
            data={"content": content, "input_path": source},
            evidence=("content_agent_returned_structured_content",),
        )

    def _create(self, request: InvocationRequest, deadline: float) -> InvocationResponse:
        content = request.parameters.get("content")
        output_path = request.parameters.get("output_path")
        if not isinstance(content, Mapping):
            raise ValueError("content must be a structured mapping.")
        if not isinstance(output_path, str) or not output_path.strip():
            raise ValueError("output_path must be a non-empty string.")
        normalized_content = dict(content)
        points = normalized_content.get("key_points")
        if isinstance(points, tuple):
            normalized_content["key_points"] = list(points)
        self._validate_content(normalized_content)
        powerpoint_url = self._required_url(
            request.implementation_config, "powerpoint_agent_url"
        )
        target = str(Path(output_path).expanduser().resolve())
        slide = self._adapter.create_slide(
            powerpoint_url, normalized_content, target, self._remaining(deadline)
        )
        if slide.get("status") == "error":
            return InvocationResponse(
                status="failed",
                data={
                    "content": normalized_content,
                    "powerpoint": slide,
                    "output_path": target,
                },
                evidence=("verified_content_received_by_powerpoint_operation",),
                error={"code": "powerpoint_agent_reported_failure"},
            )
        if slide.get("status") != "success":
            raise ValueError("PowerPoint Agent returned an invalid slide result.")
        return InvocationResponse(
            status="succeeded",
            data={
                "content": normalized_content,
                "powerpoint": slide,
                "output_path": target,
                "output_size_bytes": Path(target).stat().st_size,
            },
            evidence=(
                "verified_content_received_by_powerpoint_operation",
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
    def _validate_content(content: Mapping[str, Any]) -> None:
        title = content.get("title")
        summary = content.get("summary")
        points = content.get("key_points")
        if (
            not isinstance(title, str)
            or not title.strip()
            or not isinstance(summary, str)
            or not isinstance(points, (list, tuple))
            or not all(isinstance(point, str) for point in points)
        ):
            raise ValueError("Content Agent returned malformed slide content.")
        if not summary.strip() and not any(point.strip() for point in points):
            raise ValueError("Content Agent returned no slide body content.")


class FixedHttpAgentWorkflowAvailabilityProbe:
    """Check health of both agent services used by the composed workflow."""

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
    """Build the shared invoker for content extraction and slide creation."""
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
