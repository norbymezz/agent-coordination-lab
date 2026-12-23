from common.models.domain_models import TechnicalModel
from common.models.semantic_models import SemanticModel
from common.models.operational_models import (
    OperationalProposal,
    ProposalParameter,
)


def build_operational_proposal(
    technical_model: TechnicalModel,
    semantic_model: SemanticModel,
    action_id: str,
) -> OperationalProposal:
    """
    Build one operational proposal from one semantic action.

    The builder performs a structural transformation. It does not
    infer operational properties that are not represented in the
    semantic action.
    """

    if not isinstance(technical_model, TechnicalModel):
        raise TypeError(
            "technical_model must be a TechnicalModel"
        )

    if not isinstance(semantic_model, SemanticModel):
        raise TypeError(
            "semantic_model must be a SemanticModel"
        )

    if not isinstance(action_id, str) or not action_id.strip():
        raise ValueError("action_id cannot be empty")

    # Validate the semantic model against its technical model.
    semantic_model.validate_against(technical_model)

    actions_by_id = {
        action.action_id: action
        for action in semantic_model.actions
    }

    action = actions_by_id.get(action_id)

    if action is None:
        raise ValueError(
            "Unknown semantic action: " + action_id
        )

    parameters = tuple(
        ProposalParameter(
            parameter_id=parameter.parameter_id,
            name=parameter.name,
            description=parameter.description,
            value_type=parameter.value_type,
            required=parameter.required,
            default_value=parameter.default_value,
            evidence=parameter.evidence,
        )
        for parameter in action.parameters
    )

    proposal = OperationalProposal(
        proposal_id="proposal-" + action.action_id,
        operation_id=action.action_id,
        name=action.name,
        description=action.description,
        parameters=parameters,
        semantic_action_refs=(action.action_id,),
        technical_entity_refs=action.technical_entity_refs,
        technical_member_refs=action.technical_member_refs,
        status="proposed",
        evidence=action.evidence,
    )

    proposal.validate_against(
        technical_model,
        semantic_model,
    )

    return proposal
