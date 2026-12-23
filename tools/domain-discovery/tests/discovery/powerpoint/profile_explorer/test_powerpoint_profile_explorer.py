import os
from pathlib import Path
from dataclasses import FrozenInstanceError
import ctypes
from types import SimpleNamespace
import json

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from common.models.domain_models import to_dict
import discovery.powerpoint.profile_explorer.powerpoint_profile_explorer as profile_explorer
import pytest

from discovery.powerpoint.profile_explorer import (
    DiscoveryIssue,
    PowerPointProfileBuilder,
    PowerPointProfileExplorer,
    PowerPointProfileDiscoveryResult,
    WindowsEnvironment,
)

from discovery.powerpoint.profile_explorer import (
    WindowsEnvironmentCollector,
)

def make_environment(**overrides):
    values = {
        "prog_id": "PowerPoint.Application",
        "clsid": "{91493441-5A91-11CF-8700-00AA0060263B}",
        "local_server": (
            r"C:\Program Files\Microsoft Office\Office15\POWERPNT.EXE"
            " /AUTOMATION"
        ),
        "executable_path": (
            r"C:\Program Files\Microsoft Office\Office15\POWERPNT.EXE"
        ),
        "product_name": "Microsoft Office 2013",
        "company_name": "Microsoft Corporation",
        "product_version": "15.0.5579.1001",
        "typelib_id": "{91493440-5A91-11CF-8700-00AA0060263B}",
        "typelib_versions": (
            (
                "2.b",
                "win32",
                r"C:\Program Files\Microsoft Office\Office15\MSPPT.OLB",
            ),
            (
                "2.b",
                "win64",
                r"C:\Program Files\Microsoft Office\Office15\MSPPT.OLB",
            ),
        ),
        "operating_system": "Windows",
        "os_version": "10.0.26300",
        "os_architecture": "x64",
        "executable_architecture": "x64",
    }

    values.update(overrides)
    return WindowsEnvironment(**values)


