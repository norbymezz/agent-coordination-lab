"""Typed definitions for semantic operations in the authoritative catalog.

Catalog models describe operation contracts. They do not select, invoke, or
assess the runtime availability of implementations.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal, Mapping


DataType = Literal["string", "integer", "number", "boolean", "object", "array"]
_VERIFICATION_CRITERION_ID = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")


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

    condition_id: str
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

    requirement_id: str
    description: str
    consent_required: bool

    def __post_init__(self) -> None:
        if not isinstance(self.consent_required, bool):
            raise TypeError("consent_required must be a boolean.")


@dataclass(frozen=True)
class ImplementationReference:
    """Identifier of a concrete implementation candidate."""

    implementation_id: str


@dataclass(frozen=True, slots=True)
class VerificationCriterion:
    """One independently assessable criterion with a stable identifier."""

    criterion_id: str
    description: str

    def __post_init__(self) -> None:
        if not isinstance(self.criterion_id, str) or not _VERIFICATION_CRITERION_ID.fullmatch(self.criterion_id):
            raise ValueError("criterion_id must be a stable safe identifier.")
        if not isinstance(self.description, str) or not self.description.strip():
            raise ValueError("criterion description must be a non-empty string.")


@dataclass(frozen=True)
class VerificationDefinition:
    """Declarative criteria, evidence, and scope for verifying an operation."""

    criteria: tuple[VerificationCriterion, ...]
    evidence: tuple[str, ...]
    scope: str

    def __post_init__(self) -> None:
        criteria = tuple(self.criteria)
        if not criteria:
            raise ValueError("verification criteria must not be empty.")
        if not all(isinstance(item, VerificationCriterion) for item in criteria):
            raise TypeError("criteria must contain VerificationCriterion values.")
        identifiers = [item.criterion_id for item in criteria]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Verification criterion identifiers must be unique.")
        evidence = tuple(self.evidence)
        if not all(isinstance(item, str) and item.strip() for item in evidence):
            raise ValueError("evidence must contain non-empty strings.")
        if not isinstance(self.scope, str) or not self.scope.strip():
            raise ValueError("scope must be a non-empty string.")
        object.__setattr__(self, "criteria", criteria)
        object.__setattr__(self, "evidence", evidence)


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


OPERATION_CATALOG: Mapping[str, OperationDefinition] = MappingProxyType(
    {
        "create_slide_from_text": OperationDefinition(
            operation_id="create_slide_from_text",
            description=(
                "Create one PowerPoint slide from structured content produced "
                "by a preceding content-extraction operation."
            ),
            parameters=[
                ParameterDefinition(
                    name="content",
                    data_type="object",
                    required=True,
                    description="Structured slide content returned by extract_slide_content.",
                ),
                ParameterDefinition(
                    name="output_path",
                    data_type="string",
                    required=True,
                    description="Destination path for the new .pptx file. Existing files are not overwritten.",
                ),
            ],
            required_capabilities=[
                "powerpoint_slide_creation",
                "pptx_artifact_verification",
            ],
            result_schema=ResultSchema(
                fields=[
                    FieldDefinition(
                        name="output_path",
                        data_type="string",
                        required=True,
                        description="Absolute path of the created PowerPoint file.",
                    ),
                    FieldDefinition(
                        name="output_size_bytes",
                        data_type="integer",
                        required=True,
                        description="Size of the saved PowerPoint file in bytes.",
                    ),
                ]
            ),
            preconditions=Preconditions(
                environment=[
                    ConditionDefinition(
                        condition_id="windows_com_automation",
                        description="The execution environment is Windows and has Python COM automation support.",
                    )
                ],
                resources=[
                    ConditionDefinition(
                        condition_id="destination_file_absent",
                        description="The destination file does not already exist.",
                    ),
                    ConditionDefinition(
                        condition_id="destination_parent_writable",
                        description="The destination parent directory can be created or written.",
                    ),
                ],
                application=[
                    ConditionDefinition(
                        condition_id="powerpoint_com_available",
                        description="Microsoft PowerPoint is installed and available for COM automation.",
                    )
                ],
            ),
            effects=Effects(
                state_changes=[
                    EffectDefinition(
                        description=(
                            "A new presentation is created and displayed in an "
                            "isolated PowerPoint instance."
                        ),
                        scope="The PowerPoint application instance used for this operation.",
                        persistence="The presentation remains open after the file is saved.",
                        reversibility=(
                            "The presentation can be closed by the user; this does not "
                            "remove the saved file."
                        ),
                    )
                ],
                resource_changes=[
                    EffectDefinition(
                        description="Create a new .pptx file at the requested destination.",
                        scope="The output file and, if necessary, its parent directory.",
                        persistence="The saved file persists after the operation completes.",
                        reversibility="The output file can be deleted; a created directory may remain.",
                    )
                ],
            ),
            authorization_requirements=[
                AuthorizationRequirement(
                    requirement_id="destination_write",
                    description="The user or calling process is authorized to create the destination PowerPoint file.",
                    consent_required=True,
                )
            ],
            implementations=[
                ImplementationReference("fixed_http_agent_workflow")
            ],
            verification=VerificationDefinition(
                criteria=(
                    VerificationCriterion(
                        "output_file_non_empty",
                        "The output file exists and is non-empty.",
                    ),
                    VerificationCriterion(
                        "pptx_package_integrity",
                        "The PowerPoint package has valid ZIP integrity and required OOXML structure.",
                    ),
                    VerificationCriterion(
                        "single_slide",
                        "The presentation contains exactly one slide.",
                    ),
                    VerificationCriterion(
                        "slide_content_matches",
                        "The slide title and body match the content extracted from the source file.",
                    ),
                ),
                evidence=(
                    "The saved .pptx artifact.",
                    "The independent Verification Agent result and its individual checks.",
                ),
                scope=(
                    "Verifies the saved artifact's package structure, slide count, title, "
                    "and body text. Does not verify visual rendering, layout fidelity, "
                    "or the live PowerPoint window state."
                ),
            ),
        ),
        "extract_slide_content": OperationDefinition(
            operation_id="extract_slide_content",
            description=(
                "Read a local UTF-8 text file and return structured slide content: "
                "title, summary, and key points."
            ),
            parameters=[
                ParameterDefinition(
                    name="input_path",
                    data_type="string",
                    required=True,
                    description="Path to the source UTF-8 text file.",
                ),
            ],
            required_capabilities=["text_content_extraction"],
            result_schema=ResultSchema(
                fields=[
                    FieldDefinition(
                        name="content",
                        data_type="object",
                        required=True,
                        description="Structured title, summary, and key points extracted from the source.",
                    ),
                    FieldDefinition(
                        name="input_path",
                        data_type="string",
                        required=True,
                        description="Absolute path of the source text file.",
                    ),
                ]
            ),
            preconditions=Preconditions(
                resources=[
                    ConditionDefinition(
                        condition_id="source_file_readable",
                        description="The source text file exists and is readable.",
                    )
                ]
            ),
            effects=Effects(),
            authorization_requirements=[
                AuthorizationRequirement(
                    requirement_id="source_read",
                    description="The user or calling process is authorized to read the source text file.",
                    consent_required=True,
                )
            ],
            implementations=[ImplementationReference("fixed_http_agent_workflow")],
            verification=VerificationDefinition(
                criteria=(
                    VerificationCriterion(
                        "content_schema_valid",
                        "The extracted content contains a non-empty title, a summary string, and a list of string key points.",
                    ),
                ),
                evidence=("The structured result returned by the Content Agent.",),
                scope="Validates the structured extraction result; does not verify semantic fidelity to the source.",
            ),
        )
    }
)


def get_operation_definition(operation_id: str) -> OperationDefinition | None:
    """Return a catalog definition, or None when the identifier is unknown."""
    return OPERATION_CATALOG.get(operation_id)
