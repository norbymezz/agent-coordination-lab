"""Application interaction service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import math
import re
import unicodedata

from coordinator.catalog import OperationDefinition
from coordinator.catalog_resolver import CatalogResolution, CatalogResolver
from coordinator.context_factory import ContextFactory
from coordinator.coordinator import Coordinator
from coordinator.interaction.models import (
    InteractionRequest,
    PlanApproval,
    RequestStatus,
    Session,
)
from coordinator.information_resolution import (
    GoalDefinition,
    InformationResolver,
    ResolutionContext,
    ResolutionResult,
    ResolutionSelection,
    ResolvedInformation,
)
from coordinator.interaction.plan_approval import (
    PlanApprovalManager,
    PlanApprovalMismatchError,
    PlanApprovalNotFoundError,
)

from coordinator.interaction.request_manager import RequestManager
from coordinator.interaction.run_ownership import RunOwnershipRegistry
from coordinator.plan import Plan
from coordinator.request_interpreter import (
    RequestInterpretation,
    RequestInterpreter,
)

@dataclass(frozen=True, slots=True)
class InteractionResult:
    """Public outcome of processing an interaction request."""

    request_id: str
    session_id: str
    status: RequestStatus
    question: str | None
    missing_parameters: tuple[str, ...]
    plan: object | None
    error_code: str | None


class ApplicationInteractionService:
    """Coordinate request interpretation, resolution and approval."""

    def __init__(
        self,
        request_manager: RequestManager,
        request_interpreter: RequestInterpreter,
        catalog_resolver: CatalogResolver,
        plan_approval_manager: PlanApprovalManager | None = None,
        coordinator: Coordinator | None = None,
        context_factory: ContextFactory | None = None,
        run_ownership: RunOwnershipRegistry | None = None,
        execution_timeout_seconds: float = 120.0,
        goal_definitions: dict[str, GoalDefinition] | None = None,
        information_resolver: InformationResolver | None = None,
    ) -> None:
        if not isinstance(request_manager, RequestManager):
            raise TypeError("request_manager must be a RequestManager.")
        if not isinstance(request_interpreter, RequestInterpreter):
            raise TypeError(
                "request_interpreter must be a RequestInterpreter."
            )
        if not isinstance(catalog_resolver, CatalogResolver):
            raise TypeError("catalog_resolver must be a CatalogResolver.")

        if plan_approval_manager is not None and not isinstance(
            plan_approval_manager,
            PlanApprovalManager,
        ):
            raise TypeError(
                "plan_approval_manager must be a PlanApprovalManager."
            )

        self._request_manager = request_manager
        self._request_interpreter = request_interpreter
        self._catalog_resolver = catalog_resolver
        if (goal_definitions is None) != (information_resolver is None):
            raise ValueError(
                "goal_definitions and information_resolver must be provided together."
            )
        self._goal_definitions = dict(goal_definitions or {})
        if not all(
            isinstance(key, str)
            and isinstance(value, GoalDefinition)
            and key == value.goal_id
            for key, value in self._goal_definitions.items()
        ):
            raise TypeError(
                "goal_definitions must map goal identifiers to matching GoalDefinition values."
            )
        if information_resolver is not None and not isinstance(
            information_resolver, InformationResolver
        ):
            raise TypeError("information_resolver must be an InformationResolver.")
        self._information_resolver = information_resolver
        self._plan_approval_manager = (
            plan_approval_manager or PlanApprovalManager()
        )
        dependencies = (coordinator, context_factory, run_ownership)

        if any(item is not None for item in dependencies) and not all(
            item is not None for item in dependencies
        ):
            raise ValueError(
                "coordinator, context_factory and run_ownership "
                "must be provided together."
            )

        if (
            isinstance(execution_timeout_seconds, bool)
            or not isinstance(execution_timeout_seconds, (int, float))
            or not math.isfinite(execution_timeout_seconds)
            or execution_timeout_seconds <= 0
        ):
            raise ValueError(
                "execution_timeout_seconds must be a positive finite number."
            )

        self._coordinator = coordinator
        self._context_factory = context_factory
        self._run_ownership = run_ownership
        self._execution_timeout_seconds = float(execution_timeout_seconds)

    def submit_request(
        self,
        session_id: str,
        text: str,
    ) -> InteractionResult:
        request = self._request_manager.create_request(
            session_id,
            text,
        )

        interpretation: RequestInterpretation | None = None

        try:
            interpretation = self._request_interpreter.interpret(text)
            information_outcome = self._resolve_goal_information(
                interpretation,
                request,
            )
            resolved_operation_parameters = {}
            if information_outcome is not None:
                outcome, effective_interpretation, resolved_operation_parameters = (
                    information_outcome
                )
                if outcome in ("pending", "rejected"):
                    return self._to_result(request)
                interpretation = effective_interpretation

            resolution = self._catalog_resolver.resolve(
                interpretation,
                resolved_parameters=resolved_operation_parameters,
            )

            if resolution.missing_parameters:
                question = self._build_missing_parameters_question(
                    resolution.missing_parameters
                )
                self._request_manager.transition_request(
                    request.request_id,
                    "awaiting_parameters",
                    interpretation=interpretation,
                    missing_parameters=resolution.missing_parameters,
                    question=question,
                )

            elif resolution.resolved:
                self._request_manager.transition_request(
                    request.request_id,
                    "awaiting_approval",
                    interpretation=interpretation,
                    plan=resolution.plan,
                    missing_parameters=(),
                    question=None,
                )

            else:
                self._request_manager.transition_request(
                    request.request_id,
                    "rejected",
                    interpretation=interpretation,
                    error_code=resolution.error_code or "resolution_failed",
                )

        except Exception:
            self._request_manager.transition_request(
                request.request_id,
                "failed",
                interpretation=interpretation,
                error_code="internal_error",
            )

        return self._to_result(request)

    def respond_to_request(
        self,
        request_id: str,
        text: str,
    ) -> InteractionResult:
        request = self._request_manager.get_request(request_id)

        if request.status != "awaiting_parameters":
            raise ValueError("The request is not awaiting parameters.")

        self._request_manager.add_response(request_id, text)

        context = request.resolution_context
        resolved_requirement_ids = {
            item.requirement_id for item in context.resolved_information
        }
        unresolved_requirements = tuple(
            requirement
            for requirement in context.requirements
            if requirement.required
            and requirement.requirement_id not in resolved_requirement_ids
        )

        if unresolved_requirements:
            selection = self._interpret_resolution_selection(
                text, context
            )
            if selection is None:
                return self._to_result(request)

            context = request.resolution_context
            updated_context = ResolutionContext(
                requirements=context.requirements,
                resolved_information=tuple(
                    item for item in context.resolved_information
                    if item.requirement_id != selection.requirement_id
                ),
                candidates=context.candidates,
                selections=tuple(
                    item for item in context.selections
                    if item.requirement_id != selection.requirement_id
                ) + (selection,),
                attempts=context.attempts,
            )
            self._request_manager.update_resolution_context(
                request_id, updated_context
            )

            try:
                interpretation = request.interpretation
                if interpretation is None:
                    return self._to_result(request)
                information_outcome = self._resolve_goal_information(
                    interpretation, request
                )
                if information_outcome is None:
                    return self._to_result(request)
                outcome, effective_interpretation, resolved_parameters = (
                    information_outcome
                )
                if outcome in ("pending", "rejected"):
                    return self._to_result(request)
                resolution = self._catalog_resolver.resolve(
                    effective_interpretation,
                    resolved_parameters=resolved_parameters,
                )
                self._apply_catalog_resolution(
                    request_id, effective_interpretation, resolution
                )
            except Exception:
                self._request_manager.transition_request(
                    request_id, "failed", error_code="internal_error"
                )
            return self._to_result(request)

        combined_text = "\n".join(
            [request.original_text, *request.responses]
        )
        try:
            interpretation = self._request_interpreter.interpret(
                combined_text
            )
            if interpretation.operation_id is None:
                return self._to_result(request)
            resolved_operation_parameters = {}
            information_outcome = self._resolve_goal_information(
                interpretation, request
            )
            if information_outcome is not None:
                outcome, effective_interpretation, resolved_operation_parameters = (
                    information_outcome
                )
                if outcome in ("pending", "rejected"):
                    return self._to_result(request)
                interpretation = effective_interpretation

            resolution = self._catalog_resolver.resolve(
                interpretation,
                resolved_parameters=resolved_operation_parameters,
            )
            if resolution.missing_parameters:
                question = self._build_missing_parameters_question(
                    resolution.missing_parameters
                )
                self._request_manager.transition_request(
                    request_id, "awaiting_parameters",
                    interpretation=interpretation,
                    missing_parameters=resolution.missing_parameters,
                    question=question,
                )
            elif resolution.resolved:
                self._request_manager.transition_request(
                    request_id, "awaiting_approval",
                    interpretation=interpretation,
                    plan=resolution.plan,
                    missing_parameters=(), question=None,
                )
            else:
                self._request_manager.transition_request(
                    request_id, "rejected",
                    interpretation=interpretation,
                    error_code=resolution.error_code or "resolution_failed",
                )
        except Exception:
            self._request_manager.transition_request(
                request_id, "failed", error_code="internal_error"
            )
        return self._to_result(request)

    @staticmethod
    def _normalize_selection_text(text: str) -> str:
        normalized = unicodedata.normalize("NFKD", text.casefold())
        return "".join(
            char for char in normalized
            if not unicodedata.combining(char)
        )

    def _interpret_resolution_selection(
        self,
        text: str,
        context: ResolutionContext,
    ) -> ResolutionSelection | None:
        """Match a reply to one candidate already present in request context."""
        normalized = self._normalize_selection_text(text)
        candidates_by_requirement = {}
        for candidate in context.candidates:
            candidates_by_requirement.setdefault(
                candidate.requirement_id, []
            ).append(candidate)

        ordinal_values = {
            "primer": 1, "primero": 1, "primera": 1,
            "segundo": 2, "segunda": 2,
            "tercer": 3, "tercero": 3, "tercera": 3,
            "cuarto": 4, "cuarta": 4,
            "quinto": 5, "quinta": 5,
            "1": 1, "2": 2, "3": 3, "4": 4, "5": 5,
        }
        ordinal_match = re.search(
            r"\b(primer[oa]?|segund[oa]|tercer[oa]?|cuart[oa]|quint[oa]|[1-5])\b",
            normalized,
        )
        if ordinal_match:
            groups = [
                (requirement_id, values)
                for requirement_id, values in candidates_by_requirement.items()
                if values
            ]
            if len(groups) != 1:
                return None
            requirement_id, candidates = groups[0]
            index = ordinal_values[ordinal_match.group(1)]
            if index > len(candidates):
                return None
            candidate = candidates[index - 1]
            return ResolutionSelection(
                requirement_id, candidate.resource_reference
            )

        matches = []
        for requirement_id, candidates in candidates_by_requirement.items():
            for candidate in candidates:
                description = self._normalize_selection_text(
                    candidate.description
                )
                if description and description in normalized:
                    matches.append((requirement_id, candidate))
        if len(matches) != 1:
            return None
        requirement_id, candidate = matches[0]
        return ResolutionSelection(
            requirement_id, candidate.resource_reference
        )

    def _apply_catalog_resolution(
        self,
        request_id: str,
        interpretation: RequestInterpretation,
        resolution: CatalogResolution,
    ) -> None:
        if resolution.missing_parameters:
            self._request_manager.transition_request(
                request_id, "awaiting_parameters",
                interpretation=interpretation,
                missing_parameters=resolution.missing_parameters,
                question=self._build_missing_parameters_question(
                    resolution.missing_parameters
                ),
            )
        elif resolution.resolved:
            self._request_manager.transition_request(
                request_id, "awaiting_approval",
                interpretation=interpretation,
                plan=resolution.plan,
                missing_parameters=(), question=None,
            )
        else:
            self._request_manager.transition_request(
                request_id, "rejected",
                interpretation=interpretation,
                error_code=resolution.error_code or "resolution_failed",
            )

    def approve_request(self, request_id: str) -> InteractionResult:
        """Register explicit approval without starting execution."""

        request = self._request_manager.get_request(request_id)

        if request.status != "awaiting_approval":
            raise ValueError(
                "The request is not awaiting approval."
            )

        if request.plan is None:
            raise ValueError(
                "The request has no plan to approve."
            )

        self._plan_approval_manager.approve(
            request_id,
            request.plan,
        )

        return self._to_result(request)

    def reject_request(self, request_id: str) -> InteractionResult:
        """Reject a pending plan and revoke any registered approval."""

        request = self._request_manager.get_request(request_id)

        if request.status != "awaiting_approval":
            raise ValueError(
                "The request is not awaiting approval."
            )

        if request.plan is None:
            raise ValueError(
                "The request has no plan to reject."
            )

        self._request_manager.transition_request(
            request_id,
            "rejected",
            error_code="plan_rejected",
        )
        self._plan_approval_manager.revoke(request_id)

        return self._to_result(request)

    def get_plan_approval(
        self,
        request_id: str,
    ) -> PlanApproval | None:
        """Return the registered plan approval, if any."""

        self._request_manager.get_request(request_id)
        return self._plan_approval_manager.get_approval(request_id)

    def start_execution(self, request_id: str) -> InteractionResult:
        """Start an execution only after verifying explicit plan approval."""

        request = self._request_manager.get_request(request_id)

        if request.status != "awaiting_approval":
            raise ValueError(
                "The request is not awaiting approval."
            )

        if request.plan is None:
            self._request_manager.transition_request(
                request_id,
                "failed",
                error_code="plan_missing",
            )
            return self._to_result(request)

        if (
            self._coordinator is None
            or self._context_factory is None
            or self._run_ownership is None
        ):
            raise RuntimeError(
                "Execution dependencies have not been configured."
            )

        try:
            self._plan_approval_manager.verify(
                request_id,
                request.plan,
            )
        except PlanApprovalNotFoundError:
            self._request_manager.transition_request(
                request_id,
                "failed",
                error_code="plan_not_approved",
            )
            return self._to_result(request)
        except PlanApprovalMismatchError:
            self._request_manager.transition_request(
                request_id,
                "failed",
                error_code="plan_approval_mismatch",
            )
            return self._to_result(request)

        try:
            approved_plan = (
                self._plan_approval_manager.get_approved_plan(request_id)
            )

            execution_context = (
                self._context_factory.build_execution_context()
            )
            runtime_context = (
                self._context_factory.build_runtime_context()
            )

            run_id = self._coordinator.create_execution(
                plan=approved_plan,
                execution_context=execution_context,
                runtime_context=runtime_context,
                timeout_seconds=self._execution_timeout_seconds,
            )

        except Exception:
            self._request_manager.transition_request(
                request_id,
                "failed",
                error_code="execution_creation_failed",
            )
            return self._to_result(request)

        try:
            execution = self._coordinator.get_execution(run_id)
        except Exception:
            self._request_manager.transition_request(
                request_id,
                "failed",
                error_code="execution_initialization_check_failed",
            )
            return self._to_result(request)

        if execution.lifecycle != "created":
            self._request_manager.transition_request(
                request_id,
                "failed",
                error_code="execution_initialization_failed",
            )
            return self._to_result(request)

        try:
            self._run_ownership.register(
                run_id,
                request.session_id,
            )
        except Exception:
            try:
                self._coordinator.cancel_execution(run_id)
            except Exception:
                pass

            self._request_manager.transition_request(
                request_id,
                "failed",
                error_code="run_ownership_registration_failed",
            )
            return self._to_result(request)

        try:
            start_result = self._coordinator.execute(run_id)
        except Exception:
            self._cancel_if_execution_not_started(run_id)
            self._request_manager.transition_request(
                request_id,
                "failed",
                error_code="execution_start_failed",
            )
            return self._to_result(request)

        if not start_result.accepted:
            self._cancel_if_execution_not_started(run_id)
            self._request_manager.transition_request(
                request_id,
                "failed",
                error_code=start_result.reason or "execution_start_rejected",
            )
            return self._to_result(request)

        self._request_manager.transition_request(
            request_id,
            "executing",
            run_id=run_id,
        )

        return self._to_result(request)


    def cancel_execution(self, request_id: str):
        """Request cancellation of an execution owned by this request."""

        if (
            self._coordinator is None
            or self._run_ownership is None
        ):
            raise RuntimeError(
                "Execution tracking is not configured."
            )

        request = self._request_manager.get_request(request_id)

        if request.status in {"completed", "failed", "cancelled"}:
            if not request.run_id:
                raise RuntimeError(
                    "Terminal execution request has no run_id."
                )
            return self._to_result(request)

        if request.status != "executing":
            raise ValueError(
                "The request is not executing."
            )

        if not request.run_id:
            raise RuntimeError(
                "Executing request has no run_id."
            )

        owner_session_id = self._run_ownership.resolve(
            request.run_id
        )

        if owner_session_id != request.session_id:
            raise PermissionError(
                "The request session does not own this execution."
            )

        return self._coordinator.cancel_execution(request.run_id)


    def refresh_execution(
        self,
        request_id: str,
    ) -> InteractionResult:
        """Refresh an executing request and return its interaction state."""

        self.refresh_execution_snapshot(request_id)
        return self._to_result(self._request_manager.get_request(request_id))

    def refresh_execution_snapshot(self, request_id: str):
        """Refresh an executing request and return the snapshot used."""


        if (
            self._coordinator is None
            or self._run_ownership is None
        ):
            raise RuntimeError(
                "Execution tracking is not configured."
            )

        request = self._request_manager.get_request(request_id)

        if request.status != "executing":
            raise ValueError(
                "The request is not executing."
            )

        if not request.run_id:
            raise RuntimeError(
                "Executing request has no run_id."
            )

        owner_session_id = self._run_ownership.resolve(
            request.run_id
        )

        if owner_session_id != request.session_id:
            raise PermissionError(
                "The request session does not own this execution."
            )

        # Query failures must not modify the request.
        snapshot = self._coordinator.get_execution(
            request.run_id
        )

        if snapshot.run_id != request.run_id:
            raise RuntimeError(
                "Coordinator returned a mismatched execution snapshot."
            )

        if snapshot.lifecycle in {
            "created",
            "starting",
            "running",
            "finalizing",
        }:
            return snapshot

        if snapshot.lifecycle != "finished":
            raise RuntimeError(
                f"Unsupported execution lifecycle: "
                f"{snapshot.lifecycle!r}."
            )

        if snapshot.result == "succeeded":
            execution = snapshot.execution

            if (
                execution is None
                or execution.status != "success"
                or not isinstance(execution.finished_at, datetime)
            ):
                raise RuntimeError(
                    "Successful execution snapshot is inconsistent."
                )

            self._request_manager.transition_request(
                request_id,
                "completed",
            )

        elif snapshot.result == "cancelled":
            self._request_manager.transition_request(
                request_id,
                "cancelled",
            )

        elif snapshot.result in {
            "failed",
            "initialization_failed",
        }:
            self._request_manager.transition_request(
                request_id,
                "failed",
                error_code=(
                    snapshot.failure_code or snapshot.result
                ),
            )

        else:
            raise RuntimeError(
                f"Unsupported terminal execution result: "
                f"{snapshot.result!r}."
            )

        return snapshot

    def get_execution_snapshot(self, request_id: str):
        """Return the immutable Coordinator view owned by this request."""

        if self._coordinator is None or self._run_ownership is None:
            raise RuntimeError("Execution tracking is not configured.")

        request = self._request_manager.get_request(request_id)
        if not request.run_id:
            raise ValueError("The request has no execution run.")

        owner_session_id = self._run_ownership.resolve(request.run_id)
        if owner_session_id != request.session_id:
            raise PermissionError(
                "The request session does not own this execution."
            )

        snapshot = self._coordinator.get_execution(request.run_id)
        if snapshot.run_id != request.run_id:
            raise RuntimeError(
                "Coordinator returned a mismatched execution snapshot."
            )
        return snapshot

    def _resolve_goal_information(
        self,
        interpretation: RequestInterpretation,
        request: InteractionRequest,
    ) -> tuple[
        str,
        RequestInterpretation | None,
        dict[tuple[str, str], object],
    ] | None:
        """Resolve declared goal information before catalog plan construction.

        Returns None for legacy goals, a pending/rejected outcome when
        resolution cannot continue, or resolved operation-parameter bindings.
        """
        if (
            self._information_resolver is None
            or interpretation.operation_id not in self._goal_definitions
        ):
            return None

        goal = self._goal_definitions[interpretation.operation_id]
        context = request.resolution_context
        if not context.requirements:
            explicitly_supplied = tuple(
                ResolvedInformation(
                    requirement_id=binding.requirement_id,
                    value=interpretation.parameters[binding.parameter_name],
                )
                for binding in goal.parameter_bindings
                if binding.parameter_name in interpretation.parameters
            )
            context = ResolutionContext(
                requirements=goal.information_requirements,
                resolved_information=explicitly_supplied,
            )

        result = self._information_resolver.resolve(
            goal.information_requirements,
            context,
        )
        if not isinstance(result, ResolutionResult):
            raise TypeError(
                "information_resolver must return a ResolutionResult."
            )

        if result.context.requirements != goal.information_requirements:
            raise ValueError(
                "Information resolver returned a context for different requirements."
            )
        for field_name in (
            "candidates",
            "selections",
            "resolved_information",
            "attempts",
        ):
            previous_values = getattr(context, field_name)
            returned_values = getattr(result.context, field_name)
            if any(item not in returned_values for item in previous_values):
                raise ValueError(
                    "Information resolver discarded existing resolution context "
                    f"entries from {field_name}."
                )
        self._request_manager.update_resolution_context(
            request.request_id,
            result.context,
        )

        if result.status in ("ambiguous", "needs_user_input"):
            question = result.question or result.message or (
                "Necesito que aclares la información solicitada."
            )
            self._request_manager.transition_request(
                request.request_id,
                "awaiting_parameters",
                interpretation=interpretation,
                missing_parameters=(),
                question=question,
                resolution_context=result.context,
            )
            return ("pending", None, {})

        if result.status == "unavailable":
            self._request_manager.transition_request(
                request.request_id,
                "rejected",
                interpretation=interpretation,
                resolution_context=result.context,
                error_code="information_unavailable",
            )
            return ("rejected", None, {})

        resolved_by_id = {
            item.requirement_id: item
            for item in result.context.resolved_information
        }
        missing = tuple(
            requirement.requirement_id
            for requirement in goal.information_requirements
            if requirement.required
            and requirement.requirement_id not in resolved_by_id
        )
        if missing:
            self._request_manager.transition_request(
                request.request_id,
                "awaiting_parameters",
                interpretation=interpretation,
                missing_parameters=(),
                question=(
                    "No pude resolver toda la información necesaria: "
                    + ", ".join(missing)
                ),
                resolution_context=result.context,
            )
            return ("pending", None, {})

        resolved_parameters = {}
        for binding in goal.parameter_bindings:
            information = resolved_by_id.get(binding.requirement_id)
            if information is None:
                continue
            resolved_parameters[
                (binding.operation_id, binding.parameter_name)
            ] = information.value

        return ("resolved", interpretation, resolved_parameters)

    def _cancel_if_execution_not_started(self, run_id: str) -> None:
        """Cancel only when the Coordinator confirms the run is still created."""

        try:
            execution = self._coordinator.get_execution(run_id)
            if execution.lifecycle == "created":
                self._coordinator.cancel_execution(run_id)
        except Exception:
            # Cleanup is best-effort; preserve the original start failure.
            pass

    @staticmethod
    def _build_missing_parameters_question(
        missing_parameters: tuple[str, ...],
    ) -> str:
        names = ", ".join(missing_parameters)
        return f"¿Podés indicar los siguientes parámetros: {names}?"

    @staticmethod
    def _to_result(request: InteractionRequest) -> InteractionResult:
        return InteractionResult(
            request_id=request.request_id,
            session_id=request.session_id,
            status=request.status,
            question=request.question,
            missing_parameters=request.missing_parameters,
            plan=request.plan,
            error_code=request.error_code,
        )

    def get_session(self, session_id: str):
        """Return an existing interaction session."""
        return self._request_manager.get_session(session_id)

    def get_request(self, request_id: str) -> InteractionRequest:
        """Return an existing interaction request."""
        return self._request_manager.get_request(request_id)

    def create_session(self) -> Session:
        """Create a new interaction session."""
        return self._request_manager.create_session()

    def describe_plan(
        self,
        plan: Plan | None,
    ) -> tuple[OperationDefinition, ...] | None:
        """Return catalog descriptions for a plan, when available."""

        if plan is None:
            return None

        return self._catalog_resolver.describe_plan(plan)
