
from datetime import datetime, timezone

from common.models.domain_models import TechnicalModel
from common.models.semantic_models import (
    SemanticConcept,
    SemanticInterpretationRule,
    SemanticModel,
    SemanticRelation,
)


DIRECTORY_KIND = "directory"
FILE_KIND = "file"
CONTAINS_RELATIONSHIP = "contains"


def _collect_entity_evidence(entities):
    """Collect unique evidence references from entities and attributes."""

    evidence = []
    seen = set()

    for entity in entities:
        references = list(entity.evidence)

        for attribute in entity.attributes:
            references.extend(attribute.evidence)

        for reference in references:
            key = (reference.source_id, reference.locator, reference.excerpt)

            if key not in seen:
                seen.add(key)
                evidence.append(reference)

    return tuple(evidence)


def build_filesystem_semantic_model(
    technical_model: TechnicalModel,
) -> SemanticModel:
    """Build a semantic filesystem model from a technical model."""

    if not isinstance(technical_model, TechnicalModel):
        raise TypeError("technical_model must be a TechnicalModel")

    if technical_model.domain_id != "filesystem":
        raise ValueError(
            "technical_model domain must be 'filesystem'"
        )

    directories = []
    files = []
    entities_by_id = {}

    for entity in technical_model.entities:
        entities_by_id[entity.entity_id] = entity

        if entity.kind == DIRECTORY_KIND:
            directories.append(entity)
        elif entity.kind == FILE_KIND:
            files.append(entity)
        else:
            raise ValueError(
                "Unsupported filesystem entity kind: "
                + entity.kind
            )

    directory_ids = tuple(
        entity.entity_id for entity in directories
    )
    file_ids = tuple(
        entity.entity_id for entity in files
    )

    rules = (
        SemanticInterpretationRule(
            rule_id="filesystem.directory.v1",
            description=(
                "A filesystem directory is a technical entity "
                "whose kind is 'directory'."
            ),
        ),
        SemanticInterpretationRule(
            rule_id="filesystem.file.v1",
            description=(
                "A filesystem file is a technical entity "
                "whose kind is 'file'."
            ),
        ),
        SemanticInterpretationRule(
            rule_id="filesystem.contains.v1",
            description=(
                "A filesystem directory contains another directory "
                "or a file when a technical 'contains' relationship "
                "connects their corresponding entities."
            ),
        ),
    )

    concepts = []

    if directories:
        concepts.append(
            SemanticConcept(
                concept_id="filesystem.directory",
                name="Directory",
                description="A directory in a filesystem.",
                category="filesystem_entity",
                evidence=_collect_entity_evidence(directories),
                technical_entity_refs=directory_ids,
                interpretation_rule_refs=(
                    "filesystem.directory.v1",
                ),
            )
        )

    if files:
        concepts.append(
            SemanticConcept(
                concept_id="filesystem.file",
                name="File",
                description="A file in a filesystem.",
                category="filesystem_entity",
                evidence=_collect_entity_evidence(files),
                technical_entity_refs=file_ids,
                interpretation_rule_refs=(
                    "filesystem.file.v1",
                ),
            )
        )

    directory_to_directory = []
    directory_to_file = []

    for relationship in technical_model.relationships:
        if relationship.relationship_type != CONTAINS_RELATIONSHIP:
            raise ValueError(
                "Unsupported filesystem relationship type: "
                + relationship.relationship_type
            )

        source = entities_by_id[relationship.source_entity_id]
        target = entities_by_id[relationship.target_entity_id]

        if (
            source.kind == DIRECTORY_KIND
            and target.kind == DIRECTORY_KIND
        ):
            directory_to_directory.append(relationship)

        elif (
            source.kind == DIRECTORY_KIND
            and target.kind == FILE_KIND
        ):
            directory_to_file.append(relationship)

        else:
            raise ValueError(
                "Unsupported filesystem contains relationship "
                "between entity kinds: "
                + source.kind
                + " -> "
                + target.kind
            )

    relations = []

    if directory_to_directory:
        relations.append(
            SemanticRelation(
                relation_id="filesystem.directory.contains.directory",
                source_id="filesystem.directory",
                target_id="filesystem.directory",
                relation_type=CONTAINS_RELATIONSHIP,
                description="A directory contains another directory.",
                technical_relationship_refs=tuple(
                    relationship.relationship_id
                    for relationship in directory_to_directory
                ),
                interpretation_rule_refs=(
                    "filesystem.contains.v1",
                ),
            )
        )

    if directory_to_file:
        relations.append(
            SemanticRelation(
                relation_id="filesystem.directory.contains.file",
                source_id="filesystem.directory",
                target_id="filesystem.file",
                relation_type=CONTAINS_RELATIONSHIP,
                description="A directory contains a file.",
                technical_relationship_refs=tuple(
                    relationship.relationship_id
                    for relationship in directory_to_file
                ),
                interpretation_rule_refs=(
                    "filesystem.contains.v1",
                ),
            )
        )

    semantic_model = SemanticModel(
        domain_id="filesystem",
        generated_at=datetime.now(timezone.utc).isoformat(),
        concepts=concepts,
        relations=tuple(relations),
        interpretation_rules=rules,
    )

    semantic_model.validate_against(technical_model)

    return semantic_model
