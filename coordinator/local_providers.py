"""Concrete local providers for the initial desktop-control workflow."""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from typing import Mapping
import stat

from coordinator.adapters.http import HttpAgentAdapter
from coordinator.authorization import (
    AuthorizationRequest,
    ConsentDecision,
    PolicyDecision,
)
from coordinator.catalog import get_operation_definition
from coordinator.conditions import (
    ConditionCheckResult,
    ConditionEvaluationRequest,
)
from coordinator.verification import (
    VerificationEvidence,
    VerificationObservation,
    VerificationRequest,
)


class LocalPolicyProvider:
    """Permit only operations and requirements explicitly present in the catalog.

    This is a local execution policy, not a corporate identity or permission
    system. Filesystem access is checked separately by precondition providers.
    """

    def evaluate_operation_policy(
        self, request: AuthorizationRequest, timeout_seconds: float
    ) -> PolicyDecision:
        definition = get_operation_definition(request.operation_id)
        if definition is None:
            return PolicyDecision(
                "prohibited", {}, "operation_not_in_catalog"
            )

        return PolicyDecision(
            "permitted",
            {"policy": "local_catalog_allowlist", "operation_id": request.operation_id},
        )

    def evaluate_requirement_policy(
        self,
        request: AuthorizationRequest,
        requirement,
        timeout_seconds: float,
    ) -> PolicyDecision:
        definition = get_operation_definition(request.operation_id)
        if definition is None:
            return PolicyDecision(
                "prohibited", {}, "operation_not_in_catalog"
            )

        declared = {
            item.requirement_id: item
            for item in definition.authorization_requirements
        }
        expected = declared.get(requirement.requirement_id)

        if expected is None or expected != requirement:
            return PolicyDecision(
                "prohibited", {}, "authorization_requirement_not_declared"
            )

        return PolicyDecision(
            "permitted",
            {
                "policy": "local_catalog_allowlist",
                "requirement_id": requirement.requirement_id,
            },
        )


