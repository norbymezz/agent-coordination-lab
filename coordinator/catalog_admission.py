
"""Prepare, validate, approve, and materialize operation catalog admissions.

This module is the boundary between serialized Domain Discovery proposals
and the coordinator's authoritative operation catalog.

It deliberately does not import Domain Discovery Python models.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, fields, is_dataclass
from typing import Any, Mapping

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


DATA_TYPES = frozenset({
    "string",
    "integer",
    "number",
    "boolean",
    "object",
    "array",
})

REVIEW_CRITERIA = frozenset({
    "operation_identity",
    "operation_granularity",
    "operational_contract",
    "traceability",
    "verifiability",
})

IDENTIFIER_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")

PROPOSAL_REQUIRED_KEYS = frozenset({
    "proposal_id",
    "operation_id",
    "name",
    "description",
    "parameters",
    "semantic_action_refs",
    "technical_entity_refs",
    "technical_member_refs",
    "preconditions",
    "effects",
    "authorization_requirements",
    "verification_criteria",
    "status",
    "evidence",
})

REVIEW_REQUIRED_KEYS = frozenset({
    "proposal_id",
    "decision",
    "criterion_results",
    "rationale",
})

DEFINITION_REQUIRED_KEYS = frozenset({
    "operation_id",
    "description",
    "parameters",
    "required_capabilities",
    "result_schema",
    "preconditions",
    "effects",
    "authorization_requirements",
    "implementations",
    "verification",
})


@dataclass(frozen=True)
class CatalogAdmissionCandidate:
    """Immutable serialized snapshot of a fully prepared admission."""

    proposal_json: str
    review_json: str
    definition_json: str
    fingerprint: str


@dataclass(frozen=True)
class CatalogAdmissionApproval:
    """Explicit approval bound to one exact candidate fingerprint."""

    candidate_fingerprint: str
    approver: str
    rationale: str


def _require_mapping(value: Any, field_name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(field_name + " must be a mapping.")
    return value


def _require_keys(
    value: Mapping[str, Any],
    required: frozenset[str],
    field_name: str,
) -> None:
    missing = required - set(value)
    unknown = set(value) - required

    if missing:
        raise ValueError(
            field_name + " is missing required fields: "
            + ", ".join(sorted(missing))
        )

    if unknown:
        raise ValueError(
            field_name + " contains unsupported fields: "
            + ", ".join(sorted(unknown))
        )



def _require_allowed_keys(
    value: Mapping[str, Any],
    required: frozenset[str],
    allowed: frozenset[str],
    field_name: str,
) -> None:
    missing = required - set(value)
    unknown = set(value) - allowed

    if missing:
        raise ValueError(
            field_name + " is missing required fields: "
            + ", ".join(sorted(missing))
        )

    if unknown:
        raise ValueError(
            field_name + " contains unsupported fields: "
            + ", ".join(sorted(unknown))
        )


def _require_non_empty_string(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(field_name + " must be a non-empty string.")
    return value


def _require_boolean(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise TypeError(field_name + " must be a boolean.")
    return value


def _require_list(value: Any, field_name: str) -> list:
    if not isinstance(value, list):
        raise TypeError(field_name + " must be a list.")
    return value


def _require_unique_strings(value: Any, field_name: str) -> list[str]:
    items = _require_list(value, field_name)
    result = [
        _require_non_empty_string(item, field_name + " item")
        for item in items
    ]

    if len(result) != len(set(result)):
        raise ValueError(field_name + " must not contain duplicates.")

    return result


def _require_unique_technical_member_refs(
    value: Any,
    field_name: str,
) -> list[dict[str, str]]:
    items = _require_list(value, field_name)
    result = []
    seen = set()

    for index, item in enumerate(items):
        path = field_name + "[" + str(index) + "]"
        reference = _require_mapping(item, path)

        _require_keys(
            reference,
            frozenset({"entity_id", "member_id"}),
            path,
        )

        entity_id = _require_non_empty_string(
            reference["entity_id"],
            path + ".entity_id",
        )
        member_id = _require_non_empty_string(
            reference["member_id"],
            path + ".member_id",
        )

        identity = (entity_id, member_id)

        if identity in seen:
            raise ValueError(field_name + " must not contain duplicates.")

        seen.add(identity)
        result.append({
            "entity_id": entity_id,
            "member_id": member_id,
        })

    return result


def _canonical_json(value: Mapping[str, Any], field_name: str) -> str:
    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(
            field_name + " must contain only valid JSON values."
        ) from exc


def _validate_evidence(items: Any, field_name: str) -> None:
    for index, item in enumerate(_require_list(items, field_name)):
        path = field_name + "[" + str(index) + "]"
        evidence = _require_mapping(item, path)

        _require_allowed_keys(
            evidence,
            frozenset({"source_id", "locator"}),
            frozenset({"source_id", "locator", "excerpt"}),
            path,
        )
        _require_non_empty_string(evidence["source_id"], path + ".source_id")
        _require_non_empty_string(evidence["locator"], path + ".locator")

        excerpt = evidence.get("excerpt")
        if excerpt is not None and not isinstance(excerpt, str):
            raise TypeError(path + ".excerpt must be a string or null.")


def _validate_proposal(proposal: Mapping[str, Any]) -> None:
    _require_keys(proposal, PROPOSAL_REQUIRED_KEYS, "proposal")

    for field_name in (
        "proposal_id",
        "operation_id",
        "name",
        "description",
    ):
        _require_non_empty_string(proposal[field_name], "proposal." + field_name)

    if proposal["status"] != "accepted_for_catalog_review":
        raise ValueError(
            "Proposal status must be 'accepted_for_catalog_review'."
        )

    for field_name in (
        "semantic_action_refs",
        "technical_entity_refs",
        "preconditions",
        "effects",
        "authorization_requirements",
        "verification_criteria",
    ):
        _require_unique_strings(
            proposal[field_name],
            "proposal." + field_name,
        )
    _require_unique_technical_member_refs(
        proposal["technical_member_refs"],
        "proposal.technical_member_refs",
    )
    parameter_ids: list[str] = []
    parameter_names: list[str] = []

    for index, item in enumerate(_require_list(
        proposal["parameters"], "proposal.parameters"
    )):
        path = "proposal.parameters[" + str(index) + "]"
        parameter = _require_mapping(item, path)

        allowed = frozenset({
            "parameter_id",
            "name",
            "description",
            "value_type",
            "required",
            "default_value",
            "evidence",
        })
        _require_allowed_keys(
            parameter,
            frozenset({
                "parameter_id",
                "name",
                "description",
                "required",
                "evidence",
            }),
            allowed,
            path,
        )

        for field_name in ("parameter_id", "name", "description"):
            _require_non_empty_string(
                parameter[field_name], path + "." + field_name
            )

        value_type = parameter.get("value_type")
        if value_type is not None and not isinstance(value_type, str):
            raise TypeError(path + ".value_type must be a string or null.")

        _require_boolean(parameter["required"], path + ".required")

        default_value = parameter.get("default_value")
        if default_value is not None and not isinstance(default_value, str):
            raise TypeError(
                path + ".default_value must be a string or null."
            )

        _validate_evidence(parameter["evidence"], path + ".evidence")
        parameter_ids.append(parameter["parameter_id"])
        parameter_names.append(parameter["name"])

    if len(parameter_ids) != len(set(parameter_ids)):
        raise ValueError("Proposal parameter identifiers must be unique.")

    if len(parameter_names) != len(set(parameter_names)):
        raise ValueError("Proposal parameter names must be unique.")

    _validate_evidence(proposal["evidence"], "proposal.evidence")


def _validate_review(
    proposal: Mapping[str, Any],
    review: Mapping[str, Any],
) -> None:
    _require_keys(review, REVIEW_REQUIRED_KEYS, "review")

    if review["proposal_id"] != proposal["proposal_id"]:
        raise ValueError("Review proposal_id does not match the proposal.")

    if review["decision"] != "accepted":
        raise ValueError("Only an accepted proposal review can be admitted.")

    _require_non_empty_string(review["rationale"], "review.rationale")

    results = _require_list(
        review["criterion_results"],
        "review.criterion_results",
    )

    observed_ids: set[str] = set()

    for index, item in enumerate(results):
        path = "review.criterion_results[" + str(index) + "]"
        result = _require_mapping(item, path)

        _require_keys(
            result,
            frozenset({"criterion_id", "result", "observations"}),
            path,
        )

        criterion_id = _require_non_empty_string(
            result["criterion_id"], path + ".criterion_id"
        )
        if criterion_id not in REVIEW_CRITERIA:
            raise ValueError("Unknown review criterion: " + criterion_id)

        if criterion_id in observed_ids:
            raise ValueError("Duplicate review criterion: " + criterion_id)
        observed_ids.add(criterion_id)

        if result["result"] != "met":
            raise ValueError(
                "Every review criterion must be 'met' for admission."
            )

        observations = _require_list(
            result["observations"], path + ".observations"
        )
        for observation in observations:
            _require_non_empty_string(
                observation, path + ".observations item"
            )

    if observed_ids != REVIEW_CRITERIA:
        raise ValueError(
            "Review must contain every required criterion exactly once."
        )


def _validate_named_description(
    item: Mapping[str, Any],
    field_name: str,
    path: str,
) -> None:
    _require_non_empty_string(item[field_name], path + "." + field_name)


def _validate_definition(
    proposal: Mapping[str, Any],
    definition: Mapping[str, Any],
) -> None:
    _require_keys(definition, DEFINITION_REQUIRED_KEYS, "definition")

    operation_id = _require_non_empty_string(
        definition["operation_id"], "definition.operation_id"
    )
    if operation_id != proposal["operation_id"]:
        raise ValueError(
            "Definition operation_id does not match the proposal."
        )

    _require_non_empty_string(
        definition["description"], "definition.description"
    )

    capabilities = _require_unique_strings(
        definition["required_capabilities"],
        "definition.required_capabilities",
    )
    if not capabilities:
        raise ValueError("At least one required capability must be declared.")

    proposal_parameters = {
        item["name"]: item
        for item in proposal["parameters"]
    }
    definition_parameter_names: list[str] = []

    for index, item in enumerate(_require_list(
        definition["parameters"], "definition.parameters"
    )):
        path = "definition.parameters[" + str(index) + "]"
        parameter = _require_mapping(item, path)

        _require_keys(
            parameter,
            frozenset({"name", "data_type", "required", "description"}),
            path,
        )

        name = _require_non_empty_string(parameter["name"], path + ".name")
        data_type = _require_non_empty_string(
            parameter["data_type"], path + ".data_type"
        )
        if data_type not in DATA_TYPES:
            raise ValueError("Unsupported parameter data_type: " + data_type)

        _require_boolean(parameter["required"], path + ".required")
        _require_non_empty_string(
            parameter["description"], path + ".description"
        )
        definition_parameter_names.append(name)

        proposal_parameter = proposal_parameters.get(name)
        if proposal_parameter is None:
            raise ValueError(
                "Definition parameter is absent from the proposal: " + name
            )

        if parameter["required"] != proposal_parameter["required"]:
            raise ValueError(
                "Required flag does not match proposal parameter: " + name
            )

        proposal_type = proposal_parameter.get("value_type")
        if proposal_type is None:
            raise ValueError(
                "Proposal parameter has no explicit value_type: " + name
            )
        if proposal_type not in DATA_TYPES:
            raise ValueError(
                "Proposal parameter has unsupported value_type: " + name
            )
        if proposal_type != data_type:
            raise ValueError(
                "Parameter type does not match proposal parameter: " + name
            )

        if proposal_parameter.get("default_value") is not None:
            raise ValueError(
                "Proposal parameter default_value cannot be represented "
                "by ParameterDefinition: " + name
            )

    if len(definition_parameter_names) != len(set(definition_parameter_names)):
        raise ValueError("Definition parameter names must be unique.")

    if set(definition_parameter_names) != set(proposal_parameters):
        raise ValueError(
            "Definition parameters must match proposal parameters exactly."
        )

    result_schema = _require_mapping(
        definition["result_schema"], "definition.result_schema"
    )
    _require_keys(result_schema, frozenset({"fields"}), "result_schema")

    result_names: list[str] = []
    for index, item in enumerate(_require_list(
        result_schema["fields"], "definition.result_schema.fields"
    )):
        path = "definition.result_schema.fields[" + str(index) + "]"
        field = _require_mapping(item, path)
        _require_keys(
            field,
            frozenset({"name", "data_type", "required", "description"}),
            path,
        )
        result_names.append(
            _require_non_empty_string(field["name"], path + ".name")
        )
        data_type = _require_non_empty_string(
            field["data_type"], path + ".data_type"
        )
        if data_type not in DATA_TYPES:
            raise ValueError("Unsupported result field data_type: " + data_type)
        _require_boolean(field["required"], path + ".required")
        _require_non_empty_string(field["description"], path + ".description")

    if len(result_names) != len(set(result_names)):
        raise ValueError("Result field names must be unique.")

    preconditions = _require_mapping(
        definition["preconditions"], "definition.preconditions"
    )
    _require_keys(
        preconditions,
        frozenset({"environment", "resources", "application"}),
        "definition.preconditions",
    )
    for group_name in ("environment", "resources", "application"):
        for index, item in enumerate(_require_list(
            preconditions[group_name],
            "definition.preconditions." + group_name,
        )):
            path = "definition.preconditions." + group_name + "[" + str(index) + "]"
            condition = _require_mapping(item, path)
            _require_keys(
                condition,
                frozenset({"condition_id", "description"}),
                path,
            )
            _require_non_empty_string(
                condition["condition_id"], path + ".condition_id"
            )
            _require_non_empty_string(
                condition["description"], path + ".description"
            )

    effects = _require_mapping(definition["effects"], "definition.effects")
    effect_groups = (
        "state_changes",
        "resource_changes",
        "external_effects",
    )
    _require_keys(effects, frozenset(effect_groups), "definition.effects")

    for group_name in effect_groups:
        for index, item in enumerate(_require_list(
            effects[group_name], "definition.effects." + group_name
        )):
            path = "definition.effects." + group_name + "[" + str(index) + "]"
            effect = _require_mapping(item, path)
            _require_keys(
                effect,
                frozenset({
                    "description",
                    "scope",
                    "persistence",
                    "reversibility",
                }),
                path,
            )
            for field_name in (
                "description",
                "scope",
                "persistence",
                "reversibility",
            ):
                _require_non_empty_string(
                    effect[field_name], path + "." + field_name
                )

    authorization_ids: list[str] = []
    for index, item in enumerate(_require_list(
        definition["authorization_requirements"],
        "definition.authorization_requirements",
    )):
        path = "definition.authorization_requirements[" + str(index) + "]"
        requirement = _require_mapping(item, path)
        _require_keys(
            requirement,
            frozenset({"requirement_id", "description", "consent_required"}),
            path,
        )
        authorization_ids.append(
            _require_non_empty_string(
                requirement["requirement_id"], path + ".requirement_id"
            )
        )
        _require_non_empty_string(
            requirement["description"], path + ".description"
        )
        _require_boolean(
            requirement["consent_required"], path + ".consent_required"
        )

    if len(authorization_ids) != len(set(authorization_ids)):
        raise ValueError("Authorization requirement identifiers must be unique.")

    implementation_ids: list[str] = []
    for index, item in enumerate(_require_list(
        definition["implementations"], "definition.implementations"
    )):
        path = "definition.implementations[" + str(index) + "]"
        implementation = _require_mapping(item, path)
        _require_keys(implementation, frozenset({"implementation_id"}), path)
        implementation_ids.append(
            _require_non_empty_string(
                implementation["implementation_id"],
                path + ".implementation_id",
            )
        )

    if not implementation_ids:
        raise ValueError("At least one implementation must be declared.")
    if len(implementation_ids) != len(set(implementation_ids)):
        raise ValueError("Implementation identifiers must be unique.")

    verification = _require_mapping(
        definition["verification"], "definition.verification"
    )
    _require_keys(
        verification,
        frozenset({"criteria", "evidence", "scope"}),
        "definition.verification",
    )

    criteria_ids: list[str] = []
    for index, item in enumerate(_require_list(
        verification["criteria"], "definition.verification.criteria"
    )):
        path = "definition.verification.criteria[" + str(index) + "]"
        criterion = _require_mapping(item, path)
        _require_keys(
            criterion,
            frozenset({"criterion_id", "description"}),
            path,
        )
        criterion_id = _require_non_empty_string(
            criterion["criterion_id"], path + ".criterion_id"
        )
        if not IDENTIFIER_PATTERN.fullmatch(criterion_id):
            raise ValueError("Invalid verification criterion identifier.")
        criteria_ids.append(criterion_id)
        _require_non_empty_string(
            criterion["description"], path + ".description"
        )

    if not criteria_ids:
        raise ValueError("At least one verification criterion is required.")
    if len(criteria_ids) != len(set(criteria_ids)):
        raise ValueError("Verification criterion identifiers must be unique.")

    evidence = _require_list(
        verification["evidence"], "definition.verification.evidence"
    )
    for item in evidence:
        _require_non_empty_string(
            item, "definition.verification.evidence item"
        )

    _require_non_empty_string(
        verification["scope"], "definition.verification.scope"
    )

    # Every declared proposal-level operational statement must be represented
    # by the corresponding complete definition section.
    definition_condition_text = {
        item["description"]
        for group in preconditions.values()
        for item in group
    }
    definition_effect_text = {
        item["description"]
        for group in effects.values()
        for item in group
    }
    definition_authorization_text = {
        item["description"]
        for item in definition["authorization_requirements"]
    }
    definition_verification_text = {
        item["description"]
        for item in verification["criteria"]
    }

    for field_name, represented in (
        ("preconditions", definition_condition_text),
        ("effects", definition_effect_text),
        ("authorization_requirements", definition_authorization_text),
        ("verification_criteria", definition_verification_text),
    ):
        missing = set(proposal[field_name]) - represented
        if missing:
            raise ValueError(
                "Definition does not represent all proposal "
                + field_name + ": " + ", ".join(sorted(missing))
            )


def validate_catalog_admission(
    proposal: Mapping[str, Any],
    review: Mapping[str, Any],
    definition: Mapping[str, Any],
) -> None:
    """Validate the proposal, its accepted review, and its full definition."""
    proposal = _require_mapping(proposal, "proposal")
    review = _require_mapping(review, "review")
    definition = _require_mapping(definition, "definition")

    _validate_proposal(proposal)
    _validate_review(proposal, review)
    _validate_definition(proposal, definition)

    operation_id = definition["operation_id"]
    if operation_id in OPERATION_CATALOG:
        raise ValueError(
            "Operation is already present in the authoritative catalog: "
            + operation_id
        )


def prepare_catalog_admission(
    proposal: Mapping[str, Any],
    review: Mapping[str, Any],
    definition: Mapping[str, Any],
) -> CatalogAdmissionCandidate:
    """Validate and freeze the exact documents proposed for catalog admission."""
    validate_catalog_admission(proposal, review, definition)

    proposal_json = _canonical_json(proposal, "proposal")
    review_json = _canonical_json(review, "review")
    definition_json = _canonical_json(definition, "definition")

    fingerprint_payload = json.dumps(
        {
            "proposal": json.loads(proposal_json),
            "review": json.loads(review_json),
            "definition": json.loads(definition_json),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )

    fingerprint = hashlib.sha256(
        fingerprint_payload.encode("utf-8")
    ).hexdigest()

    return CatalogAdmissionCandidate(
        proposal_json=proposal_json,
        review_json=review_json,
        definition_json=definition_json,
        fingerprint=fingerprint,
    )


def approve_catalog_admission(
    candidate: CatalogAdmissionCandidate,
    *,
    approver: str,
    rationale: str,
) -> CatalogAdmissionApproval:
    """Create an explicit approval bound to the candidate's fingerprint."""
    if not isinstance(candidate, CatalogAdmissionCandidate):
        raise TypeError("candidate must be a CatalogAdmissionCandidate.")

    _require_non_empty_string(approver, "approver")
    _require_non_empty_string(rationale, "rationale")

    return CatalogAdmissionApproval(
        candidate_fingerprint=candidate.fingerprint,
        approver=approver,
        rationale=rationale,
    )


