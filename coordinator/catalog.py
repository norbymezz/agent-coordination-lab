"""Typed definitions for semantic operations in the authoritative catalog.

Catalog models describe operation contracts. They do not select, invoke, or
assess the runtime availability of implementations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


DataType = Literal["string", "integer", "number", "boolean", "object", "array"]


@dataclass(frozen=True)
class ParameterDefinition:
    """One admitted input parameter of an operation."""

    name: str
    data_type: DataType
    required: bool
    description: str


@dataclass(frozen=True)
class FieldDefinition:
    """One field in an operation's expected result."""

    name: str
    data_type: DataType
    required: bool
    description: str


@dataclass(frozen=True)
class ResultSchema:
    """Typed description of the expected operation result."""

    fields: list[FieldDefinition] = field(default_factory=list)


@dataclass(frozen=True)
class ConditionDefinition:
    """A declarative condition that must hold before execution."""

    description: str


@dataclass(frozen=True)
class Preconditions:
    """Conditions grouped by the context in which they apply."""

    environment: list[ConditionDefinition] = field(default_factory=list)
    resources: list[ConditionDefinition] = field(default_factory=list)
    application: list[ConditionDefinition] = field(default_factory=list)


@dataclass(frozen=True)
class EffectDefinition:
    """A declared effect and its scope and lifecycle characteristics."""

    description: str
    scope: str
    persistence: str
    reversibility: str


@dataclass(frozen=True)
class Effects:
    """Potential effects grouped by the kind of state they affect."""

    state_changes: list[EffectDefinition] = field(default_factory=list)
    resource_changes: list[EffectDefinition] = field(default_factory=list)
    external_effects: list[EffectDefinition] = field(default_factory=list)


@dataclass(frozen=True)
class AuthorizationRequirement:
    """A permission or authorization condition applicable to an operation."""

    description: str


@dataclass(frozen=True)
class ImplementationReference:
    """Identifier of a concrete implementation candidate."""

    implementation_id: str


@dataclass(frozen=True)
class VerificationDefinition:
    """Declarative criteria, evidence, and scope for verifying an operation."""

    criteria: list[str]
    evidence: list[str]
    scope: str


@dataclass(frozen=True)
class OperationDefinition:
    """Authoritative semantic contract for one catalog operation."""

    operation_id: str
    description: str
    parameters: list[ParameterDefinition]
    required_capabilities: list[str]
    result_schema: ResultSchema
    preconditions: Preconditions
    effects: Effects
    authorization_requirements: list[AuthorizationRequirement]
    implementations: list[ImplementationReference]
    verification: VerificationDefinition