class ConsoleConsentProvider:
    """Request explicit interactive consent from the local operator."""

    def request_consent(
        self,
        request: AuthorizationRequest,
        requirement,
        timeout_seconds: float,
    ) -> ConsentDecision:
        parameters = request.resolved_parameters
        input_path = parameters.get("input_path", "(not specified)")
        output_path = parameters.get("output_path", "(not specified)")

        print()
        print("CONSENT REQUIRED")
        print(f"Operation: {request.operation_id}")
        print(f"Authorization: {requirement.description}")
        if request.operation_id == "extract_slide_content":
            print(f"Source file to be read: {input_path}")
        elif request.operation_id == "create_slide_from_text":
            print(f"Destination file to be created: {output_path}")
            print("Application effect: PowerPoint will open a presentation.")
            print("The destination file will persist after execution.")

        for effect in (
            *request.effects.state_changes,
            *request.effects.resource_changes,
            *request.effects.external_effects,
        ):
            print(f"Effect: {effect.description}")

        try:
            answer = input("Authorize this operation? [y/N]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return ConsentDecision("unknown", "consent_input_unavailable")

        if answer in {"y", "yes"}:
            return ConsentDecision("approved")

        return ConsentDecision("denied", "operator_declined")


class _WindowsConditionChecker:
    """Evaluate one catalog condition using local Windows observations."""

    def __init__(self, condition_id: str) -> None:
        self.condition_id = condition_id

    def evaluate(
        self,
        request: ConditionEvaluationRequest,
        timeout_seconds: float,
    ) -> ConditionCheckResult:
        checks = {
            "windows_com_automation": self._windows_com_automation,
            "source_file_readable": self._source_file_readable,
            "destination_file_absent": self._destination_file_absent,
            "destination_parent_writable": self._destination_parent_writable,
            "powerpoint_com_available": self._powerpoint_com_available,
        }

        check = checks.get(self.condition_id)
        if check is None:
            return ConditionCheckResult(
                "unknown", {}, "condition_checker_not_configured"
            )

        try:
            satisfied, evidence = check(request)
        except Exception:
            return ConditionCheckResult(
                "unknown", {}, "condition_check_error"
            )

        return ConditionCheckResult(
            "satisfied" if satisfied else "not_satisfied",
            evidence,
            None if satisfied else f"{self.condition_id}_not_satisfied",
        )

    @staticmethod
    def _windows_com_automation(request):
        windows = os.name == "nt"
        com_support = (
            importlib.util.find_spec("pythoncom") is not None
            and importlib.util.find_spec("win32com") is not None
        )
        return windows and com_support, {
            "windows": windows,
            "python_com_support": com_support,
        }

    @staticmethod
    def _source_file_readable(request):
        raw_path = request.resolved_parameters.get("input_path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            return False, {"source_path_configured": False}

        path = Path(raw_path).expanduser()
        if not path.is_file():
            return False, {"source_file_exists": False}

        with path.open("rb") as source:
            source.read(1)

        return True, {
            "source_file_exists": True,
            "source_file_readable": True,
        }

    @staticmethod
    def _destination_file_absent(request):
        raw_path = request.resolved_parameters.get("output_path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            return False, {"destination_path_configured": False}

        path = Path(raw_path).expanduser()
        exists = path.exists()
        return not exists, {"destination_exists": exists}

    @staticmethod
    def _destination_parent_writable(request):
        raw_path = request.resolved_parameters.get("output_path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            return False, {"destination_path_configured": False}

        parent = Path(raw_path).expanduser().parent
        candidate = parent

        while not candidate.exists() and candidate != candidate.parent:
            candidate = candidate.parent

        writable = (
            candidate.is_dir()
            and os.access(candidate, os.W_OK)
        )
        return writable, {
            "destination_parent_exists": parent.exists(),
            "nearest_existing_parent_writable": writable,
        }

    @staticmethod
    def _powerpoint_com_available(request):
        if os.name != "nt":
            return False, {"windows": False}

        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CLASSES_ROOT,
                r"PowerPoint.Application\CLSID",
            ) as key:
                clsid, _ = winreg.QueryValueEx(key, None)
        except FileNotFoundError:
            return False, {"powerpoint_com_registered": False}

        com_support = (
            importlib.util.find_spec("pythoncom") is not None
            and importlib.util.find_spec("win32com") is not None
        )
        available = bool(clsid) and com_support

        return available, {
            "powerpoint_com_registered": bool(clsid),
            "python_com_support": com_support,
        }


class WindowsConditionCheckers:
    """Build the exact checker mapping required by the operation catalog."""

    CONDITION_IDS = (
        "windows_com_automation",
        "source_file_readable",
        "destination_file_absent",
        "destination_parent_writable",
        "powerpoint_com_available",
    )

    def build(self) -> Mapping[str, _WindowsConditionChecker]:
        return {
            condition_id: _WindowsConditionChecker(condition_id)
            for condition_id in self.CONDITION_IDS
        }


class HttpVerificationProvider:
    """Translate independent Verification Agent observations into criterion evidence.

    The non-empty-file criterion is checked locally because the current
    Verification Agent does not report that property.
    """

    def __init__(
        self,
        verification_agent_url: str,
        adapter: HttpAgentAdapter | None = None,
    ) -> None:
        if not isinstance(verification_agent_url, str) or not verification_agent_url.strip():
            raise ValueError("verification_agent_url must be a non-empty string.")

        self._url = verification_agent_url.rstrip("/")
        self._adapter = adapter or HttpAgentAdapter()

    def verify(
        self,
        request: VerificationRequest,
        timeout_seconds: float,
    ) -> VerificationEvidence:
        if request.operation_id == "extract_slide_content":
            content = request.operation_result.data.get("content")
            valid = (
                isinstance(content, Mapping)
                and isinstance(content.get("title"), str)
                and bool(content.get("title", "").strip())
                and isinstance(content.get("summary"), str)
                and isinstance(content.get("key_points"), (list, tuple))
                and all(isinstance(item, str) for item in content.get("key_points", []))
                and (
                    bool(content.get("summary", "").strip())
                    or any(item.strip() for item in content.get("key_points", []))
                )
            )
            return VerificationEvidence(
                observations=tuple(
                    VerificationObservation(
                        criterion.criterion_id,
                        "satisfied" if valid else "not_satisfied",
                        evidence_refs=("execution_result:content_schema",),
                    )
                    for criterion in request.verification.criteria
                ),
                diagnostics=("content_result_schema_checked",),
            )

        if request.operation_id != "create_slide_from_text":
            return self._unknown_evidence(
                request, "verification_operation_not_supported"
            )

        output_path = request.resolved_parameters.get("output_path")
        if not isinstance(output_path, str) or not output_path.strip():
            return self._unknown_evidence(
                request, "verification_output_path_missing"
            )

        # This observation is independent of the Verification Agent.
        try:
            output = Path(output_path).expanduser()
            file_info = output.stat()
            local_file_value = (
                stat.S_ISREG(file_info.st_mode)
                and file_info.st_size > 0
            )
            local_file_reason = None
        except FileNotFoundError:
            local_file_value = False
            local_file_reason = None
        except OSError:
            local_file_value = None
            local_file_reason = "local_file_status_unavailable"

        agent_checks = None
        agent_error = None

        try:
            operation_data = request.operation_result.data
            expected_content = operation_data.get("content")

            if not isinstance(expected_content, Mapping):
                agent_error = "verification_expected_content_missing"
            else:
                response = self._adapter.verify_artifact(
                    self._url,
                    str(output.resolve()),
                    dict(expected_content),
                    timeout_seconds,
                )
                checks = response.get("checks")
                if isinstance(checks, Mapping):
                    agent_checks = checks
                else:
                    agent_error = "verification_checks_missing"

        except Exception:
            agent_error = "verification_agent_unavailable_or_invalid"

        if agent_checks is None:
            criterion_checks = {
                "output_file_non_empty": local_file_value,
                "pptx_package_integrity": None,
                "single_slide": None,
                "slide_content_matches": None,
            }
        else:
            title_check = agent_checks.get("title")
            body_check = agent_checks.get("body")

            content_matches = (
                title_check and body_check
                if type(title_check) is bool and type(body_check) is bool
                else None
            )

            criterion_checks = {
                "output_file_non_empty": local_file_value,
                "pptx_package_integrity": agent_checks.get("zip_integrity"),
                "single_slide": agent_checks.get("slide_count"),
                "slide_content_matches": content_matches,
            }

        observations = []

        for criterion in request.verification.criteria:
            criterion_id = criterion.criterion_id

            if criterion_id not in criterion_checks:
                observations.append(
                    VerificationObservation(
                        criterion_id,
                        "unknown",
                        reason_code="verification_criterion_not_mapped",
                    )
                )
                continue

            value = criterion_checks[criterion_id]

            if value is None:
                if criterion_id == "output_file_non_empty":
                    reason = (
                        local_file_reason
                        or "verification_evidence_malformed"
                    )
                else:
                    reason = (
                        agent_error
                        or "verification_evidence_malformed"
                    )

                observations.append(
                    VerificationObservation(
                        criterion_id,
                        "unknown",
                        reason_code=reason,
                    )
                )
                continue

            if type(value) is not bool:
                observations.append(
                    VerificationObservation(
                        criterion_id,
                        "unknown",
                        reason_code="verification_evidence_malformed",
                    )
                )
                continue

            evidence_source = (
                "local_filesystem"
                if criterion_id == "output_file_non_empty"
                else "verification_agent"
            )

            observations.append(
                VerificationObservation(
                    criterion_id,
                    "satisfied" if value else "not_satisfied",
                    evidence_refs=(f"{evidence_source}:{criterion_id}",),
                )
            )

        diagnostics = (
            (agent_error,)
            if agent_error is not None
            else ("verification_agent_checks_received",)
        )

        return VerificationEvidence(
            observations=tuple(observations),
            diagnostics=diagnostics,
        )

    @staticmethod
    def _unknown_evidence(
        request: VerificationRequest,
        reason_code: str,
    ) -> VerificationEvidence:
        return VerificationEvidence(
            observations=tuple(
                VerificationObservation(
                    criterion.criterion_id,
                    "unknown",
                    reason_code=reason_code,
                )
                for criterion in request.verification.criteria
            ),
            diagnostics=(reason_code,),
        )
