from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from common.models.domain_models import (
    EvidenceReference,
    _normalize_tuple,
    _require_non_empty,
    _validate_unique_ids,
)


PROPOSAL_STATUSES = (
    "proposed",
    "reviewed",
    "rejected",
    "accepted_for_catalog_review",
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
    technical_member_refs: Tuple[str, ...] = ()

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
            "technical_member_refs",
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