class TestPowerPointProfileBuilder:

    def test_builds_profile_from_complete_environment(self):
        result = PowerPointProfileBuilder.build(make_environment())

        assert result.profile is not None
        assert result.issues == ()

        profile = result.profile

        assert profile.application.application_id == "microsoft-powerpoint"
        assert profile.application.name == "Microsoft PowerPoint"
        assert profile.application.publisher == "Microsoft Corporation"

        assert profile.installation.version == "15.0.5579.1001"
        assert profile.installation.platform == "Windows"
        assert profile.installation.architecture == "x64"

        assert len(profile.mechanisms) == 1
        assert profile.mechanisms[0].mechanism_id == "com"

    def test_profile_has_reproducible_installation_identity(self):
        first = PowerPointProfileBuilder.build(make_environment())
        second = PowerPointProfileBuilder.build(make_environment())

        assert first.profile.installation.installation_id == (
            second.profile.installation.installation_id
        )

        assert first.profile.profile_id == second.profile.profile_id

    def test_profile_is_immutable(self):
        result = PowerPointProfileBuilder.build(make_environment())

        with pytest.raises(FrozenInstanceError):
            result.profile.installation.version = "different"

    def test_missing_required_metadata_prevents_profile_creation(self):
        environment = make_environment(product_version=None)

        result = PowerPointProfileBuilder.build(environment)

        assert result.profile is None
        assert len(result.issues) == 1
        assert result.issues[0].code == (
            "insufficient_installation_metadata"
        )
        assert "product_version" in result.issues[0].message

    def test_missing_com_registration_does_not_add_com_mechanism(self):
        environment = make_environment(
            clsid=None,
            local_server=None,
        )

        result = PowerPointProfileBuilder.build(environment)

        assert result.profile is not None
        assert result.profile.mechanisms == ()
        assert any(
            issue.code == "com_mechanism_not_confirmed"
            for issue in result.issues
        )

    def test_missing_executable_architecture_is_allowed(self):
        environment = make_environment(
            executable_architecture=None,
        )

        result = PowerPointProfileBuilder.build(environment)

        assert result.profile is not None
        assert result.profile.installation.architecture is None

    def test_missing_typelib_registration_does_not_prevent_profile(self):
        environment = make_environment(typelib_versions=())

        result = PowerPointProfileBuilder.build(environment)

        assert result.profile is not None
        assert result.profile.mechanisms[0].mechanism_id == "com"

    def test_evidence_references_existing_sources(self):
        result = PowerPointProfileBuilder.build(make_environment())

        profile = result.profile
        source_ids = {
            source.source_id
            for source in profile.sources
        }

        evidence = (
            profile.application.evidence
            + profile.installation.evidence
        )

        for mechanism in profile.mechanisms:
            evidence += mechanism.evidence

        assert evidence

        assert all(
            item.source_id in source_ids
            for item in evidence
        )

    def test_typelib_registration_source_and_evidence_are_preserved(self):
        result = PowerPointProfileBuilder.build(make_environment())

        profile = result.profile

        source_ids = {
            source.source_id
            for source in profile.sources
        }

        assert "powerpoint_typelib_registration" in source_ids

        mechanism_evidence = (
            profile.mechanisms[0].evidence
        )

        typelib_evidence = [
            item
            for item in mechanism_evidence
            if item.source_id == "powerpoint_typelib_registration"
        ]

        assert len(typelib_evidence) == 2

        assert {
            (item.locator, item.excerpt)
            for item in typelib_evidence
        } == {
            (
                "2.b\\0\\win32",
                r"C:\Program Files\Microsoft Office\Office15\MSPPT.OLB",
            ),
            (
                "2.b\\0\\win64",
                r"C:\Program Files\Microsoft Office\Office15\MSPPT.OLB",
            ),
        }

    def test_optional_install_location_is_none_without_executable(self):
        environment = make_environment(executable_path=None)

        result = PowerPointProfileBuilder.build(environment)

        assert result.profile is not None
        assert result.profile.installation.install_location is None

    def test_generated_profile_serializes_and_matches_schema(self):
        result = PowerPointProfileBuilder.build(make_environment())

        assert result.profile is not None

        schema_dir = (
            Path(__file__).resolve().parents[4]
            / "common"
            / "schemas"
        )

        with (schema_dir / "common.schema.json").open(
            "r",
            encoding="utf-8",
        ) as file:
            common_schema = json.load(file)

        with (schema_dir / "application-profile.schema.json").open(
            "r",
            encoding="utf-8",
        ) as file:
            schema = json.load(file)

        Draft202012Validator.check_schema(common_schema)
        Draft202012Validator.check_schema(schema)

        registry = Registry().with_resource(
            common_schema["$id"],
            Resource.from_contents(common_schema),
        )

        validator = Draft202012Validator(
            schema,
            registry=registry,
        )

        document = to_dict(result.profile)

        errors = list(validator.iter_errors(document))

        assert errors == [], "\n".join(
            error.message for error in errors
        )

        mechanism_evidence = document["mechanisms"][0]["evidence"]

        typelib_evidence = [
            item
            for item in mechanism_evidence
            if item["source_id"] == "powerpoint_typelib_registration"
        ]

        assert len(typelib_evidence) == 2

class FakeCollector:

    def __init__(self, environment, issues=()):
        self.environment = environment
        self.issues = tuple(issues)

    def collect(self):
        return self.environment, self.issues


class TestPowerPointProfileExplorer:

    def test_discover_combines_collection_and_build_issues(self):
        collection_issue = DiscoveryIssue(
            "collection_warning",
            "A simulated collection warning.",
        )

        collector = FakeCollector(
            make_environment(clsid=None, local_server=None),
            issues=(collection_issue,),
        )

        explorer = PowerPointProfileExplorer(
            collector=collector,
        )

        result = explorer.discover()

        assert result.profile is not None

        issue_codes = [
            issue.code
            for issue in result.issues
        ]

        assert issue_codes == [
            "collection_warning",
            "com_mechanism_not_confirmed",
        ]

    def test_discover_returns_profile_from_collector(self):
        explorer = PowerPointProfileExplorer(
            collector=FakeCollector(make_environment())
        )

        result = explorer.discover()

        assert isinstance(result, PowerPointProfileDiscoveryResult)
        assert result.profile is not None
        assert result.profile.application.name == "Microsoft PowerPoint"

    def test_discover_returns_no_profile_when_metadata_is_incomplete(self):
        explorer = PowerPointProfileExplorer(
            collector=FakeCollector(
                make_environment(product_name=None)
            )
        )

        result = explorer.discover()

        assert result.profile is None
        assert any(
            issue.code == "insufficient_installation_metadata"
            for issue in result.issues
        )


