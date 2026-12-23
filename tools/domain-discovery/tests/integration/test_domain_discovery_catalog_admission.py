
import json
import sys
from dataclasses import asdict, replace
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
DOMAIN_ROOT = REPO_ROOT / "tools" / "domain-discovery"

sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(DOMAIN_ROOT))

from builders.semantic.powerpoint import build_powerpoint_semantic_model
from builders.operational import build_operational_proposal

from common.models.domain_models import (
    EvidenceReference,
    SourceReference,
    TechnicalEntity,
    TechnicalMember,
    TechnicalModel,
    TechnicalParameter,
)

from common.models.operational_models import (
    OperationalProposalReview,
    ReviewCriterionResult,
    apply_operational_proposal_review,
)

from coordinator.catalog import (
    OPERATION_CATALOG,
    AuthorizationRequirement,
    ConditionDefinition,
    EffectDefinition,
    Effects,
    FieldDefinition,
    ImplementationReference,
    OperationDefinition,
    ParameterDefinition,
    Preconditions,
    ResultSchema,
    VerificationCriterion,
    VerificationDefinition,
)

from coordinator.catalog_admission import (
    prepare_catalog_admission,
    approve_catalog_admission,
    materialize_approved_operation,
    render_approved_operation_source,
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
            make_property("member-slides", "Slides", "USERDEFINED:Slides"),
            make_property(
                "member-read-only",
                "ReadOnly",
                "USERDEFINED:MsoTriState",
            ),
            make_property("member-full-name", "FullName", "VT_BSTR"),
            make_property("member-name", "Name", "VT_BSTR"),
            make_property("member-path", "Path", "VT_BSTR"),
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
            make_property("member-slides-count", "Count", "VT_I4"),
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


def make_accepted_proposal():
    technical_model = make_technical_model()
    semantic_model = build_powerpoint_semantic_model(technical_model)

    proposal = build_operational_proposal(
        technical_model,
        semantic_model,
        action_id="powerpoint.open_presentation",
    )

    proposal = replace(
        proposal,
        preconditions=(
            "The source presentation file exists and is readable.",
        ),
        effects=(
            "Open the requested presentation in Microsoft PowerPoint.",
        ),
        authorization_requirements=(
            "The user or calling process is authorized to read the source presentation file.",
        ),
        verification_criteria=(
            "The opened presentation FullName matches the requested file path.",
        ),
    )

    proposal.validate_against(technical_model, semantic_model)

    review = OperationalProposalReview(
        proposal_id=proposal.proposal_id,
        decision="accepted",
        criterion_results=tuple(
            ReviewCriterionResult(
                criterion_id=criterion_id,
                result="met",
                observations=("Verified by integration test.",),
            )
            for criterion_id in (
                "operation_identity",
                "operation_granularity",
                "operational_contract",
                "traceability",
                "verifiability",
            )
        ),
        rationale="All operational review criteria are satisfied.",
    )

    accepted_proposal, accepted_review = apply_operational_proposal_review(
        proposal,
        review,
        technical_model,
        semantic_model,
    )

    return accepted_proposal, accepted_review


def make_operation_definition(proposal):
    parameter = proposal.parameters[0]

    return OperationDefinition(
        operation_id=proposal.operation_id,
        description=proposal.description,
        parameters=[
            ParameterDefinition(
                name=parameter.name,
                data_type=parameter.value_type,
                required=parameter.required,
                description=parameter.description,
            )
        ],
        required_capabilities=["powerpoint_presentation_opening"],
        result_schema=ResultSchema(
            fields=[
                FieldDefinition(
                    name="full_name",
                    data_type="string",
                    required=True,
                    description=(
                        "Full path of the opened PowerPoint presentation."
                    ),
                )
            ]
        ),
        preconditions=Preconditions(
            resources=[
                ConditionDefinition(
                    condition_id="source_presentation_readable",
                    description=proposal.preconditions[0],
                )
            ]
        ),
        effects=Effects(
            state_changes=[
                EffectDefinition(
                    description=proposal.effects[0],
                    scope="The Microsoft PowerPoint application instance.",
                    persistence="The presentation remains open until closed.",
                    reversibility="The presentation can be closed by the user.",
                )
            ]
        ),
        authorization_requirements=[
            AuthorizationRequirement(
                requirement_id="source_file_read",
                description=proposal.authorization_requirements[0],
                consent_required=True,
            )
        ],
        implementations=[
            ImplementationReference(
                implementation_id="powerpoint_com_automation"
            )
        ],
        verification=VerificationDefinition(
            criteria=(
                VerificationCriterion(
                    criterion_id="presentation_full_name_matches",
                    description=proposal.verification_criteria[0],
                ),
            ),
            evidence=(
                "The FullName property of the opened Presentation object.",
            ),
            scope=(
                "Verifies that the opened presentation corresponds "
                "to the requested source file."
            ),
        ),
    )


def test_powerpoint_proposal_catalog_admission():
    proposal, review = make_accepted_proposal()
    definition = make_operation_definition(proposal)

    proposal_document = json.loads(json.dumps(asdict(proposal)))
    review_document = json.loads(json.dumps(asdict(review)))
    definition_document = json.loads(json.dumps(asdict(definition)))

    catalog_before = dict(OPERATION_CATALOG)

    candidate = prepare_catalog_admission(
        proposal_document,
        review_document,
        definition_document,
    )

    assert candidate.fingerprint

    approval = approve_catalog_admission(
        candidate,
        approver="integration-test",
        rationale="Integration test approval.",
    )

    materialized = materialize_approved_operation(
        candidate,
        approval,
    )

    source = render_approved_operation_source(
        candidate,
        approval,
    )

    assert materialized == definition
    assert "powerpoint.open_presentation" in source
    assert dict(OPERATION_CATALOG) == catalog_before
    assert "powerpoint.open_presentation" not in OPERATION_CATALOG
