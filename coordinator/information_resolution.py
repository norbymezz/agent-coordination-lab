"""Models and interface for resolving information required by a goal.

Information resolution is deliberately separate from language interpretation,
operation catalog resolution, and plan construction. These types describe the
information being sought and preserve the evidence gathered while resolving it.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal, Mapping


ResolutionStatus = Literal[
    "resolved",
    "ambiguous",
    "unavailable",
    "needs_user_input",
]


def _require_non_empty_string(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")


def _immutable_mapping(value: Mapping[str, Any], field_name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{field_name} must be a mapping.")
    return MappingProxyType(dict(value))


@dataclass(frozen=True)
class InformationRequirement:
    """Information a goal needs, expressed independently of operation parameters."""

    requirement_id: str
    description: str
    kind: str
    constraints: Mapping[str, Any] = field(default_factory=dict)
    required: bool = True

    def __post_init__(self) -> None:
        _require_non_empty_string(self.requirement_id, "requirement_id")
        _require_non_empty_string(self.description, "description")
        _require_non_empty_string(self.kind, "kind")
        if not isinstance(self.required, bool):
            raise TypeError("required must be a boolean.")
        object.__setattr__(
            self, "constraints", _immutable_mapping(self.constraints, "constraints")
        )


@dataclass(frozen=True)
class GoalParameterBinding:
    """Map resolved goal information to one operation parameter."""

    requirement_id: str
    operation_id: str
    parameter_name: str

    def __post_init__(self) -> None:
        _require_non_empty_string(self.requirement_id, "requirement_id")
        _require_non_empty_string(self.operation_id, "operation_id")
        _require_non_empty_string(self.parameter_name, "parameter_name")


@dataclass(frozen=True)
class GoalDefinition:
    """Minimal declarative description of a goal and its information needs."""

    goal_id: str
    description: str
    information_requirements: tuple[InformationRequirement, ...]
    parameter_bindings: tuple[GoalParameterBinding, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty_string(self.goal_id, "goal_id")
        _require_non_empty_string(self.description, "description")
        requirements = tuple(self.information_requirements)
        if not all(isinstance(item, InformationRequirement) for item in requirements):
            raise TypeError(
                "information_requirements must contain InformationRequirement values."
            )
        identifiers = [item.requirement_id for item in requirements]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Information requirement identifiers must be unique.")

        bindings = tuple(self.parameter_bindings)
        if not all(isinstance(item, GoalParameterBinding) for item in bindings):
            raise TypeError(
                "parameter_bindings must contain GoalParameterBinding values."
            )
        known_requirements = set(identifiers)
        if any(item.requirement_id not in known_requirements for item in bindings):
            raise ValueError("A parameter binding refers to an unknown requirement.")
        targets = [
            (item.operation_id, item.parameter_name) for item in bindings
        ]
        if len(targets) != len(set(targets)):
            raise ValueError("An operation parameter can have only one binding.")

        object.__setattr__(self, "information_requirements", requirements)
        object.__setattr__(self, "parameter_bindings", bindings)


@dataclass(frozen=True)
class ResourceReference:
    """Stable typed identity for a resource discovered during resolution.

    The identifier is owned by the resource provider. It need not be a file
    path; provider-specific details can be retained in metadata.
    """

    resource_type: str
    resource_id: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_non_empty_string(self.resource_type, "resource_type")
        _require_non_empty_string(self.resource_id, "resource_id")
        object.__setattr__(
            self, "metadata", _immutable_mapping(self.metadata, "metadata")
        )


@dataclass(frozen=True)
class ResolvedInformation:
    """A value satisfying one information requirement."""

    requirement_id: str
    value: Any
    resource_reference: ResourceReference | None = None

    def __post_init__(self) -> None:
        _require_non_empty_string(self.requirement_id, "requirement_id")
        if self.resource_reference is not None and not isinstance(
            self.resource_reference, ResourceReference
        ):
            raise TypeError("resource_reference must be a ResourceReference or None.")


@dataclass(frozen=True)
class ResolutionCandidate:
    """One candidate resource that may satisfy an information requirement."""

    requirement_id: str
    resource_reference: ResourceReference
    description: str = ""

    def __post_init__(self) -> None:
        _require_non_empty_string(self.requirement_id, "requirement_id")
        if not isinstance(self.resource_reference, ResourceReference):
            raise TypeError("resource_reference must be a ResourceReference.")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string.")


@dataclass(frozen=True)
class ResolutionSelection:
    """A user or policy selection of a previously identified candidate."""

    requirement_id: str
    resource_reference: ResourceReference

    def __post_init__(self) -> None:
        _require_non_empty_string(self.requirement_id, "requirement_id")
        if not isinstance(self.resource_reference, ResourceReference):
            raise TypeError("resource_reference must be a ResourceReference.")


@dataclass(frozen=True)
class ResolutionAttempt:
    """A compact record of an attempt to satisfy one requirement."""

    requirement_id: str
    status: ResolutionStatus
    message: str = ""

    def __post_init__(self) -> None:
        _require_non_empty_string(self.requirement_id, "requirement_id")
        if self.status not in (
            "resolved", "ambiguous", "unavailable", "needs_user_input"
        ):
            raise ValueError("Unsupported resolution attempt status.")
        if not isinstance(self.message, str):
            raise TypeError("message must be a string.")


@dataclass(frozen=True)
class ResolutionContext:
    """Accumulated information and evidence for one request's resolution."""

    requirements: tuple[InformationRequirement, ...] = ()
    resolved_information: tuple[ResolvedInformation, ...] = ()
    candidates: tuple[ResolutionCandidate, ...] = ()
    selections: tuple[ResolutionSelection, ...] = ()
    attempts: tuple[ResolutionAttempt, ...] = ()

    def __post_init__(self) -> None:
        requirements = tuple(self.requirements)
        resolved = tuple(self.resolved_information)
        candidates = tuple(self.candidates)
        selections = tuple(self.selections)
        attempts = tuple(self.attempts)

        expected_types = (
            (requirements, InformationRequirement, "requirements"),
            (resolved, ResolvedInformation, "resolved_information"),
            (candidates, ResolutionCandidate, "candidates"),
            (selections, ResolutionSelection, "selections"),
            (attempts, ResolutionAttempt, "attempts"),
        )
        for values, expected_type, field_name in expected_types:
            if not all(isinstance(item, expected_type) for item in values):
                raise TypeError(f"{field_name} contains an invalid value.")

        requirement_ids = [item.requirement_id for item in requirements]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("Context requirement identifiers must be unique.")

        known_ids = set(requirement_ids)
        if known_ids:
            for field_name, values in (
                ("resolved_information", resolved),
                ("candidates", candidates),
                ("selections", selections),
                ("attempts", attempts),
            ):
                if any(item.requirement_id not in known_ids for item in values):
                    raise ValueError(
                        f"{field_name} refers to an unknown information requirement."
                    )

        if len({item.requirement_id for item in resolved}) != len(resolved):
            raise ValueError("A requirement can have only one resolved value.")
        if len({item.requirement_id for item in selections}) != len(selections):
            raise ValueError("A requirement can have only one active selection.")

        object.__setattr__(self, "requirements", requirements)
        object.__setattr__(self, "resolved_information", resolved)
        object.__setattr__(self, "candidates", candidates)
        object.__setattr__(self, "selections", selections)
        object.__setattr__(self, "attempts", attempts)


@dataclass(frozen=True)
class ResolutionResult:
    """Outcome of an information-resolution pass and its updated context."""

    status: ResolutionStatus
    context: ResolutionContext
    question: str | None = None
    message: str | None = None

    def __post_init__(self) -> None:
        if self.status not in (
            "resolved", "ambiguous", "unavailable", "needs_user_input"
        ):
            raise ValueError("Unsupported resolution status.")
        if not isinstance(self.context, ResolutionContext):
            raise TypeError("context must be a ResolutionContext.")
        if self.question is not None:
            _require_non_empty_string(self.question, "question")
        if self.message is not None:
            _require_non_empty_string(self.message, "message")


class InformationResolver(ABC):
    """Resolve goal information requirements using available capabilities.

    Implementations may search for resources, inspect context, or use other
    specialized capabilities. They must not interpret user language, build
    execution plans, or approve execution.
    """

    @abstractmethod
    def resolve(
        self,
        requirements: tuple[InformationRequirement, ...],
        context: ResolutionContext,
    ) -> ResolutionResult:
        """Attempt to satisfy requirements and return the updated context."""
        raise NotImplementedError