class FakeRegistryKey:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class FakeRegistry:
    HKEY_CLASSES_ROOT = "HKCR"

    def __init__(self, values=None, subkeys=None):
        self.values = values or {}
        self.subkeys = subkeys or {}

    def OpenKey(self, root, path):
        full_path = f"{root}\\{path}"

        if full_path not in self.values and full_path not in self.subkeys:
            raise OSError("Registry key not found")

        return FakeRegistryKey(full_path)

    def QueryValueEx(self, key, value_name):
        if key.path not in self.values:
            raise OSError("Registry value not found")

        return self.values[key.path], 1

    def EnumKey(self, key, index):
        entries = self.subkeys.get(key.path, [])

        if index >= len(entries):
            raise OSError("No more registry keys")

        return entries[index]


class TestWindowsEnvironmentCollector:

    def test_collects_com_registration(self):
        prog_id = "PowerPoint.Application"
        clsid = "{91493441-5A91-11CF-8700-00AA0060263B}"
        local_server = r"C:\Office\POWERPNT.EXE /AUTOMATION"

        registry = FakeRegistry(
            values={
                f"HKCR\\{prog_id}\\CLSID": clsid,
                f"HKCR\\CLSID\\{clsid}\\LocalServer32": local_server,
            }
        )

        collector = WindowsEnvironmentCollector(
            registry_module=registry
        )

        environment, issues = collector.collect()

        assert environment.prog_id == prog_id
        assert environment.clsid == clsid
        assert environment.local_server == local_server

        issue_codes = {
            issue.code
            for issue in issues
        }

        assert issue_codes == {
            "executable_not_resolved",
            "typelib_registration_not_found",
        }

    def test_reports_missing_progid_registration(self):
        collector = WindowsEnvironmentCollector(FakeRegistry())

        environment, issues = collector.collect()

        assert environment.clsid is None
        assert any(
            issue.code == "com_registration_not_found"
            for issue in issues
        )

    def test_reports_missing_local_server(self):
        registry = FakeRegistry(
            values={
                r"HKCR\PowerPoint.Application\CLSID":
                    "{91493441-5A91-11CF-8700-00AA0060263B}",
            }
        )

        environment, issues = WindowsEnvironmentCollector(
            registry
        ).collect()

        assert environment.clsid is not None
        assert environment.local_server is None
        assert any(
            issue.code == "com_server_not_found"
            for issue in issues
        )

    def test_collects_typelib_platform_registrations(self):
        typelib_path = (
            r"HKCR\TypeLib\{91493440-5A91-11CF-8700-00AA0060263B}"
        )
        version_path = typelib_path + r"\2.b"

        registry = FakeRegistry(
            values={
                version_path + r"\0\win32": r"C:\Office\MSPPT.OLB",
                version_path + r"\0\win64": r"C:\Office\MSPPT.OLB",
            },
            subkeys={
                typelib_path: ["2.b"],
            },
        )

        collector = WindowsEnvironmentCollector(registry)

        versions = collector._read_typelib_versions()

        assert versions == (
            ("2.b", "win32", r"C:\Office\MSPPT.OLB"),
            ("2.b", "win64", r"C:\Office\MSPPT.OLB"),
        )

    def test_collects_only_registered_typelib_platform(self):
        typelib_path = (
            r"HKCR\TypeLib\{91493440-5A91-11CF-8700-00AA0060263B}"
        )
        version_path = typelib_path + r"\2.b"

        registry = FakeRegistry(
            values={
                version_path + r"\0\win64": r"C:\Office\MSPPT.OLB",
            },
            subkeys={
                typelib_path: ["2.b"],
            },
        )

        collector = WindowsEnvironmentCollector(registry)

        versions = collector._read_typelib_versions()

        assert versions == (
            ("2.b", "win64", r"C:\Office\MSPPT.OLB"),
        )

    def test_returns_empty_typelib_registrations_when_missing(self):
        collector = WindowsEnvironmentCollector(FakeRegistry())

        assert collector._read_typelib_versions() == ()

    def test_resolves_quoted_executable_path(self, tmp_path):
        executable = tmp_path / "Microsoft Office" / "POWERPNT.EXE"
        executable.parent.mkdir()
        executable.touch()

        local_server = f'"{executable}" /AUTOMATION'

        resolved = WindowsEnvironmentCollector._resolve_executable(
            local_server
        )

        assert resolved == str(executable.resolve())

    def test_resolves_unquoted_executable_path_with_automation_argument(
        self,
        tmp_path,
    ):
        executable = tmp_path / "Microsoft Office" / "POWERPNT.EXE"
        executable.parent.mkdir()
        executable.touch()

        local_server = f"{executable} /AUTOMATION"

        resolved = WindowsEnvironmentCollector._resolve_executable(
            local_server
        )

        assert resolved == str(executable.resolve())

    def test_accepts_dos_83_executable_path(self, monkeypatch):
        short_path = (
            r"C:\PROGRA~1\MICROS~3\Office15\POWERPNT.EXE"
        )

        monkeypatch.setattr(
            Path,
            "is_file",
            lambda self: True,
        )

        resolved = WindowsEnvironmentCollector._resolve_executable(
            short_path + " /AUTOMATION"
        )

        assert resolved == (
            r"C:\Program Files\Microsoft Office\Office15\POWERPNT.EXE"
        )

    def test_returns_none_for_invalid_or_missing_executable(self):
        assert (
            WindowsEnvironmentCollector._resolve_executable(None)
            is None
        )

        assert (
            WindowsEnvironmentCollector._resolve_executable("")
            is None
        )

        assert (
            WindowsEnvironmentCollector._resolve_executable(
                '"" /AUTOMATION'
            )
            is None
        )

        assert (
            WindowsEnvironmentCollector._resolve_executable(
                r"C:\Missing\POWERPNT.EXE /AUTOMATION"
            )
            is None
        )

    @staticmethod
    def _write_pe_file(path, machine):
        content = bytearray(0x86)

        content[0:2] = b"MZ"
        content[0x3C:0x40] = (0x80).to_bytes(4, "little")
        content[0x80:0x84] = b"PE\0\0"
        content[0x84:0x86] = machine.to_bytes(2, "little")

        path.write_bytes(content)
        return str(path)

    def test_reads_x86_pe_architecture(self, tmp_path):
        executable = self._write_pe_file(
            tmp_path / "x86.exe",
            0x014C,
        )

        assert WindowsEnvironmentCollector._read_pe_architecture(
            executable
        ) == "x86"

    def test_reads_x64_pe_architecture(self, tmp_path):
        executable = self._write_pe_file(
            tmp_path / "x64.exe",
            0x8664,
        )

        assert WindowsEnvironmentCollector._read_pe_architecture(
            executable
        ) == "x64"

    def test_reads_arm64_pe_architecture(self, tmp_path):
        executable = self._write_pe_file(
            tmp_path / "arm64.exe",
            0xAA64,
        )

        assert WindowsEnvironmentCollector._read_pe_architecture(
            executable
        ) == "arm64"

    def test_returns_none_for_unknown_pe_machine(self, tmp_path):
        executable = self._write_pe_file(
            tmp_path / "unknown.exe",
            0x9999,
        )

        assert WindowsEnvironmentCollector._read_pe_architecture(
            executable
        ) is None

    def test_returns_none_for_invalid_dos_signature(self, tmp_path):
        executable = tmp_path / "invalid.exe"
        executable.write_bytes(b"XX" + bytes(128))

        assert WindowsEnvironmentCollector._read_pe_architecture(
            str(executable)
        ) is None

    def test_returns_none_for_invalid_pe_signature(self, tmp_path):
        executable = tmp_path / "invalid_pe.exe"
        content = bytearray(0x86)

        content[0:2] = b"MZ"
        content[0x3C:0x40] = (0x80).to_bytes(4, "little")
        content[0x80:0x84] = b"NOPE"

        executable.write_bytes(content)

        assert WindowsEnvironmentCollector._read_pe_architecture(
            str(executable)
        ) is None

    def test_returns_none_for_missing_or_empty_executable_path(self):
        assert WindowsEnvironmentCollector._read_pe_architecture(
            None
        ) is None

        assert WindowsEnvironmentCollector._read_pe_architecture(
            "missing.exe"
        ) is None

