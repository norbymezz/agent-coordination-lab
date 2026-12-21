"""Tests for information-resolution models and resolver contract."""

import unittest

from coordinator.information_resolution import (
    GoalDefinition,
    GoalParameterBinding,
    InformationRequirement,
    InformationResolver,
    ResolutionAttempt,
    ResolutionCandidate,
    ResolutionContext,
    ResolutionResult,
    ResolutionSelection,
    ResolvedInformation,
    ResourceReference,
)


class InformationRequirementTests(unittest.TestCase):
    def test_requirement_describes_information_not_operation_parameter(self):
        requirement = InformationRequirement(
            requirement_id="source_document",
            description="The text document to use as the source.",
            kind="file",
            constraints={"extensions": [".txt"]},
        )

        self.assertEqual(requirement.kind, "file")
        self.assertEqual(requirement.constraints["extensions"], [".txt"])
        self.assertTrue(requirement.required)

    def test_requirement_constraints_are_read_only(self):
        requirement = InformationRequirement(
            requirement_id="source",
            description="Source document.",
            kind="file",
            constraints={"extension": ".txt"},
        )

        with self.assertRaises(TypeError):
            requirement.constraints["extension"] = ".md"

    def test_requirement_validates_identity_and_required_flag(self):
        with self.assertRaises(ValueError):
            InformationRequirement("", "Source", "file")
        with self.assertRaises(TypeError):
            InformationRequirement(
                "source", "Source", "file", required="yes"
            )


class GoalDefinitionTests(unittest.TestCase):
    def test_goal_preserves_its_information_requirements(self):
        source = InformationRequirement(
            "source", "Source document", "file"
        )
        destination = InformationRequirement(
            "destination", "Destination folder", "directory", required=False
        )
        goal = GoalDefinition(
            "create_document",
            "Create a document from a source file.",
            (source, destination),
        )

        self.assertEqual(goal.information_requirements, (source, destination))

    def test_goal_rejects_duplicate_requirement_ids(self):
        requirement = InformationRequirement("source", "Source", "file")
        with self.assertRaises(ValueError):
            GoalDefinition("goal", "Description", (requirement, requirement))


    def test_goal_declares_information_to_operation_parameter_bindings(self):
        source = InformationRequirement("source", "Source file", "file")
        output = InformationRequirement("output", "Output file", "file")
        bindings = (
            GoalParameterBinding("source", "extract_slide_content", "input_path"),
            GoalParameterBinding("output", "create_slide_from_text", "output_path"),
        )
        goal = GoalDefinition(
            "create_slide",
            "Create a slide from a source file.",
            (source, output),
            parameter_bindings=bindings,
        )

        self.assertEqual(goal.parameter_bindings, bindings)

    def test_goal_rejects_binding_to_unknown_requirement(self):
        with self.assertRaises(ValueError):
            GoalDefinition(
                "goal",
                "Description",
                (InformationRequirement("source", "Source", "file"),),
                parameter_bindings=(
                    GoalParameterBinding("missing", "operation", "input"),
                ),
            )

    def test_goal_rejects_duplicate_operation_parameter_bindings(self):
        source = InformationRequirement("source", "Source", "file")
        with self.assertRaises(ValueError):
            GoalDefinition(
                "goal",
                "Description",
                (source,),
                parameter_bindings=(
                    GoalParameterBinding("source", "operation", "input"),
                    GoalParameterBinding("source", "operation", "input"),
                ),
            )

    def test_goal_normalizes_parameter_bindings_to_tuple(self):
        source = InformationRequirement("source", "Source", "file")
        binding = GoalParameterBinding("source", "operation", "input")
        goal = GoalDefinition(
            "goal", "Description", (source,), parameter_bindings=[binding]
        )
        self.assertEqual(goal.parameter_bindings, (binding,))


