
import json
import sys
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[2])
)

from common.models.application_models import (
    ApplicationIdentity,
    ApplicationInstallation,
    ApplicationMechanism,
    ApplicationProfile,
)

from common.models.domain_models import (
    EvidenceReference,
    SourceReference,
    to_dict,
    to_json,
)


SCHEMA_DIR = (
    Path(__file__).resolve().parents[2]
    / "common"
    / "schemas"
)


def load_schema(filename):
    with (SCHEMA_DIR / filename).open(
        "r",
        encoding="utf-8",
    ) as file:
        return json.load(file)


def create_registry(common_schema):
    return Registry().with_resource(
        common_schema["$id"],
        Resource.from_contents(common_schema),
    )


class ApplicationModelTests(unittest.TestCase):

    def create_source(self):
        return SourceReference(
            source_id="office-installation",
            uri="file:///C:/Program Files/Microsoft Office",
            title="Microsoft Office installation",
        )

    def create_evidence(self, locator):
        return EvidenceReference(
            source_id="office-installation",
            locator=locator,
            excerpt="Discovered application information",
        )

    def create_application(self):
        return ApplicationIdentity(
            application_id="microsoft-powerpoint",
            name="Microsoft PowerPoint",
            publisher="Microsoft Corporation",
            evidence=(
                self.create_evidence("application.identity"),
            ),
        )

    def create_installation(self):
        return ApplicationInstallation(
            installation_id="powerpoint-installation-1",
            version="16.0.12345",
            platform="Windows 11",
            architecture="x64",
            edition="Microsoft 365",
            install_location="C:/Program Files/Microsoft Office",
            evidence=(
                self.create_evidence("application.version"),
            ),
        )

    def create_mechanism(self):
        return ApplicationMechanism(
            mechanism_id="com",
            description="Component Object Model automation",
            evidence=(
                self.create_evidence("automation.com"),
            ),
        )

    def create_profile(self):
        return ApplicationProfile(
            profile_id="powerpoint-profile-1",
            application=self.create_application(),
            installation=self.create_installation(),
            mechanisms=(self.create_mechanism(),),
            sources=(self.create_source(),),
            generated_at="2026-12-23T10:00:00Z",
            schema_version="1.0",
        )

    def test_application_identity_creation(self):
        application = self.create_application()

        self.assertEqual(
            application.application_id,
            "microsoft-powerpoint",
        )
        self.assertEqual(
            application.name,
            "Microsoft PowerPoint",
        )
        self.assertEqual(len(application.evidence), 1)

    def test_application_installation_creation(self):
        installation = self.create_installation()

        self.assertEqual(
            installation.installation_id,
            "powerpoint-installation-1",
        )
        self.assertEqual(installation.version, "16.0.12345")
        self.assertEqual(installation.architecture, "x64")
        self.assertEqual(installation.edition, "Microsoft 365")

    def test_application_installation_optional_fields(self):
        installation = ApplicationInstallation(
            installation_id="installation-1",
            version="1.0",
            platform="Windows",
        )

        self.assertIsNone(installation.architecture)
        self.assertIsNone(installation.edition)
        self.assertIsNone(installation.install_location)

    def test_application_mechanism_creation(self):
        mechanism = self.create_mechanism()

        self.assertEqual(mechanism.mechanism_id, "com")
        self.assertEqual(len(mechanism.evidence), 1)

    def test_application_profile_creation(self):
        profile = self.create_profile()

        self.assertEqual(
            profile.profile_id,
            "powerpoint-profile-1",
        )
        self.assertEqual(
            profile.application.application_id,
            "microsoft-powerpoint",
        )
        self.assertEqual(
            profile.installation.version,
            "16.0.12345",
        )
        self.assertEqual(len(profile.mechanisms), 1)
        self.assertEqual(len(profile.sources), 1)

    def test_models_are_immutable(self):
        application = self.create_application()
        installation = self.create_installation()
        mechanism = self.create_mechanism()
        profile = self.create_profile()

        with self.assertRaises(FrozenInstanceError):
            application.name = "Changed"

        with self.assertRaises(FrozenInstanceError):
            installation.version = "2.0"

        with self.assertRaises(FrozenInstanceError):
            mechanism.description = "Changed"

        with self.assertRaises(FrozenInstanceError):
            profile.profile_id = "changed"

    def test_empty_required_fields_are_rejected(self):
        invalid_applications = (
            {"application_id": "", "name": "Name", "publisher": "Publisher"},
            {"application_id": "app", "name": "", "publisher": "Publisher"},
            {"application_id": "app", "name": "Name", "publisher": ""},
        )

        for values in invalid_applications:
            with self.subTest(values=values):
                with self.assertRaises(ValueError):
                    ApplicationIdentity(**values)

        invalid_installations = (
            {
                "installation_id": "",
                "version": "1.0",
                "platform": "Windows",
            },
            {
                "installation_id": "installation",
                "version": "",
                "platform": "Windows",
            },
            {
                "installation_id": "installation",
                "version": "1.0",
                "platform": "",
            },
        )

        for values in invalid_installations:
            with self.subTest(values=values):
                with self.assertRaises(ValueError):
                    ApplicationInstallation(**values)

        with self.assertRaises(ValueError):
            ApplicationMechanism(
                mechanism_id="",
                description="Description",
            )

        with self.assertRaises(ValueError):
            ApplicationMechanism(
                mechanism_id="com",
                description="",
            )

    def test_empty_optional_installation_fields_are_rejected(self):
        optional_fields = (
            "architecture",
            "edition",
            "install_location",
        )

        for field in optional_fields:
            with self.subTest(field=field):
                values = {
                    "installation_id": "installation-1",
                    "version": "1.0",
                    "platform": "Windows",
                    field: "",
                }

                with self.assertRaises(ValueError):
                    ApplicationInstallation(**values)

    def test_profile_required_fields_are_rejected(self):
        application = self.create_application()
        installation = self.create_installation()

        with self.assertRaises(ValueError):
            ApplicationProfile(
                profile_id="",
                application=application,
                installation=installation,
                generated_at="2026-12-23T10:00:00Z",
            )

        with self.assertRaises(ValueError):
            ApplicationProfile(
                profile_id="profile-1",
                application=application,
                installation=installation,
                generated_at="",
            )

        with self.assertRaises(ValueError):
            ApplicationProfile(
                profile_id="profile-1",
                application=application,
                installation=installation,
                generated_at="2026-12-23T10:00:00Z",
                schema_version="",
            )

    def test_invalid_nested_model_types_are_rejected(self):
        installation = self.create_installation()

        with self.assertRaises(TypeError):
            ApplicationProfile(
                profile_id="profile-1",
                application="not-an-application",
                installation=installation,
                generated_at="2026-12-23T10:00:00Z",
            )

        with self.assertRaises(TypeError):
            ApplicationProfile(
                profile_id="profile-1",
                application=self.create_application(),
                installation="not-an-installation",
                generated_at="2026-12-23T10:00:00Z",
            )

    def test_list_collections_are_normalized_to_tuples(self):
        evidence = self.create_evidence("application.identity")
        source = self.create_source()

        application = ApplicationIdentity(
            application_id="application-1",
            name="Application",
            publisher="Publisher",
            evidence=[evidence],
        )

        installation = ApplicationInstallation(
            installation_id="installation-1",
            version="1.0",
            platform="Windows",
            evidence=[evidence],
        )

        mechanism = ApplicationMechanism(
            mechanism_id="com",
            description="COM automation",
            evidence=[evidence],
        )

        profile = ApplicationProfile(
            profile_id="profile-1",
            application=application,
            installation=installation,
            mechanisms=[mechanism],
            sources=[source],
            generated_at="2026-12-23T10:00:00Z",
        )

        self.assertIsInstance(application.evidence, tuple)
        self.assertIsInstance(installation.evidence, tuple)
        self.assertIsInstance(mechanism.evidence, tuple)
        self.assertIsInstance(profile.mechanisms, tuple)
        self.assertIsInstance(profile.sources, tuple)

    def test_invalid_collection_types_are_rejected(self):
        with self.assertRaises(TypeError):
            ApplicationProfile(
                profile_id="profile-1",
                application=self.create_application(),
                installation=self.create_installation(),
                mechanisms="not-a-collection",
                generated_at="2026-12-23T10:00:00Z",
            )

        with self.assertRaises(TypeError):
            ApplicationProfile(
                profile_id="profile-1",
                application=self.create_application(),
                installation=self.create_installation(),
                mechanisms=["not-a-mechanism"],
                generated_at="2026-12-23T10:00:00Z",
            )

        with self.assertRaises(TypeError):
            ApplicationProfile(
                profile_id="profile-1",
                application=self.create_application(),
                installation=self.create_installation(),
                sources=["not-a-source"],
                generated_at="2026-12-23T10:00:00Z",
            )

    def test_duplicate_mechanism_ids_are_rejected(self):
        mechanism_a = ApplicationMechanism(
            mechanism_id="com",
            description="COM",
        )
        mechanism_b = ApplicationMechanism(
            mechanism_id="com",
            description="Component Object Model",
        )

        with self.assertRaises(ValueError):
            ApplicationProfile(
                profile_id="profile-1",
                application=self.create_application(),
                installation=self.create_installation(),
                mechanisms=(mechanism_a, mechanism_b),
                generated_at="2026-12-23T10:00:00Z",
            )

    def test_duplicate_source_ids_are_rejected(self):
        source_a = self.create_source()
        source_b = SourceReference(
            source_id="office-installation",
            uri="file:///another-location",
            title="Another source",
        )

        with self.assertRaises(ValueError):
            ApplicationProfile(
                profile_id="profile-1",
                application=self.create_application(),
                installation=self.create_installation(),
                sources=(source_a, source_b),
                generated_at="2026-12-23T10:00:00Z",
            )

    def test_unknown_application_evidence_source_is_rejected(self):
        application = ApplicationIdentity(
            application_id="application-1",
            name="Application",
            publisher="Publisher",
            evidence=(
                EvidenceReference(
                    source_id="missing-source",
                    locator="application.identity",
                ),
            ),
        )

        with self.assertRaises(ValueError):
            ApplicationProfile(
                profile_id="profile-1",
                application=application,
                installation=self.create_installation(),
                sources=(self.create_source(),),
                generated_at="2026-12-23T10:00:00Z",
            )

    def test_unknown_installation_evidence_source_is_rejected(self):
        installation = ApplicationInstallation(
            installation_id="installation-1",
            version="1.0",
            platform="Windows",
            evidence=(
                EvidenceReference(
                    source_id="missing-source",
                    locator="application.version",
                ),
            ),
        )

        with self.assertRaises(ValueError):
            ApplicationProfile(
                profile_id="profile-1",
                application=self.create_application(),
                installation=installation,
                sources=(self.create_source(),),
                generated_at="2026-12-23T10:00:00Z",
            )

    def test_unknown_mechanism_evidence_source_is_rejected(self):
        mechanism = ApplicationMechanism(
            mechanism_id="com",
            description="COM automation",
            evidence=(
                EvidenceReference(
                    source_id="missing-source",
                    locator="automation.com",
                ),
            ),
        )

        with self.assertRaises(ValueError):
            ApplicationProfile(
                profile_id="profile-1",
                application=self.create_application(),
                installation=self.create_installation(),
                mechanisms=(mechanism,),
                sources=(self.create_source(),),
                generated_at="2026-12-23T10:00:00Z",
            )

    def test_dictionary_serialization(self):
        profile = self.create_profile()
        data = to_dict(profile)

        self.assertIsInstance(data, dict)
        self.assertEqual(
            data["application"]["name"],
            "Microsoft PowerPoint",
        )
        self.assertEqual(
            data["installation"]["version"],
            "16.0.12345",
        )
        self.assertEqual(
            data["mechanisms"][0]["mechanism_id"],
            "com",
        )
        self.assertEqual(
            data["sources"][0]["source_id"],
            "office-installation",
        )

    def test_json_serialization(self):
        profile = self.create_profile()

        serialized = to_json(profile)
        data = json.loads(serialized)

        self.assertEqual(
            data["profile_id"],
            "powerpoint-profile-1",
        )
        self.assertEqual(
            data["application"]["application_id"],
            "microsoft-powerpoint",
        )
        self.assertIsInstance(data["mechanisms"], list)
        self.assertIsInstance(data["sources"], list)


class ApplicationProfileSchemaTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.common_schema = load_schema("common.schema.json")
        cls.schema = load_schema(
            "application-profile.schema.json"
        )

        Draft202012Validator.check_schema(cls.common_schema)
        Draft202012Validator.check_schema(cls.schema)

        cls.registry = create_registry(cls.common_schema)

        cls.validator = Draft202012Validator(
            cls.schema,
            registry=cls.registry,
        )

    def create_document(self):
        source = SourceReference(
            source_id="office-installation",
            uri="file:///C:/Program Files/Microsoft Office",
            title="Microsoft Office installation",
        )

        evidence = EvidenceReference(
            source_id="office-installation",
            locator="application.version",
            excerpt="Version information",
        )

        application = ApplicationIdentity(
            application_id="microsoft-powerpoint",
            name="Microsoft PowerPoint",
            publisher="Microsoft Corporation",
            evidence=(evidence,),
        )

        installation = ApplicationInstallation(
            installation_id="powerpoint-installation-1",
            version="16.0.12345",
            platform="Windows 11",
            architecture="x64",
            edition="Microsoft 365",
            install_location="C:/Program Files/Microsoft Office",
            evidence=(evidence,),
        )

        mechanism = ApplicationMechanism(
            mechanism_id="com",
            description="Component Object Model automation",
            evidence=(evidence,),
        )

        profile = ApplicationProfile(
            profile_id="powerpoint-profile-1",
            application=application,
            installation=installation,
            mechanisms=(mechanism,),
            sources=(source,),
            generated_at="2026-12-23T10:00:00Z",
            schema_version="1.0",
        )

        return to_dict(profile)

    def assert_valid_document(self, document):
        errors = list(
            self.validator.iter_errors(document)
        )

        self.assertEqual(
            errors,
            [],
            "\n".join(error.message for error in errors),
        )

    def test_application_profile_matches_schema(self):
        self.assert_valid_document(self.create_document())

    def test_schema_accepts_null_optional_installation_fields(self):
        document = self.create_document()

        document["installation"]["architecture"] = None
        document["installation"]["edition"] = None
        document["installation"]["install_location"] = None

        self.assert_valid_document(document)

    def test_schema_accepts_empty_collections(self):
        document = self.create_document()

        document["application"]["evidence"] = []
        document["installation"]["evidence"] = []
        document["mechanisms"] = []
        document["sources"] = []

        self.assert_valid_document(document)

    def test_schema_rejects_missing_required_property(self):
        document = self.create_document()
        del document["profile_id"]

        self.assertFalse(self.validator.is_valid(document))

    def test_schema_rejects_unknown_top_level_property(self):
        document = self.create_document()
        document["unexpected"] = "value"

        self.assertFalse(self.validator.is_valid(document))

    def test_schema_rejects_unknown_nested_property(self):
        document = self.create_document()
        document["application"]["unexpected"] = "value"

        self.assertFalse(self.validator.is_valid(document))

    def test_schema_rejects_invalid_mechanism_type(self):
        document = self.create_document()
        document["mechanisms"] = ["com"]

        self.assertFalse(self.validator.is_valid(document))

    def test_schema_rejects_invalid_source_reference(self):
        document = self.create_document()
        document["sources"][0].pop("source_id")

        self.assertFalse(self.validator.is_valid(document))

    def test_schema_rejects_invalid_evidence_reference(self):
        document = self.create_document()
        document["application"]["evidence"][0].pop("locator")

        self.assertFalse(self.validator.is_valid(document))


if __name__ == "__main__":
    unittest.main()