class FakeWin32Function:
    def __init__(self, callback):
        self.callback = callback
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self.callback(*args)


class FakeVersionApi:
    def __init__(
        self,
        file_info_size=128,
        file_info_success=True,
        translation_success=True,
        translation_size=4,
        string_values=None,
        null_fields=(),
    ):
        self.file_info_size = file_info_size
        self.file_info_success = file_info_success
        self.translation_success = translation_success
        self.translation_size = translation_size
        self.string_values = string_values or {}
        self.null_fields = set(null_fields)

        self.translation = (ctypes.c_ushort * 2)(
            0x0409,
            0x04B0,
        )
        self.string_buffers = {}

        self.GetFileVersionInfoSizeW = FakeWin32Function(
            lambda *args: self.file_info_size
        )

        self.GetFileVersionInfoW = FakeWin32Function(
            lambda *args: self.file_info_success
        )

        self.VerQueryValueW = FakeWin32Function(
            self._ver_query_value
        )

    @staticmethod
    def _write_pointer(output_pointer, value):
        pointer = ctypes.cast(
            output_pointer,
            ctypes.POINTER(ctypes.c_void_p),
        )
        pointer[0] = value

    @staticmethod
    def _write_size(output_size, value):
        size = ctypes.cast(
            output_size,
            ctypes.POINTER(ctypes.c_uint),
        )
        size[0] = value

    def _ver_query_value(
        self,
        buffer,
        query,
        output_pointer,
        output_size,
    ):
        if query == "\\VarFileInfo\\Translation":
            if not self.translation_success:
                return 0

            self._write_pointer(
                output_pointer,
                ctypes.cast(self.translation, ctypes.c_void_p),
            )
            self._write_size(
                output_size,
                self.translation_size,
            )
            return 1

        field_by_key = {
            "ProductName": "product_name",
            "CompanyName": "company_name",
            "ProductVersion": "product_version",
        }

        key = query.rsplit("\\", 1)[-1]
        field = field_by_key.get(key)

        if field is None or field not in self.string_values:
            return 0

        if field in self.null_fields:
            self._write_pointer(output_pointer, None)
            self._write_size(output_size, 0)
            return 1

        value = self.string_values[field]
        string_buffer = ctypes.create_unicode_buffer(value)
        self.string_buffers[field] = string_buffer

        self._write_pointer(
            output_pointer,
            ctypes.cast(string_buffer, ctypes.c_void_p),
        )
        self._write_size(
            output_size,
            len(value) + 1,
        )

        return 1

