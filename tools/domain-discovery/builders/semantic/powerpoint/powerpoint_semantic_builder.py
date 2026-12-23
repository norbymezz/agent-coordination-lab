from datetime import datetime, timezone

from common.models.domain_models import (
    TechnicalEntity,
    TechnicalMember,
    TechnicalMemberReference,
    TechnicalModel,
    TechnicalParameter,
)

from common.models.semantic_models import (
    SemanticAction,
    SemanticConcept,
    SemanticInterpretationRule,
    SemanticModel,
    SemanticParameter,
)


POWERPOINT_DOMAIN = "microsoft-powerpoint"

DISPATCH_KIND = "TKIND_DISPATCH"
COCLASS_KIND = "TKIND_COCLASS"

INVOKE_FUNC = "INVOKE_FUNC"
INVOKE_PROPERTY_GET = "INVOKE_PROPERTYGET"

PRESENTATIONS_ENTITY = "Presentations"
PRESENTATION_INTERFACE_ENTITY = "_Presentation"
PRESENTATION_COCLASS_ENTITY = "Presentation"
SLIDES_ENTITY = "Slides"

OPEN_MEMBER = "Open"
FILE_NAME_PARAMETER = "FileName"

PRESENTATION_ACTION_ID = "powerpoint.open_presentation"
PRESENTATION_CONCEPT_ID = "powerpoint.presentation"
PRESENTATION_RULE_ID = "powerpoint.presentation.open.v1"


def _find_entity(
    technical_model: TechnicalModel,
    name: str,
    kind: str,
) -> TechnicalEntity:
    matches = [
        entity
        for entity in technical_model.entities
        if entity.name == name and entity.kind == kind
    ]

    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly one technical entity "
            f"named {name!r} with kind {kind!r}; "
            f"found {len(matches)}"
        )

    return matches[0]


def _find_member(
    entity: TechnicalEntity,
    name: str,
    kind: str,
) -> TechnicalMember:
    matches = [
        member
        for member in entity.members
        if member.name == name and member.kind == kind
    ]

    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly one member "
            f"{entity.name}.{name} with kind {kind!r}; "
            f"found {len(matches)}"
        )

    return matches[0]


def _find_parameter(
    member: TechnicalMember,
    name: str,
) -> TechnicalParameter:
    matches = [
        parameter
        for parameter in member.parameters
        if parameter.name == name
    ]

    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly one parameter "
            f"{member.name}.{name}; found {len(matches)}"
        )

    return matches[0]


def _require_return_type(
    member: TechnicalMember,
    expected_type: str,
) -> None:
    if member.return_type != expected_type:
        raise ValueError(
            f"{member.name} must return {expected_type}; "
            f"found {member.return_type!r}"
        )


def _collect_member_evidence(members):
    evidence = []
    seen = set()

    for member in members:
        for reference in member.evidence:
            key = (
                reference.source_id,
                reference.locator,
                reference.excerpt,
            )

            if key not in seen:
                seen.add(key)
                evidence.append(reference)

    return tuple(evidence)


