from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional, Tuple

from common.models.domain_models import (
    EvidenceReference,
    TechnicalMemberReference,
    TechnicalModel,
    _normalize_tuple,
    _require_non_empty,
    _validate_unique_ids,
)

from common.models.semantic_models import SemanticModel

PROPOSAL_STATUSES = (
    "proposed",
    "rejected",
    "accepted_for_catalog_review",
)

REVIEW_CRITERIA = (
    "operation_identity",
    "operation_granularity",
    "operational_contract",
    "traceability",
    "verifiability",
)

REVIEW_RESULTS = (
    "met",
    "not_met",
    "insufficient_information",
)

REVIEW_DECISIONS = (
    "accepted",
    "rejected",
)

def _normalize_string_tuple(value, field_name):
    if not isinstance(value, (tuple, list)):
        raise TypeError(field_name + " must be a tuple or list")

    result = tuple(value)

    for item in result:
        _require_non_empty(item, field_name)

    _validate_unique_ids(result, field_name)

    return result


@dataclass(frozen=True)
class ProposalParameter:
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
class OperationalProposal:
    proposal_id: str
    operation_id: str
    name: str
    description: str

    parameters: Tuple[ProposalParameter, ...] = ()

    semantic_action_refs: Tuple[str, ...] = ()
    technical_entity_refs: Tuple[str, ...] = ()
    technical_member_refs: Tuple[TechnicalMemberReference, ...] = ()

    preconditions: Tuple[str, ...] = ()
    effects: Tuple[str, ...] = ()
    authorization_requirements: Tuple[str, ...] = ()
    verification_criteria: Tuple[str, ...] = ()

    status: str = "proposed"
    evidence: Tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.proposal_id, "proposal_id")
        _require_non_empty(self.operation_id, "operation_id")
        _require_non_empty(self.name, "name")
        _require_non_empty(self.description, "description")
        _require_non_empty(self.status, "status")

        if self.status not in PROPOSAL_STATUSES:
            raise ValueError("Invalid proposal status: " + self.status)

        object.__setattr__(
            self,
            "parameters",
            _normalize_tuple(
                self.parameters,
                "parameters",
                ProposalParameter,
            ),
        )

        _validate_unique_ids(
            tuple(parameter.parameter_id for parameter in self.parameters),
            "parameter_id",
        )

        object.__setattr__(
            self,
            "evidence",
            _normalize_tuple(
                self.evidence,
                "proposal evidence",
                EvidenceReference,
            ),
        )

        for field_name in (
            "semantic_action_refs",
            "technical_entity_refs",
            "preconditions",
            "effects",
            "authorization_requirements",
            "verification_criteria",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_string_tuple(
                    getattr(self, field_name),
                    field_name,
                ),
            )
        object.__setattr__(
            self,
            "technical_member_refs",
            _normalize_tuple(
                self.technical_member_refs,
                "technical_member_refs",
                TechnicalMemberReference,
            ),
        )

    def validate_against(
        self,
        technical_model: TechnicalModel,
        semantic_model: SemanticModel,
    ) -> None:
        if not isinstance(technical_model, TechnicalModel):
            raise TypeError(
                "technical_model must be a TechnicalModel"
            )

        if not isinstance(semantic_model, SemanticModel):
            raise TypeError(
                "semantic_model must be a SemanticModel"
            )

        semantic_model.validate_against(technical_model)

        if not self.semantic_action_refs:
            raise ValueError(
                "Operational proposal has no semantic action references"
            )

        if not self.technical_entity_refs:
            raise ValueError(
                "Operational proposal has no technical entity references"
            )

        semantic_actions = {
            action.action_id: action
            for action in semantic_model.actions
        }

        referenced_actions = []

        for action_ref in self.semantic_action_refs:
            action = semantic_actions.get(action_ref)

            if action is None:
                raise ValueError(
                    "Unknown semantic action referenced by proposal: "
                    + action_ref
                )

            referenced_actions.append(action)

        available_entity_refs = {
            entity_ref
            for action in referenced_actions
            for entity_ref in action.technical_entity_refs
        }

        available_member_refs = {
            member_ref
            for action in referenced_actions
            for member_ref in action.technical_member_refs
        }

        technical_entities = {
            entity.entity_id: entity
            for entity in technical_model.entities
        }

        for entity_ref in self.technical_entity_refs:

            if entity_ref not in technical_entities:
                raise ValueError(
                    "Unknown technical entity referenced by proposal: "
                    + entity_ref
                )

            if entity_ref not in available_entity_refs:
                raise ValueError(
                    "Technical entity is not supported by referenced "
                    "semantic actions: "
                    + entity_ref
                )

        for member_ref in self.technical_member_refs:

            if member_ref not in available_member_refs:
                raise ValueError(
                    "Technical member is not supported by referenced "
                    "semantic actions: "
                    + member_ref.entity_id
                    + "."
                    + member_ref.member_id
                )

            if member_ref.entity_id not in self.technical_entity_refs:
                raise ValueError(
                    "Technical member entity is not referenced by proposal: "
                    + member_ref.entity_id
                )

            entity = technical_entities.get(member_ref.entity_id)

            if entity is None:
                raise ValueError(
                    "Unknown technical entity referenced by member: "
                    + member_ref.entity_id
                )

            if not any(
                member.member_id == member_ref.member_id
                for member in entity.members
            ):
                raise ValueError(
                    "Unknown technical member referenced by proposal: "
                    + member_ref.entity_id
                    + "."
                    + member_ref.member_id
                )

        semantic_parameters_by_id = {}

        for action in referenced_actions:
            for parameter in action.parameters:
                semantic_parameters_by_id.setdefault(
                    parameter.parameter_id,
                    [],
                ).append(parameter)

        for proposal_parameter in self.parameters:

            semantic_parameters = semantic_parameters_by_id.get(
                proposal_parameter.parameter_id,
                [],
            )

            if not semantic_parameters:
                raise ValueError(
                    "Proposal parameter is not supported by referenced "
                    "semantic actions: "
                    + proposal_parameter.parameter_id
                )

            for semantic_parameter in semantic_parameters:

                if (
                    semantic_parameter.value_type is not None
                    and proposal_parameter.value_type is not None
                    and semantic_parameter.value_type
                    != proposal_parameter.value_type
                ):
                    raise ValueError(
                        "Proposal parameter value_type does not match "
                        "semantic parameter: "
                        + proposal_parameter.parameter_id
                    )

                if (
                    proposal_parameter.required
                    != semantic_parameter.required
                ):
                    raise ValueError(
                        "Proposal parameter required flag does not match "
                        "semantic parameter: "
                        + proposal_parameter.parameter_id
                    )

                if (
                    semantic_parameter.default_value is not None
                    and proposal_parameter.default_value is not None
                    and semantic_parameter.default_value
                    != proposal_parameter.default_value
                ):
                    raise ValueError(
                        "Proposal parameter default_value does not match "
                        "semantic parameter: "
                        + proposal_parameter.parameter_id
                    )

        available_sources = {
            source.source_id
            for source in technical_model.sources
        }

        for evidence in self.evidence:
            if evidence.source_id not in available_sources:
                raise ValueError(
                    "Unknown evidence source: "
                    + evidence.source_id
                )

        for parameter in self.parameters:
            for evidence in parameter.evidence:
                if evidence.source_id not in available_sources:
                    raise ValueError(
                        "Unknown evidence source: "
                        + evidence.source_id
                    )

