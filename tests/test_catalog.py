"""Tests for typed operation catalog definitions."""

import unittest

from coordinator.catalog import (
    AuthorizationRequirement,
    ConditionDefinition,
    DataType,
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


class CatalogModelTests(unittest.TestCase):
    def test_parameter_and_result_field_preserve_declared_types(self) -> None:
        parameter = ParameterDefinition(
            name="input_path",
            data_type="string",
            required=True,
            description="Path to the source text file.",
        )
        result_field = FieldDefinition(
            name="output_path",
            data_type="string",
            required=True,
            description="Path to the created presentation.",
        )

        self.assertEqual(parameter.data_type, "string")
        self.assertTrue(parameter.required)
        self.assertEqual(result_field.data_type, "string")

    def test_result_schema_defaults_to_no_fields(self) -> None:
        self.assertEqual(ResultSchema().fields, [])

    def test_preconditions_and_effects_have_independent_categories(self) -> None:
        condition = ConditionDefinition(
            condition_id="powerpoint_installed",
            description="PowerPoint is installed.",
        )
        effect = EffectDefinition(
            description="Create a presentation file.",
            scope="The specified output path.",
            persistence="Persistent after the operation completes.",
            reversibility="The created file can be deleted.",
        )
        preconditions = Preconditions(environment=[condition])
        effects = Effects(resource_changes=[effect])

        self.assertEqual(preconditions.environment, [condition])
        self.assertEqual(condition.condition_id, "powerpoint_installed")
        self.assertEqual(preconditions.resources, [])
        self.assertEqual(preconditions.application, [])
        self.assertEqual(effects.resource_changes, [effect])
        self.assertEqual(effects.state_changes, [])
        self.assertEqual(effects.external_effects, [])

    def test_operation_definition_keeps_contract_sections_separate(self) -> None:
        definition = OperationDefinition(
            operation_id="create_slide_from_text",
            description="Create a PowerPoint slide from a text file.",
            parameters=[
                ParameterDefinition(
                    name="input_path",
                    data_type="string",
                    required=True,
                    description="Source text file.",
                ),
                ParameterDefinition(
                    name="output_path",
                    data_type="string",
                    required=True,
                    description="Destination PowerPoint file.",
                ),
            ],
            required_capabilities=["content_extraction", "powerpoint_creation"],
            result_schema=ResultSchema(
                fields=[
                    FieldDefinition(
                        name="output_path",
                        data_type="string",
                        required=True,
                        description="Created presentation path.",
                    )
                ]
            ),
            preconditions=Preconditions(
                application=[
                    ConditionDefinition(
                        condition_id="powerpoint_available",
                        description="PowerPoint is available.",
                    )
                ]
            ),
            effects=Effects(
                resource_changes=[
                    EffectDefinition(
                        description="Create the presentation file.",
                        scope="The requested output path.",
                        persistence="Persistent",
                        reversibility="Can be deleted",
                    )
                ]
            ),
            authorization_requirements=[
                AuthorizationRequirement(
                    requirement_id="write_output_path",
                    description="Permission to write to the output path.",
                    consent_required=True,
                )
            ],
            implementations=[
                ImplementationReference("powerpoint_agent_http")
            ],
            verification=VerificationDefinition(
                criteria=(
                    VerificationCriterion(
                        "slide_content_matches",
                        "The presentation contains the expected slide.",
                    ),
                ),
                evidence=("Independent inspection of the saved PPTX file.",),
                scope="The saved presentation artifact.",
            ),
        )

        self.assertEqual(definition.operation_id, "create_slide_from_text")
        self.assertEqual(
            definition.preconditions.application[0].condition_id,
            "powerpoint_available",
        )
        self.assertEqual(
            definition.authorization_requirements[0].requirement_id,
            "write_output_path",
        )
        self.assertTrue(definition.authorization_requirements[0].consent_required)
        self.assertEqual(len(definition.parameters), 2)
        self.assertEqual(definition.required_capabilities[0], "content_extraction")
        self.assertEqual(definition.implementations[0].implementation_id,
                         "powerpoint_agent_http")
        self.assertEqual(definition.verification.scope,
                         "The saved presentation artifact.")


    def test_consent_requirement_is_explicit_and_type_checked(self) -> None:
        requirement = AuthorizationRequirement(
            requirement_id="write_file",
            description="Create a persistent file.",
            consent_required=True,
        )
        self.assertTrue(requirement.consent_required)
        with self.assertRaises(TypeError):
            AuthorizationRequirement(
                requirement_id="write_file",
                description="Create a persistent file.",
                consent_required="yes",  # type: ignore[arg-type]
            )

    def test_data_type_alias_lists_the_admitted_primitive_types(self) -> None:
        admitted: tuple[DataType, ...] = (
            "string", "integer", "number", "boolean", "object", "array"
        )

        self.assertEqual(len(admitted), 6)


class OperationCatalogTests(unittest.TestCase):
    def test_returns_the_registered_slide_creation_operation(self) -> None:
        from coordinator.catalog import get_operation_definition

        definition = get_operation_definition("create_slide_from_text")

        self.assertIsNotNone(definition)
        assert definition is not None
        self.assertEqual(definition.operation_id, "create_slide_from_text")
        self.assertEqual(
            [parameter.name for parameter in definition.parameters],
            ["content", "output_path"],
        )
        self.assertEqual(
            definition.implementations[0].implementation_id,
            "fixed_http_agent_workflow",
        )
        self.assertTrue(definition.authorization_requirements[0].consent_required)


    def test_extraction_operation_exposes_structured_content_for_references(self):
        from coordinator.catalog import get_operation_definition

        definition = get_operation_definition("extract_slide_content")

        self.assertIsNotNone(definition)
        assert definition is not None
        self.assertEqual(
            [parameter.name for parameter in definition.parameters],
            ["input_path"],
        )
        self.assertEqual(
            [(field.name, field.data_type) for field in definition.result_schema.fields],
            [("content", "object"), ("input_path", "string")],
        )
        self.assertEqual(
            definition.implementations[0].implementation_id,
            "fixed_http_agent_workflow",
        )

    def test_catalog_identifiers_are_non_empty_and_unique(self) -> None:
        from coordinator.catalog import OPERATION_CATALOG

        for definition in OPERATION_CATALOG.values():
            condition_ids = [
                condition.condition_id
                for group in (
                    definition.preconditions.environment,
                    definition.preconditions.resources,
                    definition.preconditions.application,
                )
                for condition in group
            ]
            requirement_ids = [
                requirement.requirement_id
                for requirement in definition.authorization_requirements
            ]

            self.assertTrue(all(condition_ids))
            self.assertEqual(len(condition_ids), len(set(condition_ids)))
            self.assertTrue(all(requirement_ids))
            self.assertEqual(len(requirement_ids), len(set(requirement_ids)))

    def test_returns_none_for_an_unknown_operation(self) -> None:
        from coordinator.catalog import get_operation_definition

        self.assertIsNone(get_operation_definition("unknown_operation"))

    def test_catalog_mapping_is_read_only(self) -> None:
        from coordinator.catalog import OPERATION_CATALOG

        with self.assertRaises(TypeError):
            OPERATION_CATALOG["another_operation"] = OPERATION_CATALOG[
                "create_slide_from_text"
            ]  # type: ignore[index]


if __name__ == "__main__":
    unittest.main()