def build_powerpoint_semantic_model(
    technical_model: TechnicalModel,
) -> SemanticModel:
    """Build the initial semantic model for opening PowerPoint files."""

    if not isinstance(technical_model, TechnicalModel):
        raise TypeError(
            "technical_model must be a TechnicalModel"
        )

    if technical_model.domain_id != POWERPOINT_DOMAIN:
        raise ValueError(
            "technical_model domain must be "
            f"{POWERPOINT_DOMAIN!r}"
        )

    presentations = _find_entity(
        technical_model,
        PRESENTATIONS_ENTITY,
        DISPATCH_KIND,
    )
    presentation_interface = _find_entity(
        technical_model,
        PRESENTATION_INTERFACE_ENTITY,
        DISPATCH_KIND,
    )
    presentation_coclass = _find_entity(
        technical_model,
        PRESENTATION_COCLASS_ENTITY,
        COCLASS_KIND,
    )
    slides = _find_entity(
        technical_model,
        SLIDES_ENTITY,
        DISPATCH_KIND,
    )

    open_member = _find_member(
        presentations,
        OPEN_MEMBER,
        INVOKE_FUNC,
    )
    file_name_parameter = _find_parameter(
        open_member,
        FILE_NAME_PARAMETER,
    )

    if file_name_parameter.type_name != "VT_BSTR":
        raise ValueError(
            "Presentations.Open.FileName must have type VT_BSTR"
        )

    if not file_name_parameter.required:
        raise ValueError(
            "Presentations.Open.FileName must be required"
        )

    if open_member.return_type != "USERDEFINED:Presentation":
        raise ValueError(
            "Presentations.Open must return "
            "USERDEFINED:Presentation"
        )

    slides_member = _find_member(
        presentation_interface,
        "Slides",
        INVOKE_PROPERTY_GET,
    )
    read_only_member = _find_member(
        presentation_interface,
        "ReadOnly",
        INVOKE_PROPERTY_GET,
    )
    full_name_member = _find_member(
        presentation_interface,
        "FullName",
        INVOKE_PROPERTY_GET,
    )
    name_member = _find_member(
        presentation_interface,
        "Name",
        INVOKE_PROPERTY_GET,
    )
    path_member = _find_member(
        presentation_interface,
        "Path",
        INVOKE_PROPERTY_GET,
    )
    slides_count_member = _find_member(
        slides,
        "Count",
        INVOKE_PROPERTY_GET,
    )

    expected_return_types = (
        (slides_member, "USERDEFINED:Slides"),
        (read_only_member, "USERDEFINED:MsoTriState"),
        (full_name_member, "VT_BSTR"),
        (name_member, "VT_BSTR"),
        (path_member, "VT_BSTR"),
        (slides_count_member, "VT_I4"),
    )

    for member, expected_type in expected_return_types:
        _require_return_type(member, expected_type)

    used_members = (
        open_member,
        slides_member,
        read_only_member,
        full_name_member,
        name_member,
        path_member,
        slides_count_member,
    )

    rule = SemanticInterpretationRule(
        rule_id=PRESENTATION_RULE_ID,
        description=(
            "A PowerPoint Presentation is the COM object returned "
            "by Presentations.Open. Its Presentation coclass and "
            "_Presentation dispatch interface describe the returned "
            "object. The Slides, ReadOnly, FullName, Name and Path "
            "members are properties exposed by that interface."
        ),
    )

    presentation_concept = SemanticConcept(
        concept_id=PRESENTATION_CONCEPT_ID,
        name="Presentation",
        description=(
            "A PowerPoint presentation object returned by "
            "Presentations.Open."
        ),
        category="powerpoint_object",
        evidence=tuple(open_member.evidence),
        technical_entity_refs=(
            presentation_coclass.entity_id,
            presentation_interface.entity_id,
        ),
        interpretation_rule_refs=(PRESENTATION_RULE_ID,),
    )

    semantic_file_name = SemanticParameter(
        parameter_id="powerpoint.open_presentation.file_name",
        name="file_name",
        description=(
            "Path of the existing PowerPoint presentation to open."
        ),
        value_type="string",
        required=True,
        evidence=tuple(file_name_parameter.evidence),
    )

    action = SemanticAction(
        action_id=PRESENTATION_ACTION_ID,
        name="Open presentation",
        description=(
            "Open an existing PowerPoint presentation from a file "
            "and return the corresponding Presentation object."
        ),
        parameters=(semantic_file_name,),
        output_concept_ids=(PRESENTATION_CONCEPT_ID,),
        technical_entity_refs=(
            presentations.entity_id,
            presentation_coclass.entity_id,
            presentation_interface.entity_id,
            slides.entity_id,
        ),
        technical_member_refs=(
            TechnicalMemberReference(
                entity_id=presentations.entity_id,
                member_id=open_member.member_id,
            ),
            TechnicalMemberReference(
                entity_id=presentation_interface.entity_id,
                member_id=slides_member.member_id,
            ),
            TechnicalMemberReference(
                entity_id=presentation_interface.entity_id,
                member_id=read_only_member.member_id,
            ),
            TechnicalMemberReference(
                entity_id=presentation_interface.entity_id,
                member_id=full_name_member.member_id,
            ),
            TechnicalMemberReference(
                entity_id=presentation_interface.entity_id,
                member_id=name_member.member_id,
            ),
            TechnicalMemberReference(
                entity_id=presentation_interface.entity_id,
                member_id=path_member.member_id,
            ),
            TechnicalMemberReference(
                entity_id=slides.entity_id,
                member_id=slides_count_member.member_id,
            ),
        ),
        evidence=_collect_member_evidence(used_members),
    )

    semantic_model = SemanticModel(
        domain_id=POWERPOINT_DOMAIN,
        generated_at=datetime.now(timezone.utc).isoformat(),
        concepts=(presentation_concept,),
        actions=(action,),
        interpretation_rules=(rule,),
    )

    semantic_model.validate_against(technical_model)

    return semantic_model
