from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from common.models.domain_models import (
    EvidenceReference,
    TechnicalMemberReference,
    TechnicalModel,
    _normalize_tuple,
    _require_non_empty,
    _validate_unique_ids,
)

@dataclass(frozen=True)
class SemanticInterpretationRule:
    rule_id: str
    description: str

    def __post_init__(self) -> None:
        _require_non_empty(self.rule_id, "rule_id")
        _require_non_empty(self.description, "rule description")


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
    technical_entity_refs: Tuple[str, ...] = ()
    interpretation_rule_refs: Tuple[str, ...] = ()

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

        for field_name in (
            "technical_entity_refs",
            "interpretation_rule_refs",
        ):
            values = getattr(self, field_name)

            if not isinstance(values, (tuple, list)):
                raise TypeError(
                    field_name + " must be a tuple or list"
                )

            values = tuple(values)

            for value in values:
                _require_non_empty(value, field_name)

            _validate_unique_ids(values, field_name)

            object.__setattr__(self, field_name, values)

@dataclass(frozen=True)
class SemanticAction:
    """
    Represents a domain-level action with independent functional meaning.

    A semantic action describes what can be done within a domain,
    independently of the technical mechanisms used to perform it.

    It may involve multiple technical entities and members.
    It is a candidate for an operational proposal, not an
    executable operation or an implementation procedure.
    """
    action_id: str
    name: str
    description: str
    parameters: Tuple[SemanticParameter, ...] = ()
    input_concept_ids: Tuple[str, ...] = ()
    output_concept_ids: Tuple[str, ...] = ()
    technical_entity_refs: Tuple[str, ...] = ()
    technical_member_refs: Tuple[TechnicalMemberReference, ...] = ()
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
            "technical_member_refs",
            _normalize_tuple(
                self.technical_member_refs,
                "technical_member_refs",
                TechnicalMemberReference,
            ),
        )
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
    technical_relationship_refs: Tuple[str, ...] = ()
    interpretation_rule_refs: Tuple[str, ...] = ()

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

        for field_name in (
            "technical_relationship_refs",
            "interpretation_rule_refs",
        ):
            values = getattr(self, field_name)

            if not isinstance(values, (tuple, list)):
                raise TypeError(
                    field_name + " must be a tuple or list"
                )

            values = tuple(values)

            for value in values:
                _require_non_empty(value, field_name)

            _validate_unique_ids(values, field_name)

            object.__setattr__(self, field_name, values)

