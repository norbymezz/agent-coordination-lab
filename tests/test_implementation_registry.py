"""Tests for immutable implementation definitions and Registry."""

import unittest
from dataclasses import FrozenInstanceError

from coordinator.implementations.registry import (
    MISSING,
    ConfigFieldDefinition,
    ConfigurationConstraints,
    ImplementationDefinition,
    Registry,
)


def _invoker(*args, **kwargs):
    return None


def _probe(*args, **kwargs):
    return None


class ConfigurationDefinitionTests(unittest.TestCase):
    def test_validates_and_copies_configuration_specification(self):
        specification = {
            "endpoint": ConfigFieldDefinition(
                data_type="string",
                required=True,
                constraints=ConfigurationConstraints(min_length=1),
            )
        }
        definition = ImplementationDefinition("agent", 10, _invoker, specification)
        specification.clear()

        self.assertIn("endpoint", definition.configuration)
        with self.assertRaises(TypeError):
            definition.configuration["other"] = ConfigFieldDefinition("string")  # type: ignore[index]

    def test_accepts_valid_defaults_and_sensitivity(self):
        definition = ImplementationDefinition(
            "agent", 1, _invoker,
            {
                "token": ConfigFieldDefinition(
                    data_type="string", required=True, default="secret", sensitive=True
                ),
                "enabled": ConfigFieldDefinition(data_type="boolean", default=False),
            },
        )
        self.assertEqual(definition.configuration["token"].default, "secret")
        self.assertTrue(definition.configuration["token"].sensitive)
        self.assertIs(definition.configuration["enabled"].default, False)

    def test_missing_sentinel_is_distinct_from_none(self):
        field = ConfigFieldDefinition(data_type="string")
        self.assertIs(field.default, MISSING)
        with self.assertRaises(ValueError):
            ImplementationDefinition(
                "agent", 1, _invoker,
                {"field": ConfigFieldDefinition(data_type="string", default=None)}
            )

    def test_rejects_invalid_defaults_and_type_coercion(self):
        invalid = [
            ConfigFieldDefinition(data_type="integer", default=True),
            ConfigFieldDefinition(data_type="number", default=float("nan")),
            ConfigFieldDefinition(
                data_type="string",
                default="",
                constraints=ConfigurationConstraints(min_length=1),
            ),
        ]
        for field in invalid:
            with self.subTest(field=field), self.assertRaises(ValueError):
                ImplementationDefinition("agent", 1, _invoker, {"field": field})

    def test_rejects_incompatible_or_invalid_constraints(self):
        invalid_specs = [
            {"field": ConfigFieldDefinition(
                "string", constraints=ConfigurationConstraints(min_length=5, max_length=2)
            )},
            {"field": ConfigFieldDefinition(
                "string", constraints=ConfigurationConstraints(pattern="[")
            )},
            {"field": ConfigFieldDefinition(
                "boolean", constraints=ConfigurationConstraints(minimum=1)
            )},
            {"field": ConfigFieldDefinition(
                "integer", constraints=ConfigurationConstraints(minimum=5, maximum=2)
            )},
        ]
        for specification in invalid_specs:
            with self.subTest(specification=specification), self.assertRaises((ValueError, TypeError)):
                ImplementationDefinition("agent", 1, _invoker, specification)

    def test_rejects_wrong_constraint_types(self):
        with self.assertRaises(ValueError):
            ImplementationDefinition(
                "agent", 1, _invoker,
                {"field": ConfigFieldDefinition(
                    "integer", constraints=ConfigurationConstraints(minimum=True)
                )}
            )

    def test_accepts_integer_default_for_number_but_not_boolean(self):
        definition = ImplementationDefinition(
            "agent", 1, _invoker,
            {"field": ConfigFieldDefinition("number", default=3)}
        )
        self.assertEqual(definition.configuration["field"].default, 3)
        with self.assertRaises(ValueError):
            ImplementationDefinition(
                "agent", 1, _invoker,
                {"field": ConfigFieldDefinition("number", default=True)}
            )

    def test_rejects_empty_or_invalid_field_names(self):
        for name in ("", " field", "field "):
            with self.subTest(name=name), self.assertRaises(ValueError):
                ImplementationDefinition(
                    "agent", 1, _invoker,
                    {name: ConfigFieldDefinition("string")}
                )

    def test_definition_is_frozen_and_requires_callable_invoker(self):
        definition = ImplementationDefinition("agent", 1, _invoker, availability_probe=_probe)
        with self.assertRaises(FrozenInstanceError):
            definition.priority = 2  # type: ignore[misc]
        with self.assertRaises(TypeError):
            ImplementationDefinition("bad", 1, None)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            ImplementationDefinition("bad", 1, _invoker, availability_probe=object())  # type: ignore[arg-type]

    def test_registration_does_not_invoke_probe_or_invoker(self):
        calls = []

        def invoker(*args, **kwargs):
            calls.append("invoker")

        def probe(*args, **kwargs):
            calls.append("probe")

        Registry([ImplementationDefinition("agent", 1, invoker, availability_probe=probe)])
        self.assertEqual(calls, [])


class RegistryTests(unittest.TestCase):
    def test_registers_and_resolves_definitions(self):
        first = ImplementationDefinition("agent-a", 10, _invoker)
        second = ImplementationDefinition("agent-b", 20, _invoker, availability_probe=_probe)
        registry = Registry([first, second])

        self.assertIs(registry.get("agent-a"), first)
        self.assertIs(registry.get("agent-b"), second)
        self.assertIsNone(registry.get("missing"))
        self.assertEqual(len(registry), 2)
        self.assertEqual(set(registry), {"agent-a", "agent-b"})

    def test_rejects_duplicate_identifiers_without_overwriting(self):
        first = ImplementationDefinition("agent", 1, _invoker)
        second = ImplementationDefinition("agent", 2, _invoker)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            Registry([first, second])

    def test_registry_mapping_is_read_only(self):
        definition = ImplementationDefinition("agent", 1, _invoker)
        registry = Registry([definition])
        with self.assertRaises(TypeError):
            registry.definitions["other"] = definition  # type: ignore[index]

    def test_rejects_non_definition_entries(self):
        with self.assertRaises(TypeError):
            Registry([object()])  # type: ignore[list-item]


if __name__ == "__main__":
    unittest.main()
