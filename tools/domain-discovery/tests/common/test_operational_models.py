import unittest
import json
import sys
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[2])
)

from common.models.operational_models import (
    OperationalProposal,
    ProposalParameter,
    PROPOSAL_STATUSES,
)

from common.models.domain_models import to_json


class OperationalProposalTests(unittest.TestCase):

    def create_proposal(self):
        parameter = ProposalParameter(
            parameter_id="output_path",
            name="Ruta de salida",
            description="Ubicación donde se guardará el archivo.",
            value_type="file_path",
            required=True,
        )

        return OperationalProposal(
            proposal_id="proposal-create-presentation",
            operation_id="create_presentation",
            name="Crear presentación",
            description="Crear una presentación a partir de contenido.",
            parameters=(parameter,),
            semantic_action_refs=("create_presentation",),
            technical_entity_refs=("presentation",),
            technical_member_refs=("presentations_add",),
            preconditions=("El contenido de origen debe estar disponible.",),
            effects=("Se crea un archivo de presentación.",),
            authorization_requirements=("Escritura en el destino.",),
            verification_criteria=("El archivo de salida debe existir.",),
        )

    def test_proposal_creation(self):
        proposal = self.create_proposal()

        self.assertEqual(proposal.operation_id, "create_presentation")
        self.assertEqual(proposal.status, "proposed")

    def test_initial_status_is_proposed(self):
        proposal = self.create_proposal()

        self.assertEqual(proposal.status, "proposed")
        self.assertIn("proposed", PROPOSAL_STATUSES)

    def test_all_supported_statuses_are_declared(self):
        self.assertEqual(
            set(PROPOSAL_STATUSES),
            {
                "proposed",
                "reviewed",
                "rejected",
                "accepted_for_catalog_review",
            },
        )

    def test_invalid_status_is_rejected(self):
        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="operation-1",
                name="Test",
                description="Test proposal",
                status="enabled",
            )

    def test_duplicate_parameter_ids_are_rejected(self):
        parameter = ProposalParameter(
            parameter_id="path",
            name="Path",
            description="Output path",
        )

        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="operation-1",
                name="Test",
                description="Test proposal",
                parameters=(parameter, parameter),
            )

    def test_duplicate_semantic_references_are_rejected(self):
        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="operation-1",
                name="Test",
                description="Test proposal",
                semantic_action_refs=("create", "create"),
            )

    def test_json_serialization(self):
        proposal = self.create_proposal()

        data = json.loads(to_json(proposal))

        self.assertEqual(
            data["operation_id"],
            "create_presentation",
        )
        self.assertEqual(
            data["parameters"][0]["parameter_id"],
            "output_path",
        )
        self.assertEqual(data["status"], "proposed")

    def test_empty_operation_id_is_rejected(self):
        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="",
                name="Test",
                description="Test proposal",
            )

    def test_list_collections_are_normalized_to_tuples(self):
        parameter = ProposalParameter(
            parameter_id="path",
            name="Ruta",
            description="Ruta de salida.",
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create",
            name="Crear",
            description="Crear un archivo.",
            parameters=[parameter],
            semantic_action_refs=["create"],
            preconditions=["Source must exist."],
        )

        self.assertIsInstance(proposal.parameters, tuple)
        self.assertIsInstance(proposal.semantic_action_refs, tuple)
        self.assertIsInstance(proposal.preconditions, tuple)

    def test_invalid_parameter_element_type_is_rejected(self):
        with self.assertRaises(TypeError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="create",
                name="Crear",
                description="Crear un archivo.",
                parameters=["not-a-parameter"],
            )

    def test_invalid_evidence_element_type_is_rejected(self):
        with self.assertRaises(TypeError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="create",
                name="Crear",
                description="Crear un archivo.",
                evidence=["not-an-evidence-reference"],
            )

    def test_empty_parameter_fields_are_rejected(self):
        with self.assertRaises(ValueError):
            ProposalParameter(
                parameter_id="",
                name="Ruta",
                description="Ruta de salida.",
            )

        with self.assertRaises(ValueError):
            ProposalParameter(
                parameter_id="path",
                name="",
                description="Ruta de salida.",
            )

        with self.assertRaises(ValueError):
            ProposalParameter(
                parameter_id="path",
                name="Ruta",
                description="",
            )

    def test_empty_references_are_rejected(self):
        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="create",
                name="Crear",
                description="Crear un archivo.",
                semantic_action_refs=("create", ""),
            )

    def test_empty_preconditions_are_rejected(self):
        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="create",
                name="Crear",
                description="Crear un archivo.",
                preconditions=(" ",),
            )

    def test_invalid_collection_type_is_rejected(self):
        with self.assertRaises(TypeError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="create",
                name="Crear",
                description="Crear un archivo.",
                effects="Creates a file.",
            )

    def test_empty_status_is_rejected(self):
        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="create",
                name="Crear",
                description="Crear un archivo.",
                status="",
            )

if __name__ == "__main__":
    unittest.main()