def _definition_from_document(
    document: Mapping[str, Any],
) -> OperationDefinition:
    parameters = [
        ParameterDefinition(**item)
        for item in document["parameters"]
    ]

    result_schema = ResultSchema(
        fields=[
            FieldDefinition(**item)
            for item in document["result_schema"]["fields"]
        ]
    )

    preconditions_document = document["preconditions"]
    preconditions = Preconditions(
        environment=[
            ConditionDefinition(**item)
            for item in preconditions_document["environment"]
        ],
        resources=[
            ConditionDefinition(**item)
            for item in preconditions_document["resources"]
        ],
        application=[
            ConditionDefinition(**item)
            for item in preconditions_document["application"]
        ],
    )

    effects_document = document["effects"]
    effects = Effects(
        state_changes=[
            EffectDefinition(**item)
            for item in effects_document["state_changes"]
        ],
        resource_changes=[
            EffectDefinition(**item)
            for item in effects_document["resource_changes"]
        ],
        external_effects=[
            EffectDefinition(**item)
            for item in effects_document["external_effects"]
        ],
    )

    authorization_requirements = [
        AuthorizationRequirement(**item)
        for item in document["authorization_requirements"]
    ]

    implementations = [
        ImplementationReference(**item)
        for item in document["implementations"]
    ]

    verification_document = document["verification"]
    verification = VerificationDefinition(
        criteria=tuple(
            VerificationCriterion(**item)
            for item in verification_document["criteria"]
        ),
        evidence=tuple(verification_document["evidence"]),
        scope=verification_document["scope"],
    )

    return OperationDefinition(
        operation_id=document["operation_id"],
        description=document["description"],
        parameters=parameters,
        required_capabilities=list(document["required_capabilities"]),
        result_schema=result_schema,
        preconditions=preconditions,
        effects=effects,
        authorization_requirements=authorization_requirements,
        implementations=implementations,
        verification=verification,
    )