@dataclass(frozen=True)
class SemanticModel:
    domain_id: str
    generated_at: str
    concepts: Tuple[SemanticConcept, ...] = ()
    actions: Tuple[SemanticAction, ...] = ()
    relations: Tuple[SemanticRelation, ...] = ()
    schema_version: str = "1.0"
    interpretation_rules: Tuple[SemanticInterpretationRule, ...] = ()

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

        object.__setattr__(
            self,
            "interpretation_rules",
            _normalize_tuple(
                self.interpretation_rules,
                "interpretation_rules",
                SemanticInterpretationRule,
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
        rule_ids = tuple(
            rule.rule_id for rule in self.interpretation_rules
        )

        _validate_unique_ids(concept_ids, "concept_id")
        _validate_unique_ids(action_ids, "action_id")
        _validate_unique_ids(relation_ids, "relation_id")
        _validate_unique_ids(rule_ids, "rule_id")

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

        available_rules = set(rule_ids)

        for concept in self.concepts:
            for rule_id in concept.interpretation_rule_refs:
                if rule_id not in available_rules:
                    raise ValueError(
                        "Unknown interpretation rule referenced: "
                        + rule_id
                    )

        for relation in self.relations:
            for rule_id in relation.interpretation_rule_refs:
                if rule_id not in available_rules:
                    raise ValueError(
                        "Unknown interpretation rule referenced: "
                        + rule_id
                    )

    def validate_against(
        self,
        technical_model: TechnicalModel,
    ) -> None:
        if not isinstance(technical_model, TechnicalModel):
            raise TypeError(
                "technical_model must be a TechnicalModel"
            )

        if self.domain_id != technical_model.domain_id:
            raise ValueError(
                "Semantic and technical model domains do not match"
            )

        technical_entities = {
            entity.entity_id: entity
            for entity in technical_model.entities
        }

        technical_members_by_entity = {
            entity.entity_id: {
                member.member_id
                for member in entity.members
            }
            for entity in technical_model.entities
        }

        technical_relationships = {
            relationship.relationship_id: relationship
            for relationship in technical_model.relationships
        }

        available_sources = {
            source.source_id
            for source in technical_model.sources
        }

        semantic_concepts = {
            concept.concept_id: concept
            for concept in self.concepts
        }

        # Validate concept references.

        for concept in self.concepts:

            if not concept.technical_entity_refs:
                raise ValueError(
                    "Semantic concept has no technical entity references: "
                    + concept.concept_id
                )

            if not concept.interpretation_rule_refs:
                raise ValueError(
                    "Semantic concept has no interpretation rules: "
                    + concept.concept_id
                )

            for entity_ref in concept.technical_entity_refs:
                if entity_ref not in technical_entities:
                    raise ValueError(
                        "Unknown technical entity: " + entity_ref
                    )

            self._validate_evidence_sources(
                concept.evidence,
                available_sources,
            )

        # Validate action references and evidence.

        for action in self.actions:

            for entity_ref in action.technical_entity_refs:
                if entity_ref not in technical_entities:
                    raise ValueError(
                        "Unknown technical entity referenced by action: "
                        + entity_ref
                    )

            for member_ref in action.technical_member_refs:
                entity_id = member_ref.entity_id
                member_id = member_ref.member_id

                if entity_id not in technical_entities:
                    raise ValueError(
                        "Unknown technical entity referenced by member: "
                        + entity_id
                    )

                if entity_id not in action.technical_entity_refs:
                    raise ValueError(
                        "Technical member entity is not referenced by action: "
                        + entity_id
                    )

                if member_id not in technical_members_by_entity[entity_id]:
                    raise ValueError(
                        "Unknown technical member referenced by action: "
                        + entity_id
                        + "."
                        + member_id
                    )

            self._validate_evidence_sources(
                action.evidence,
                available_sources,
            )

            for parameter in action.parameters:
                self._validate_evidence_sources(
                    parameter.evidence,
                    available_sources,
                )

        # Validate semantic relationship references.

        for relation in self.relations:

            if not relation.technical_relationship_refs:
                raise ValueError(
                    "Semantic relation has no technical relationship "
                    "references: " + relation.relation_id
                )

            if not relation.interpretation_rule_refs:
                raise ValueError(
                    "Semantic relation has no interpretation rules: "
                    + relation.relation_id
                )

            source_concept = semantic_concepts.get(
                relation.source_id
            )

            target_concept = semantic_concepts.get(
                relation.target_id
            )

            if source_concept is None or target_concept is None:
                raise ValueError(
                    "Technical relationship references require "
                    "concept endpoints: " + relation.relation_id
                )

            for relationship_ref in (
                relation.technical_relationship_refs
            ):

                technical_relationship = (
                    technical_relationships.get(relationship_ref)
                )

                if technical_relationship is None:
                    raise ValueError(
                        "Unknown technical relationship: "
                        + relationship_ref
                    )

                if (
                    technical_relationship.source_entity_id
                    not in source_concept.technical_entity_refs
                ):
                    raise ValueError(
                        "Technical relationship source does not match "
                        "semantic source concept: "
                        + relationship_ref
                    )

                if (
                    technical_relationship.target_entity_id
                    not in target_concept.technical_entity_refs
                ):
                    raise ValueError(
                        "Technical relationship target does not match "
                        "semantic target concept: "
                        + relationship_ref
                    )

            self._validate_evidence_sources(
                relation.evidence,
                available_sources,
            )

    @staticmethod
    def _validate_evidence_sources(
        evidence_items: Tuple[EvidenceReference, ...],
        available_sources: set,
    ) -> None:

        for evidence in evidence_items:
            if evidence.source_id not in available_sources:
                raise ValueError(
                    "Unknown evidence source: "
                    + evidence.source_id
                )