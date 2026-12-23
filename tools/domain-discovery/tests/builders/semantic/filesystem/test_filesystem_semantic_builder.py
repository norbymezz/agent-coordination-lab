
import pytest

from builders.semantic.filesystem import (
    build_filesystem_semantic_model,
)
from common.models.domain_models import (
    EvidenceReference,
    SourceReference,
    TechnicalAttribute,
    TechnicalEntity,
    TechnicalModel,
    TechnicalRelationship,
)


def make_technical_model(entities=(), relationships=()):
    source = SourceReference(
        source_id="source-1",
        uri="file:///workspace",
        title="Workspace",
    )

    return TechnicalModel(
        domain_id="filesystem",
        generated_at="2026-12-23T00:00:00Z",
        sources=(source,),
        entities=tuple(entities),
        relationships=tuple(relationships),
    )


def make_directory(entity_id="directory-1"):
    return TechnicalEntity(
        entity_id=entity_id,
        name=entity_id,
        kind="directory",
    )


def make_file(entity_id="file-1"):
    return TechnicalEntity(
        entity_id=entity_id,
        name=entity_id,
        kind="file",
    )


def make_contains(source_id, target_id, relationship_id="contains-1"):
    return TechnicalRelationship(
        relationship_id=relationship_id,
        source_entity_id=source_id,
        target_entity_id=target_id,
        relationship_type="contains",
    )


def test_builds_directory_and_file_concepts():
    technical_model = make_technical_model(
        entities=(
            make_directory(),
            make_file(),
        ),
        relationships=(
            make_contains("directory-1", "file-1"),
        ),
    )

    semantic_model = build_filesystem_semantic_model(
        technical_model
    )

    concepts = {
        concept.name: concept
        for concept in semantic_model.concepts
    }

    assert set(concepts) == {"Directory", "File"}
    assert concepts["Directory"].technical_entity_refs == (
        "directory-1",
    )
    assert concepts["File"].technical_entity_refs == (
        "file-1",
    )

    semantic_model.validate_against(technical_model)


def test_builds_directory_only_model():
    technical_model = make_technical_model(
        entities=(make_directory(),)
    )

    semantic_model = build_filesystem_semantic_model(
        technical_model
    )

    assert len(semantic_model.concepts) == 1
    assert semantic_model.concepts[0].name == "Directory"
    assert semantic_model.relations == ()

    semantic_model.validate_against(technical_model)


def test_builds_file_only_model():
    technical_model = make_technical_model(
        entities=(make_file(),)
    )

    semantic_model = build_filesystem_semantic_model(
        technical_model
    )

    assert len(semantic_model.concepts) == 1
    assert semantic_model.concepts[0].name == "File"
    assert semantic_model.relations == ()

    semantic_model.validate_against(technical_model)


def test_builds_empty_model():
    technical_model = make_technical_model()

    semantic_model = build_filesystem_semantic_model(
        technical_model
    )

    assert semantic_model.concepts == ()
    assert semantic_model.relations == ()
    assert len(semantic_model.interpretation_rules) == 3

    semantic_model.validate_against(technical_model)


def test_builds_both_contains_relationship_types():
    technical_model = make_technical_model(
        entities=(
            make_directory("directory-1"),
            make_directory("directory-2"),
            make_file("file-1"),
        ),
        relationships=(
            make_contains(
                "directory-1",
                "directory-2",
                "contains-directory",
            ),
            make_contains(
                "directory-1",
                "file-1",
                "contains-file",
            ),
        ),
    )

    semantic_model = build_filesystem_semantic_model(
        technical_model
    )

    relations = {
        relation.relation_id: relation
        for relation in semantic_model.relations
    }

    assert set(relations) == {
        "filesystem.directory.contains.directory",
        "filesystem.directory.contains.file",
    }

    assert relations[
        "filesystem.directory.contains.directory"
    ].technical_relationship_refs == ("contains-directory",)

    assert relations[
        "filesystem.directory.contains.file"
    ].technical_relationship_refs == ("contains-file",)

    semantic_model.validate_against(technical_model)


def test_collects_entity_and_attribute_evidence():
    entity_evidence = EvidenceReference(
        source_id="source-1",
        locator="/workspace/file.txt",
    )

    attribute_evidence = EvidenceReference(
        source_id="source-1",
        locator="/workspace/file.txt#size_bytes",
    )

    file_entity = TechnicalEntity(
        entity_id="file-1",
        name="file.txt",
        kind="file",
        evidence=(entity_evidence,),
        attributes=(
            TechnicalAttribute(
                attribute_id="file-size",
                name="size_bytes",
                value=128,
                evidence=(attribute_evidence,),
            ),
        ),
    )

    technical_model = make_technical_model(
        entities=(file_entity,)
    )

    semantic_model = build_filesystem_semantic_model(
        technical_model
    )

    file_concept = semantic_model.concepts[0]

    assert file_concept.evidence == (
        entity_evidence,
        attribute_evidence,
    )


def test_rejects_non_technical_model():
    with pytest.raises(TypeError):
        build_filesystem_semantic_model(None)


def test_rejects_wrong_domain():
    technical_model = TechnicalModel(
        domain_id="other",
        generated_at="2026-12-23T00:00:00Z",
    )

    with pytest.raises(ValueError, match="domain"):
        build_filesystem_semantic_model(technical_model)


def test_rejects_unsupported_entity_kind():
    entity = TechnicalEntity(
        entity_id="entity-1",
        name="entity",
        kind="unknown",
    )

    technical_model = make_technical_model(
        entities=(entity,)
    )

    with pytest.raises(ValueError, match="entity kind"):
        build_filesystem_semantic_model(technical_model)


def test_rejects_unsupported_relationship_type():
    relationship = TechnicalRelationship(
        relationship_id="relationship-1",
        source_entity_id="directory-1",
        target_entity_id="file-1",
        relationship_type="unknown",
    )

    technical_model = make_technical_model(
        entities=(
            make_directory(),
            make_file(),
        ),
        relationships=(relationship,),
    )

    with pytest.raises(ValueError, match="relationship type"):
        build_filesystem_semantic_model(technical_model)


def test_rejects_unsupported_contains_endpoints():
    technical_model = make_technical_model(
        entities=(
            make_file("file-1"),
            make_file("file-2"),
        ),
        relationships=(
            make_contains("file-1", "file-2"),
        ),
    )

    with pytest.raises(ValueError, match="relationship"):
        build_filesystem_semantic_model(technical_model)