class ResolutionContextTests(unittest.TestCase):
    def setUp(self):
        self.requirement = InformationRequirement(
            "source", "Source text file", "file"
        )
        self.first = ResourceReference(
            "local_file", "resource-1", {"name": "first.txt", "path": "C:/a/first.txt"}
        )
        self.second = ResourceReference(
            "local_file", "resource-2", {"name": "second.txt", "path": "C:/a/second.txt"}
        )
        self.third = ResourceReference(
            "local_file", "resource-3", {"name": "third.txt", "path": "C:/a/third.txt"}
        )

    def test_context_preserves_candidates_across_resolution_turns(self):
        initial = ResolutionContext(
            requirements=(self.requirement,),
            candidates=(
                ResolutionCandidate("source", self.first, "First file"),
                ResolutionCandidate("source", self.second, "Second file"),
                ResolutionCandidate("source", self.third, "Third file"),
            ),
            attempts=(ResolutionAttempt("source", "ambiguous"),),
        )

        selected = ResolutionSelection("source", self.second)
        continued = ResolutionContext(
            requirements=initial.requirements,
            candidates=initial.candidates,
            selections=(selected,),
            attempts=initial.attempts
            + (ResolutionAttempt("source", "resolved", "User selected candidate 2."),),
            resolved_information=(
                ResolvedInformation(
                    "source",
                    {"name": "second.txt"},
                    resource_reference=self.second,
                ),
            ),
        )

        self.assertEqual(len(continued.candidates), 3)
        self.assertEqual(continued.selections[0].resource_reference, self.second)
        self.assertEqual(
            continued.resolved_information[0].resource_reference.resource_id,
            "resource-2",
        )
        self.assertEqual(len(continued.attempts), 2)

    def test_context_rejects_unknown_requirement_references(self):
        with self.assertRaises(ValueError):
            ResolutionContext(
                requirements=(self.requirement,),
                candidates=(
                    ResolutionCandidate("other", self.first),
                ),
            )

    def test_context_rejects_duplicate_resolved_values(self):
        with self.assertRaises(ValueError):
            ResolutionContext(
                requirements=(self.requirement,),
                resolved_information=(
                    ResolvedInformation("source", "one"),
                    ResolvedInformation("source", "two"),
                ),
            )

    def test_context_normalizes_iterables_to_tuples(self):
        context = ResolutionContext(requirements=[self.requirement])
        self.assertIsInstance(context.requirements, tuple)


class ResolutionResultTests(unittest.TestCase):
    def test_supports_all_resolution_outcomes(self):
        context = ResolutionContext()
        for status in ("resolved", "ambiguous", "unavailable", "needs_user_input"):
            with self.subTest(status=status):
                result = ResolutionResult(status, context)
                self.assertEqual(result.status, status)
                self.assertIs(result.context, context)

    def test_ambiguous_result_can_carry_a_clarifying_question(self):
        reference = ResourceReference("local_file", "file-2")
        context = ResolutionContext(
            requirements=(InformationRequirement("source", "Source file", "file"),),
            candidates=(ResolutionCandidate("source", reference),),
        )
        result = ResolutionResult(
            "ambiguous",
            context,
            question="Which of these files should I use?",
        )

        self.assertEqual(result.question, "Which of these files should I use?")
        self.assertEqual(len(result.context.candidates), 1)

    def test_rejects_unknown_status(self):
        with self.assertRaises(ValueError):
            ResolutionResult("pending", ResolutionContext())


class InformationResolverContractTests(unittest.TestCase):
    def test_resolver_is_an_explicit_implementation_contract(self):
        class StubResolver(InformationResolver):
            def resolve(self, requirements, context):
                return ResolutionResult("resolved", context)

        requirement = InformationRequirement("source", "Source file", "file")
        context = ResolutionContext(requirements=(requirement,))
        result = StubResolver().resolve((requirement,), context)

        self.assertEqual(result.status, "resolved")
        self.assertIs(result.context, context)

    def test_resolver_cannot_be_instantiated_without_implementation(self):
        with self.assertRaises(TypeError):
            InformationResolver()


if __name__ == "__main__":
    unittest.main()
