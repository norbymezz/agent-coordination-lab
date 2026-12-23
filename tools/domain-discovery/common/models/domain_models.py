from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Optional, Tuple
import json
import math

def _require_non_empty(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(field_name + " cannot be empty")


def _normalize_tuple(value, field_name: str, expected_type):
    """Normalize a collection to a tuple and validate its elements."""

    if not isinstance(value, (tuple, list)):
        raise TypeError(field_name + " must be a tuple or list")

    result = tuple(value)

    if not all(isinstance(item, expected_type) for item in result):
        raise TypeError(
            field_name + " contains an invalid element type"
        )

    return result


def _validate_unique_ids(
    identifiers: Tuple[str, ...],
    field_name: str,
) -> None:
    for identifier in identifiers:
        _require_non_empty(identifier, field_name)

    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Duplicate " + field_name)


@dataclass(frozen=True)
class SourceReference:
    """Identifies a technical source used during discovery."""

    source_id: str
    uri: str
    title: str
    media_type: Optional[str] = None

    def __post_init__(self) -> None:
        _require_non_empty(self.source_id, "source_id")
        _require_non_empty(self.uri, "uri")
        _require_non_empty(self.title, "title")


@dataclass(frozen=True)
class EvidenceReference:
    """Points to evidence supporting a discovered fact."""

    source_id: str
    locator: str
    excerpt: Optional[str] = None

    def __post_init__(self) -> None:
        _require_non_empty(self.source_id, "source_id")
        _require_non_empty(self.locator, "locator")


@dataclass(frozen=True)
class TechnicalParameter:
    parameter_id: str
    name: str
    type_name: Optional[str] = None
    required: bool = False
    description: Optional[str] = None
    evidence: Tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.parameter_id, "parameter_id")
        _require_non_empty(self.name, "parameter name")

        object.__setattr__(
            self,
            "evidence",
            _normalize_tuple(
                self.evidence,
                "parameter evidence",
                EvidenceReference,
            ),
        )

@dataclass(frozen=True)
class TechnicalAttribute:
    """Describes a concrete scalar attribute of a technical entity."""

    attribute_id: str
    name: str
    value: object
    value_type: Optional[str] = None
    evidence: Tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.attribute_id, "attribute_id")
        _require_non_empty(self.name, "attribute name")

        if self.value is not None and type(self.value) not in (
            str, int, float, bool
        ):
            raise TypeError(
                "attribute value must be a JSON scalar"
            )

        if isinstance(self.value, float) and not math.isfinite(self.value):
            raise ValueError(
                "attribute value must be a finite number"
            )

        object.__setattr__(
            self,
            "evidence",
            _normalize_tuple(
                self.evidence,
                "attribute evidence",
                EvidenceReference,
            ),
        )

@dataclass(frozen=True)
class TechnicalMember:
    member_id: str
    name: str
    kind: str
    description: Optional[str] = None
    value_type: Optional[str] = None
    parameters: Tuple[TechnicalParameter, ...] = ()
    return_type: Optional[str] = None
    evidence: Tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.member_id, "member_id")
        _require_non_empty(self.name, "member name")
        _require_non_empty(self.kind, "member kind")

        object.__setattr__(
            self,
            "parameters",
            _normalize_tuple(
                self.parameters,
                "member parameters",
                TechnicalParameter,
            ),
        )
        object.__setattr__(
            self,
            "evidence",
            _normalize_tuple(
                self.evidence,
                "member evidence",
                EvidenceReference,
            ),
        )

        _validate_unique_ids(
            tuple(parameter.parameter_id for parameter in self.parameters),
            "parameter_id",
        )


@dataclass(frozen=True)
class TechnicalEntity:
    entity_id: str
    name: str
    kind: str
    description: Optional[str] = None
    members: Tuple[TechnicalMember, ...] = ()
    evidence: Tuple[EvidenceReference, ...] = ()
    attributes: Tuple[TechnicalAttribute, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.entity_id, "entity_id")
        _require_non_empty(self.name, "entity name")
        _require_non_empty(self.kind, "entity kind")

        object.__setattr__(
            self,
            "members",
            _normalize_tuple(
                self.members,
                "entity members",
                TechnicalMember,
            ),
        )
        object.__setattr__(
            self,
            "evidence",
            _normalize_tuple(
                self.evidence,
                "entity evidence",
                EvidenceReference,
            ),
        )

        _validate_unique_ids(
            tuple(member.member_id for member in self.members),
            "member_id",
        )

        object.__setattr__(
            self,
            "attributes",
            _normalize_tuple(
                self.attributes,
                "entity attributes",
                TechnicalAttribute,
            ),
        )
        _validate_unique_ids(
            tuple(attribute.attribute_id for attribute in self.attributes),
            "attribute_id",
        )


