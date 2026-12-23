import pytest

from builders.semantic.powerpoint import (
    build_powerpoint_semantic_model,
)
from common.models.domain_models import (
    EvidenceReference,
    SourceReference,
    TechnicalEntity,
    TechnicalMember,
    TechnicalMemberReference,
    TechnicalModel,
    TechnicalParameter,
)


DOMAIN_ID = "microsoft-powerpoint"
SOURCE_ID = "powerpoint-typelib-test"


def evidence(locator):
    return EvidenceReference(
        source_id=SOURCE_ID,
        locator=locator,
    )


def make_member(
    member_id,
    name,
    kind,
    *,
    parameters=(),
    return_type=None,
):
    return TechnicalMember(
        member_id=member_id,
        name=name,
        kind=kind,
        parameters=tuple(parameters),
        return_type=return_type,
        evidence=(evidence(f"member:{member_id}"),),
    )


def make_property(member_id, name, return_type=None):
    return make_member(
        member_id,
        name,
        "INVOKE_PROPERTYGET",
        return_type=return_type,
    )


def make_technical_model():
    file_name = TechnicalParameter(
        parameter_id="param-file-name",
        name="FileName",
        type_name="VT_BSTR",
        required=True,
        evidence=(evidence("member:open/parameter:0"),),
    )

    presentations = TechnicalEntity(
        entity_id="entity-presentations",
        name="Presentations",
        kind="TKIND_DISPATCH",
        members=(
            make_member(
                "member-open",
                "Open",
                "INVOKE_FUNC",
                parameters=(file_name,),
                return_type="USERDEFINED:Presentation",
            ),
        ),
    )

    presentation_interface = TechnicalEntity(
        entity_id="entity-presentation-interface",
        name="_Presentation",
        kind="TKIND_DISPATCH",
        members=(
            make_property(
                "member-slides",
                "Slides",
                "USERDEFINED:Slides",
            ),
            make_property(
                "member-read-only",
                "ReadOnly",
                "USERDEFINED:MsoTriState",
            ),
            make_property(
                "member-full-name",
                "FullName",
                "VT_BSTR",
            ),
            make_property(
                "member-name",
                "Name",
                "VT_BSTR",
            ),
            make_property(
                "member-path",
                "Path",
                "VT_BSTR",
            ),
        ),
    )

    presentation_coclass = TechnicalEntity(
        entity_id="entity-presentation",
        name="Presentation",
        kind="TKIND_COCLASS",
    )

    slides = TechnicalEntity(
        entity_id="entity-slides",
        name="Slides",
        kind="TKIND_DISPATCH",
        members=(
            make_property(
                "member-slides-count",
                "Count",
                "VT_I4",
            ),
        ),
    )

    return TechnicalModel(
        domain_id=DOMAIN_ID,
        generated_at="2026-12-23T00:00:00Z",
        sources=(
            SourceReference(
                source_id=SOURCE_ID,
                uri="file:///powerpoint-test",
                title="PowerPoint Type Library test model",
            ),
        ),
        entities=(
            presentations,
            presentation_interface,
            presentation_coclass,
            slides,
        ),
    )


def test_builds_open_presentation_action():
    technical_model = make_technical_model()

    semantic_model = build_powerpoint_semantic_model(
        technical_model
    )

    assert semantic_model.domain_id == DOMAIN_ID

    assert len(semantic_model.concepts) == 1
    concept = semantic_model.concepts[0]

    assert concept.concept_id == "powerpoint.presentation"
    assert concept.name == "Presentation"
    assert concept.technical_entity_refs == (
        "entity-presentation",
        "entity-presentation-interface",
    )

    assert len(semantic_model.actions) == 1
    action = semantic_model.actions[0]

    assert action.action_id == "powerpoint.open_presentation"
    assert action.output_concept_ids == (
        "powerpoint.presentation",
    )

    assert len(action.parameters) == 1
    parameter = action.parameters[0]

    assert parameter.name == "file_name"
    assert parameter.value_type == "string"
    assert parameter.required is True
    assert parameter.evidence == (
        evidence("member:open/parameter:0"),
    )

    assert set(action.technical_member_refs) == {
        TechnicalMemberReference("entity-presentations", "member-open"),
        TechnicalMemberReference(
            "entity-presentation-interface",
            "member-slides",
        ),
        TechnicalMemberReference(
            "entity-presentation-interface",
            "member-read-only",
        ),
        TechnicalMemberReference(
            "entity-presentation-interface",
            "member-full-name",
        ),
        TechnicalMemberReference(
            "entity-presentation-interface",
            "member-name",
        ),
        TechnicalMemberReference(
            "entity-presentation-interface",
            "member-path",
        ),
        TechnicalMemberReference("entity-slides", "member-slides-count"),
    }

    semantic_model.validate_against(technical_model)