class TestPowerPointVersionInfo:
    def setup_method(self):
        self.executable_path = r"C:\Office\POWERPNT.EXE"

    def _install_fake_api(self, monkeypatch, api):
        monkeypatch.setattr(
            profile_explorer.os,
            "name",
            "nt",
        )

        monkeypatch.setattr(
            profile_explorer.ctypes,
            "windll",
            SimpleNamespace(version=api),
            raising=False,
        )

    def test_returns_empty_when_version_resources_are_missing(
        self,
        monkeypatch,
    ):
        api = FakeVersionApi(file_info_size=0)
        self._install_fake_api(monkeypatch, api)

        result = WindowsEnvironmentCollector._read_version_info(
            self.executable_path
        )

        assert result == {}

    def test_returns_empty_when_file_version_info_fails(
        self,
        monkeypatch,
    ):
        api = FakeVersionApi(file_info_success=False)
        self._install_fake_api(monkeypatch, api)

        result = WindowsEnvironmentCollector._read_version_info(
            self.executable_path
        )

        assert result == {}

    def test_returns_empty_when_translation_query_fails(
        self,
        monkeypatch,
    ):
        api = FakeVersionApi(translation_success=False)
        self._install_fake_api(monkeypatch, api)

        result = WindowsEnvironmentCollector._read_version_info(
            self.executable_path
        )

        assert result == {}

    def test_returns_empty_when_translation_data_is_incomplete(
        self,
        monkeypatch,
    ):
        translation = (ctypes.c_ushort * 2)(0x0409, 0x04B0)

        api = FakeVersionApi(
            translation_success=True,
            translation_size=ctypes.sizeof(ctypes.c_ushort),
        )

        def incomplete_translation(
            buffer,
            query,
            output_pointer,
            output_size,
        ):
            pointer = ctypes.cast(
                output_pointer,
                ctypes.POINTER(ctypes.c_void_p),
            )
            pointer[0] = ctypes.cast(
                translation,
                ctypes.c_void_p,
            )

            size = ctypes.cast(
                output_size,
                ctypes.POINTER(ctypes.c_uint),
            )
            size[0] = ctypes.sizeof(ctypes.c_ushort)

            return 1

        api.VerQueryValueW = FakeWin32Function(
            incomplete_translation
        )

        self._install_fake_api(monkeypatch, api)

        result = WindowsEnvironmentCollector._read_version_info(
            self.executable_path
        )

        assert result == {}

    def test_reads_all_version_metadata(self, monkeypatch):
        api = FakeVersionApi(
            string_values={
                "product_name": "Microsoft Office 2013",
                "company_name": "Microsoft Corporation",
                "product_version": "15.0.5579.1001",
            }
        )
        self._install_fake_api(monkeypatch, api)

        result = WindowsEnvironmentCollector._read_version_info(
            self.executable_path
        )

        assert result == {
            "product_name": "Microsoft Office 2013",
            "company_name": "Microsoft Corporation",
            "product_version": "15.0.5579.1001",
        }

    def test_reads_only_available_version_metadata(self, monkeypatch):
        api = FakeVersionApi(
            string_values={
                "product_name": "Microsoft Office 2013",
                "product_version": "15.0.5579.1001",
            }
        )
        self._install_fake_api(monkeypatch, api)

        result = WindowsEnvironmentCollector._read_version_info(
            self.executable_path
        )

        assert result == {
            "product_name": "Microsoft Office 2013",
            "product_version": "15.0.5579.1001",
        }

    def test_ignores_empty_version_metadata(self, monkeypatch):
        api = FakeVersionApi(
            string_values={
                "product_name": "",
                "company_name": "   ",
                "product_version": "15.0.5579.1001",
            }
        )
        self._install_fake_api(monkeypatch, api)

        result = WindowsEnvironmentCollector._read_version_info(
            self.executable_path
        )

        assert result == {
            "product_version": "15.0.5579.1001",
        }

    def test_ignores_null_version_metadata_pointer(self, monkeypatch):
        api = FakeVersionApi(
            string_values={
                "product_name": "Microsoft Office 2013",
                "company_name": "Microsoft Corporation",
                "product_version": "15.0.5579.1001",
            },
            null_fields={"company_name"},
        )
        self._install_fake_api(monkeypatch, api)

        result = WindowsEnvironmentCollector._read_version_info(
            self.executable_path
        )

        assert result == {
            "product_name": "Microsoft Office 2013",
            "product_version": "15.0.5579.1001",
        }

    def test_declares_win32_function_signatures(self, monkeypatch):
        api = FakeVersionApi(
            string_values={
                "product_name": "Microsoft Office 2013",
            }
        )
        self._install_fake_api(monkeypatch, api)

        WindowsEnvironmentCollector._read_version_info(
            self.executable_path
        )

        assert api.GetFileVersionInfoSizeW.argtypes == [
            ctypes.c_wchar_p,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        assert api.GetFileVersionInfoSizeW.restype == ctypes.c_uint32

        assert api.GetFileVersionInfoW.argtypes == [
            ctypes.c_wchar_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
        ]
        assert api.GetFileVersionInfoW.restype == ctypes.c_int

        assert api.VerQueryValueW.argtypes == [
            ctypes.c_void_p,
            ctypes.c_wchar_p,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_uint),
        ]
        assert api.VerQueryValueW.restype == ctypes.c_int