@dataclass(frozen=True)
class TechnicalRelationship:
    relationship_id: str
    source_entity_id: str
    target_entity_id: str
    relationship_type: str
    description: Optional[str] = None
    implementation_flags: Optional[Tuple[str, ...]] = None
    source_index: Optional[int] = None
    implementation_index: Optional[int] = None
    evidence: Tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.relationship_id, "relationship_id")
        _require_non_empty(self.source_entity_id, "source_entity_id")
        _require_non_empty(self.target_entity_id, "target_entity_id")
        _require_non_empty(self.relationship_type, "relationship_type")

        if self.implementation_flags is not None:
            object.__setattr__(
                self,
                "implementation_flags",
                _normalize_tuple(
                    self.implementation_flags,
                    "implementation_flags",
                    str,
                ),
            )

        for field_name in ("source_index", "implementation_index"):
            value = getattr(self, field_name)
            if value is not None and (
                not isinstance(value, int) or isinstance(value, bool)
            ):
                raise TypeError(field_name + " must be an integer or None")

        object.__setattr__(
            self,
            "evidence",
            _normalize_tuple(
                self.evidence,
                "relationship evidence",
                EvidenceReference,
            ),
        )


@dataclass(frozen=True)
class TechnicalModel:
    domain_id: str
    generated_at: str
    sources: Tuple[SourceReference, ...] = ()
    entities: Tuple[TechnicalEntity, ...] = ()
    relationships: Tuple[TechnicalRelationship, ...] = ()
    schema_version: str = "1.0"

    def __post_init__(self) -> None:
        _require_non_empty(self.domain_id, "domain_id")
        _require_non_empty(self.generated_at, "generated_at")
        _require_non_empty(self.schema_version, "schema_version")

        object.__setattr__(
            self,
            "sources",
            _normalize_tuple(
                self.sources,
                "sources",
                SourceReference,
            ),
        )
        object.__setattr__(
            self,
            "entities",
            _normalize_tuple(
                self.entities,
                "entities",
                TechnicalEntity,
            ),
        )
        object.__setattr__(
            self,
            "relationships",
            _normalize_tuple(
                self.relationships,
                "relationships",
                TechnicalRelationship,
            ),
        )

        _validate_unique_ids(
            tuple(source.source_id for source in self.sources),
            "source_id",
        )
        _validate_unique_ids(
            tuple(entity.entity_id for entity in self.entities),
            "entity_id",
        )
        _validate_unique_ids(
            tuple(
                relationship.relationship_id
                for relationship in self.relationships
            ),
            "relationship_id",
        )

        entity_ids = {entity.entity_id for entity in self.entities}

        for relationship in self.relationships:
            if relationship.source_entity_id not in entity_ids:
                raise ValueError(
                    "Unknown source entity: "
                    + relationship.source_entity_id
                )

            if relationship.target_entity_id not in entity_ids:
                raise ValueError(
                    "Unknown target entity: "
                    + relationship.target_entity_id
                )

        source_ids = {source.source_id for source in self.sources}

        for evidence in self._all_evidence():
            if evidence.source_id not in source_ids:
                raise ValueError(
                    "Unknown evidence source: " + evidence.source_id
                )

    def _all_evidence(self) -> Tuple[EvidenceReference, ...]:
        evidence = []

        for entity in self.entities:
            evidence.extend(entity.evidence)

            for attribute in entity.attributes:
                evidence.extend(attribute.evidence)

            for member in entity.members:
                evidence.extend(member.evidence)

                for parameter in member.parameters:
                    evidence.extend(parameter.evidence)

        for relationship in self.relationships:
            evidence.extend(relationship.evidence)

        return tuple(evidence)


def _normalize_json_value(value):
    """Convert immutable model collections into JSON-compatible values."""

    if isinstance(value, dict):
        return {
            key: _normalize_json_value(item)
            for key, item in value.items()
        }

    if isinstance(value, (tuple, list)):
        return [
            _normalize_json_value(item)
            for item in value
        ]

    return value


def to_dict(value):
    """Convert a domain dataclass into JSON-compatible data."""

    return _normalize_json_value(asdict(value))


def to_json(value, *, indent: int = 2) -> str:
    """Serialize a domain model as JSON."""

    return json.dumps(
        to_dict(value),
        ensure_ascii=False,
        indent=indent,
    )


@dataclass(frozen=True)
class TechnicalMemberReference:
    """Identifies a technical member within its owning entity."""

    entity_id: str
    member_id: str

    def __post_init__(self) -> None:
        _require_non_empty(self.entity_id, "entity_id")
        _require_non_empty(self.member_id, "member_id")