def materialize_approved_operation(
    candidate: CatalogAdmissionCandidate,
    approval: CatalogAdmissionApproval,
) -> OperationDefinition:
    """Materialize a typed operation only when approval matches the snapshot."""
    if not isinstance(candidate, CatalogAdmissionCandidate):
        raise TypeError("candidate must be a CatalogAdmissionCandidate.")
    if not isinstance(approval, CatalogAdmissionApproval):
        raise TypeError("approval must be a CatalogAdmissionApproval.")

    if approval.candidate_fingerprint != candidate.fingerprint:
        raise ValueError("Approval does not match this admission candidate.")

    proposal = json.loads(candidate.proposal_json)
    review = json.loads(candidate.review_json)
    definition_document = json.loads(candidate.definition_json)

    validate_catalog_admission(proposal, review, definition_document)

    calculated_candidate = prepare_catalog_admission(
        proposal,
        review,
        definition_document,
    )
    if calculated_candidate.fingerprint != candidate.fingerprint:
        raise ValueError("Candidate contents do not match their fingerprint.")

    return _definition_from_document(definition_document)


def _render_python_expression(value: Any, indent: int = 0) -> str:
    """Render supported catalog values as deterministic Python expressions."""
    prefix = " " * indent

    if is_dataclass(value) and not isinstance(value, type):
        class_name = type(value).__name__
        rendered_fields = [
            (
                f"{' ' * (indent + 4)}{item.name}="
                f"{_render_python_expression(getattr(value, item.name), indent + 4)},"
            )
            for item in fields(value)
        ]

        return (
            f"{class_name}(\n"
            + "\n".join(rendered_fields)
            + f"\n{prefix})"
        )

    if isinstance(value, list):
        if not value:
            return "[]"

        items = [
            f"{' ' * (indent + 4)}"
            f"{_render_python_expression(item, indent + 4)},"
            for item in value
        ]

        return "[\n" + "\n".join(items) + f"\n{prefix}]"

    if isinstance(value, tuple):
        if not value:
            return "()"

        items = [
            f"{' ' * (indent + 4)}"
            f"{_render_python_expression(item, indent + 4)},"
            for item in value
        ]

        return "(\n" + "\n".join(items) + f"\n{prefix})"

    if value is None or isinstance(value, (str, bool, int, float)):
        return repr(value)

    raise TypeError(
        f"Unsupported value for Python source generation: {type(value).__name__}."
    )


def render_approved_operation_source(
    candidate: CatalogAdmissionCandidate,
    approval: CatalogAdmissionApproval,
) -> str:
    """Render an approved operation as a catalog dictionary entry.

    The returned fragment is intended for explicit human review and
    incorporation into OPERATION_CATALOG. It does not modify the catalog.
    """
    definition = materialize_approved_operation(candidate, approval)

    return (
        f"        {definition.operation_id!r}: "
        f"{_render_python_expression(definition, indent=8)},"
    )