class FakeKernel32Function:
    def __init__(self, callback):
        self.callback = callback
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self.callback(*args)


class FakeKernel32:
    def __init__(
        self,
        native_machine=0x8664,
        process_machine=0,
        wow64_result=True,
        provide_is_wow64_process2=True,
        provide_get_native_system_info=True,
    ):
        self.native_machine = native_machine
        self.process_machine = process_machine
        self.wow64_result = wow64_result
        self.provide_is_wow64_process2 = provide_is_wow64_process2
        self.provide_get_native_system_info = (
            provide_get_native_system_info
        )

        self.GetCurrentProcess = FakeKernel32Function(
            lambda: 123
        )

        if provide_is_wow64_process2:
            self.IsWow64Process2 = FakeKernel32Function(
                self._is_wow64_process2
            )

        if provide_get_native_system_info:
            self.GetNativeSystemInfo = FakeKernel32Function(
                self._get_native_system_info
            )

    def _is_wow64_process2(
        self,
        process,
        process_machine_pointer,
        native_machine_pointer,
    ):
        process_machine = ctypes.cast(
            process_machine_pointer,
            ctypes.POINTER(ctypes.c_ushort),
        )
        native_machine = ctypes.cast(
            native_machine_pointer,
            ctypes.POINTER(ctypes.c_ushort),
        )

        process_machine[0] = self.process_machine
        native_machine[0] = self.native_machine

        return self.wow64_result

    def _get_native_system_info(self, system_info_pointer):
        system_info = ctypes.cast(
            system_info_pointer,
            ctypes.POINTER(ctypes.c_ushort),
        )

        architecture_by_machine = {
            0x014C: 0,
            0x8664: 9,
            0xAA64: 12,
        }

        system_info[0] = architecture_by_machine.get(
            self.native_machine,
            0xFFFF,
        )


