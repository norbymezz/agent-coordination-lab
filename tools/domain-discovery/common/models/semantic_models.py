from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from common.models.domain_models import (
    EvidenceReference,
    _normalize_tuple,
    _require_non_empty,
    _validate_unique_ids,
)


@dataclass(frozen=True)
class SemanticParameter:
    parameter_id: str
    name: str
    description: str
    value_type: Optional[str] = None
    required: bool = False
    default_value: Optional[str] = None
    evidence: Tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.parameter_id, "parameter_id")
        _require_non_empty(self.name, "parameter name")
        _require_non_empty(self.description, "parameter description")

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
class SemanticConcept:
    concept_id: str
    name: str
    description: str
    category: str
    evidence: Tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.concept_id, "concept_id")
        _require_non_empty(self.name, "concept name")
        _require_non_empty(self.description, "concept description")
        _require_non_empty(self.category, "concept category")

        object.__setattr__(
            self,
            "evidence",
            _normalize_tuple(
                self.evidence,
                "concept evidence",
                EvidenceReference,
            ),
        )


@dataclass(frozen=True)
class SemanticAction:
    action_id: str
    name: str
    description: str
    parameters: Tuple[SemanticParameter, ...] = ()
    input_concept_ids: Tuple[str, ...] = ()
    output_concept_ids: Tuple[str, ...] = ()
    technical_entity_refs: Tuple[str, ...] = ()
    technical_member_refs: Tuple[str, ...] = ()
    evidence: Tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.action_id, "action_id")
        _require_non_empty(self.name, "action name")
        _require_non_empty(self.description, "action description")

        object.__setattr__(
            self,
            "parameters",
            _normalize_tuple(
                self.parameters,
                "action parameters",
                SemanticParameter,
            ),
        )

        for field_name in (
            "input_concept_ids",
            "output_concept_ids",
            "technical_entity_refs",
            "technical_member_refs",
        ):
            values = getattr(self, field_name)

            if not isinstance(values, (tuple, list)):
                raise TypeError(field_name + " must be a tuple or list")

            values = tuple(values)

            for value in values:
                _require_non_empty(value, field_name)

            object.__setattr__(self, field_name, values)

        object.__setattr__(
            self,
            "evidence",
            _normalize_tuple(
                self.evidence,
                "action evidence",
                EvidenceReference,
            ),
        )

        _validate_unique_ids(
            tuple(parameter.parameter_id for parameter in self.parameters),
            "parameter_id",
        )


@dataclass(frozen=True)
class SemanticRelation:
    relation_id: str
    source_id: str
    target_id: str
    relation_type: str
    description: Optional[str] = None
    evidence: Tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.relation_id, "relation_id")
        _require_non_empty(self.source_id, "source_id")
        _require_non_empty(self.target_id, "target_id")
        _require_non_empty(self.relation_type, "relation_type")

        object.__setattr__(
            self,
            "evidence",
            _normalize_tuple(
                self.evidence,
                "relation evidence",
                EvidenceReference,
            ),
        )


@dataclass(frozen=True)
class SemanticModel:
    domain_id: str
    generated_at: str
    concepts: Tuple[SemanticConcept, ...] = ()
    actions: Tuple[SemanticAction, ...] = ()
    relations: Tuple[SemanticRelation, ...] = ()
    schema_version: str = "1.0"

    def __post_init__(self) -> None:
        _require_non_empty(self.domain_id, "domain_id")
        _require_non_empty(self.generated_at, "generated_at")
        _require_non_empty(self.schema_version, "schema_version")

        object.__setattr__(
            self,
            "concepts",
            _normalize_tuple(
                self.concepts,
                "concepts",
                SemanticConcept,
            ),
        )
        object.__setattr__(
            self,
            "actions",
            _normalize_tuple(
                self.actions,
                "actions",
                SemanticAction,
            ),
        )
        object.__setattr__(
            self,
            "relations",
            _normalize_tuple(
                self.relations,
                "relations",
                SemanticRelation,
            ),
        )

        concept_ids = tuple(
            concept.concept_id for concept in self.concepts
        )
        action_ids = tuple(
            action.action_id for action in self.actions
        )
        relation_ids = tuple(
            relation.relation_id for relation in self.relations
        )

        _validate_unique_ids(concept_ids, "concept_id")
        _validate_unique_ids(action_ids, "action_id")
        _validate_unique_ids(relation_ids, "relation_id")

        node_ids = set(concept_ids) | set(action_ids)

        if len(node_ids) != len(concept_ids) + len(action_ids):
            raise ValueError(
                "Concept and action identifiers must be distinct"
            )

        available_concepts = set(concept_ids)

        for action in self.actions:
            for concept_id in (
                action.input_concept_ids + action.output_concept_ids
            ):
                if concept_id not in available_concepts:
                    raise ValueError(
                        "Unknown concept referenced by action: "
                        + concept_id
                    )

        for relation in self.relations:
            if relation.source_id not in node_ids:
                raise ValueError(
                    "Unknown semantic relation source: "
                    + relation.source_id
                )

            if relation.target_id not in node_ids:
                raise ValueError(
                    "Unknown semantic relation target: "
                    + relation.target_id
                )