@dataclass(frozen=True)
class ReviewCriterionResult:
    criterion_id: str
    result: str
    observations: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.criterion_id, "criterion_id")
        _require_non_empty(self.result, "result")

        if self.criterion_id not in REVIEW_CRITERIA:
            raise ValueError(
                "Unknown review criterion: " + self.criterion_id
            )

        if self.result not in REVIEW_RESULTS:
            raise ValueError(
                "Invalid review result: " + self.result
            )

        object.__setattr__(
            self,
            "observations",
            _normalize_string_tuple(
                self.observations,
                "observations",
            ),
        )


@dataclass(frozen=True)
class OperationalProposalReview:
    proposal_id: str
    decision: str
    criterion_results: Tuple[ReviewCriterionResult, ...]
    rationale: str

    def __post_init__(self) -> None:
        _require_non_empty(self.proposal_id, "proposal_id")
        _require_non_empty(self.decision, "decision")
        _require_non_empty(self.rationale, "rationale")

        if self.decision not in REVIEW_DECISIONS:
            raise ValueError(
                "Invalid review decision: " + self.decision
            )

        object.__setattr__(
            self,
            "criterion_results",
            _normalize_tuple(
                self.criterion_results,
                "criterion_results",
                ReviewCriterionResult,
            ),
        )

        criterion_ids = tuple(
            result.criterion_id
            for result in self.criterion_results
        )

        _validate_unique_ids(
            criterion_ids,
            "criterion_id",
        )

        if set(criterion_ids) != set(REVIEW_CRITERIA):
            raise ValueError(
                "Review must evaluate every criterion exactly once"
            )

        all_criteria_met = all(
            result.result == "met"
            for result in self.criterion_results
        )

        if self.decision == "accepted" and not all_criteria_met:
            raise ValueError(
                "An accepted review requires every criterion to be met"
            )

        if self.decision == "rejected" and all_criteria_met:
            raise ValueError(
                "A rejected review requires at least one unmet "
                "or insufficient criterion"
            )


def apply_operational_proposal_review(
    proposal: OperationalProposal,
    review: OperationalProposalReview,
    technical_model: TechnicalModel,
    semantic_model: SemanticModel,
) -> Tuple[OperationalProposal, OperationalProposalReview]:
    if not isinstance(proposal, OperationalProposal):
        raise TypeError("proposal must be an OperationalProposal")

    if not isinstance(review, OperationalProposalReview):
        raise TypeError(
            "review must be an OperationalProposalReview"
        )

    if proposal.status != "proposed":
        raise ValueError(
            "Only proposals with status 'proposed' can be reviewed"
        )

    if review.proposal_id != proposal.proposal_id:
        raise ValueError(
            "Review proposal_id does not match the proposal"
        )

    proposal.validate_against(
        technical_model,
        semantic_model,
    )

    new_status = (
        "accepted_for_catalog_review"
        if review.decision == "accepted"
        else "rejected"
    )

    updated_proposal = replace(
        proposal,
        status=new_status,
    )

    return updated_proposal, review