class TestWindowsOSArchitecture:
    def _install_fake_kernel32(self, monkeypatch, kernel32):
        monkeypatch.setattr(
            profile_explorer.os,
            "name",
            "nt",
        )

        monkeypatch.setattr(
            profile_explorer.ctypes,
            "windll",
            SimpleNamespace(kernel32=kernel32),
            raising=False,
        )

    def test_detects_x64_using_is_wow64_process2(self, monkeypatch):
        kernel32 = FakeKernel32(native_machine=0x8664)
        self._install_fake_kernel32(monkeypatch, kernel32)

        assert (
            WindowsEnvironmentCollector._read_os_architecture()
            == "x64"
        )

    def test_detects_arm64_using_is_wow64_process2(self, monkeypatch):
        kernel32 = FakeKernel32(native_machine=0xAA64)
        self._install_fake_kernel32(monkeypatch, kernel32)

        assert (
            WindowsEnvironmentCollector._read_os_architecture()
            == "arm64"
        )

    def test_detects_x86_using_is_wow64_process2(self, monkeypatch):
        kernel32 = FakeKernel32(native_machine=0x014C)
        self._install_fake_kernel32(monkeypatch, kernel32)

        assert (
            WindowsEnvironmentCollector._read_os_architecture()
            == "x86"
        )

    def test_uses_native_system_info_when_is_wow64_process2_fails(
        self,
        monkeypatch,
    ):
        kernel32 = FakeKernel32(
            native_machine=0x8664,
            wow64_result=False,
        )
        self._install_fake_kernel32(monkeypatch, kernel32)

        assert (
            WindowsEnvironmentCollector._read_os_architecture()
            == "x64"
        )

    def test_uses_native_system_info_when_is_wow64_process2_is_missing(
        self,
        monkeypatch,
    ):
        kernel32 = FakeKernel32(
            native_machine=0xAA64,
            provide_is_wow64_process2=False,
        )
        self._install_fake_kernel32(monkeypatch, kernel32)

        assert (
            WindowsEnvironmentCollector._read_os_architecture()
            == "arm64"
        )

    def test_returns_none_for_unknown_native_architecture(
        self,
        monkeypatch,
    ):
        kernel32 = FakeKernel32(
            native_machine=0x9999,
            wow64_result=False,
        )
        self._install_fake_kernel32(monkeypatch, kernel32)

        assert (
            WindowsEnvironmentCollector._read_os_architecture()
            is None
        )

    def test_returns_none_when_native_system_info_is_unavailable(
        self,
        monkeypatch,
    ):
        kernel32 = FakeKernel32(
            native_machine=0x8664,
            wow64_result=False,
            provide_get_native_system_info=False,
        )
        self._install_fake_kernel32(monkeypatch, kernel32)

        assert (
            WindowsEnvironmentCollector._read_os_architecture()
            is None
        )