def test_collects_evidence_from_used_members():
    technical_model = make_technical_model()

    semantic_model = build_powerpoint_semantic_model(
        technical_model
    )

    action = semantic_model.actions[0]

    assert len(action.evidence) == 7
    assert {
        item.locator for item in action.evidence
    } == {
        "member:member-open",
        "member:member-slides",
        "member:member-read-only",
        "member:member-full-name",
        "member:member-name",
        "member:member-path",
        "member:member-slides-count",
    }


def test_rejects_non_technical_model():
    with pytest.raises(TypeError, match="TechnicalModel"):
        build_powerpoint_semantic_model(None)


def test_rejects_wrong_domain():
    technical_model = TechnicalModel(
        domain_id="filesystem",
        generated_at="2026-12-23T00:00:00Z",
    )

    with pytest.raises(ValueError, match="domain"):
        build_powerpoint_semantic_model(technical_model)


def test_rejects_missing_required_entity():
    technical_model = make_technical_model()

    incomplete_model = TechnicalModel(
        domain_id=technical_model.domain_id,
        generated_at=technical_model.generated_at,
        sources=technical_model.sources,
        entities=technical_model.entities[:-1],
    )

    with pytest.raises(ValueError, match="Slides"):
        build_powerpoint_semantic_model(incomplete_model)


def test_rejects_missing_open_member():
    technical_model = make_technical_model()
    presentations = technical_model.entities[0]

    incomplete_presentations = TechnicalEntity(
        entity_id=presentations.entity_id,
        name=presentations.name,
        kind=presentations.kind,
    )

    incomplete_model = TechnicalModel(
        domain_id=DOMAIN_ID,
        generated_at=technical_model.generated_at,
        sources=technical_model.sources,
        entities=(
            incomplete_presentations,
            *technical_model.entities[1:],
        ),
    )

    with pytest.raises(ValueError, match="Presentations.Open"):
        build_powerpoint_semantic_model(incomplete_model)


def test_rejects_non_string_file_name_type():
    technical_model = make_technical_model()
    presentations = technical_model.entities[0]
    open_member = presentations.members[0]

    invalid_parameter = TechnicalParameter(
        parameter_id="param-file-name",
        name="FileName",
        type_name="VT_I4",
        required=True,
        evidence=(evidence("member:open/parameter:0"),),
    )

    invalid_open = make_member(
        open_member.member_id,
        open_member.name,
        open_member.kind,
        parameters=(invalid_parameter,),
        return_type=open_member.return_type,
    )

    invalid_presentations = TechnicalEntity(
        entity_id=presentations.entity_id,
        name=presentations.name,
        kind=presentations.kind,
        members=(invalid_open,),
    )

    invalid_model = TechnicalModel(
        domain_id=DOMAIN_ID,
        generated_at=technical_model.generated_at,
        sources=technical_model.sources,
        entities=(
            invalid_presentations,
            *technical_model.entities[1:],
        ),
    )

    with pytest.raises(ValueError, match="VT_BSTR"):
        build_powerpoint_semantic_model(invalid_model)


def test_rejects_optional_file_name_parameter():
    technical_model = make_technical_model()
    presentations = technical_model.entities[0]
    open_member = presentations.members[0]

    optional_parameter = TechnicalParameter(
        parameter_id="param-file-name",
        name="FileName",
        type_name="VT_BSTR",
        required=False,
        evidence=(evidence("member:open/parameter:0"),),
    )

    invalid_open = make_member(
        open_member.member_id,
        open_member.name,
        open_member.kind,
        parameters=(optional_parameter,),
        return_type=open_member.return_type,
    )

    invalid_presentations = TechnicalEntity(
        entity_id=presentations.entity_id,
        name=presentations.name,
        kind=presentations.kind,
        members=(invalid_open,),
    )

    invalid_model = TechnicalModel(
        domain_id=DOMAIN_ID,
        generated_at=technical_model.generated_at,
        sources=technical_model.sources,
        entities=(
            invalid_presentations,
            *technical_model.entities[1:],
        ),
    )

    with pytest.raises(ValueError, match="required"):
        build_powerpoint_semantic_model(invalid_model)


def test_rejects_unexpected_open_return_type():
    technical_model = make_technical_model()
    presentations = technical_model.entities[0]
    open_member = presentations.members[0]

    invalid_open = make_member(
        open_member.member_id,
        open_member.name,
        open_member.kind,
        parameters=open_member.parameters,
        return_type="VT_BSTR",
    )

    invalid_presentations = TechnicalEntity(
        entity_id=presentations.entity_id,
        name=presentations.name,
        kind=presentations.kind,
        members=(invalid_open,),
    )

    invalid_model = TechnicalModel(
        domain_id=DOMAIN_ID,
        generated_at=technical_model.generated_at,
        sources=technical_model.sources,
        entities=(
            invalid_presentations,
            *technical_model.entities[1:],
        ),
    )

    with pytest.raises(ValueError, match="USERDEFINED:Presentation"):
        build_powerpoint_semantic_model(invalid_model)
