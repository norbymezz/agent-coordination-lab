
from __future__ import annotations


import ctypes
import os
import platform
import struct
try:
    import winreg
except ImportError:
    winreg = None

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple
from datetime import datetime, timezone

from common.models.application_models import (
    ApplicationIdentity,
    ApplicationInstallation,
    ApplicationMechanism,
    ApplicationProfile,
)

from common.models.domain_models import (
    EvidenceReference,
    SourceReference,
)

POWERPOINT_PROG_ID = "PowerPoint.Application"
POWERPOINT_TYPELIB_ID = "{91493440-5A91-11CF-8700-00AA0060263B}"


@dataclass(frozen=True)
class DiscoveryIssue:
    """Describes a problem encountered during profile discovery."""

    code: str
    message: str


@dataclass(frozen=True)
class WindowsEnvironment:
    """Contains raw facts collected from the Windows environment."""

    prog_id: Optional[str] = None
    clsid: Optional[str] = None
    local_server: Optional[str] = None
    executable_path: Optional[str] = None
    product_name: Optional[str] = None
    company_name: Optional[str] = None
    product_version: Optional[str] = None
    typelib_id: Optional[str] = None
    typelib_versions: Tuple[Tuple[str, str, str], ...] = ()
    operating_system: Optional[str] = None
    os_version: Optional[str] = None
    os_product_name: Optional[str] = None
    os_edition_id: Optional[str] = None
    os_display_version: Optional[str] = None
    os_build_number: Optional[str] = None
    os_architecture: Optional[str] = None
    executable_architecture: Optional[str] = None


@dataclass(frozen=True)
class PowerPointProfileDiscoveryResult:
    """Result of discovering a PowerPoint installation profile."""

    profile: Optional[ApplicationProfile]
    issues: Tuple[DiscoveryIssue, ...] = ()


class WindowsEnvironmentCollector:
    """Reads PowerPoint registration and Windows installation metadata."""

    def __init__(
        self,
        registry_module=None,
        long_path_resolver=None,
    ) -> None:
        self._registry = (
            registry_module
            if registry_module is not None
            else winreg
        )
        self._long_path_resolver = long_path_resolver

    def collect(self) -> tuple[WindowsEnvironment, Tuple[DiscoveryIssue, ...]]:
        if self._registry is None:
            return (
                WindowsEnvironment(),
                (
                    DiscoveryIssue(
                        "windows_registry_unavailable",
                        "Windows registry access is unavailable.",
                    ),
                ),
            )

        issues = []

        prog_id = POWERPOINT_PROG_ID
        clsid = self._read_default_value(
            self._registry.HKEY_CLASSES_ROOT,
            prog_id + r"\CLSID",
        )

        if not clsid:
            issues.append(
                DiscoveryIssue(
                    "com_registration_not_found",
                    "PowerPoint.Application CLSID registration was not found.",
                )
            )

        local_server = None

        if clsid:
            local_server = self._read_default_value(
                self._registry.HKEY_CLASSES_ROOT,
                rf"CLSID\{clsid}\LocalServer32",
            )

        if clsid and not local_server:
            issues.append(
                DiscoveryIssue(
                    "com_server_not_found",
                    "The registered COM LocalServer32 value was not found.",
                )
            )

        executable_path = self._resolve_executable(
            local_server,
            self._long_path_resolver,
        )

        if local_server and not executable_path:
            issues.append(
                DiscoveryIssue(
                    "executable_not_resolved",
                    "The registered PowerPoint executable could not be resolved.",
                )
            )

        version_info = self._read_version_info(executable_path)

        if executable_path and not version_info.get("product_version"):
            issues.append(
                DiscoveryIssue(
                    "version_metadata_not_found",
                    "PowerPoint executable version metadata was not found.",
                )
            )

        executable_architecture = self._read_pe_architecture(
            executable_path
        )

        if executable_path and not executable_architecture:
            issues.append(
                DiscoveryIssue(
                    "executable_architecture_unknown",
                    "The executable architecture could not be determined.",
                )
            )

        typelib_versions = self._read_typelib_versions()

        if not typelib_versions:
            issues.append(
                DiscoveryIssue(
                    "typelib_registration_not_found",
                    "No registered PowerPoint Type Library versions were found.",
                )
            )

        os_metadata = self._read_windows_metadata()

        environment = WindowsEnvironment(
            prog_id=prog_id,
            clsid=clsid,
            local_server=local_server,
            executable_path=executable_path,
            product_name=version_info.get("product_name"),
            company_name=version_info.get("company_name"),
            product_version=version_info.get("product_version"),
            typelib_id=POWERPOINT_TYPELIB_ID,
            typelib_versions=typelib_versions,
            operating_system=platform.system() or None,
            os_version=platform.version() or None,
            os_product_name=os_metadata.get("ProductName"),
            os_edition_id=os_metadata.get("EditionID"),
            os_display_version=os_metadata.get("DisplayVersion"),
            os_build_number=os_metadata.get("CurrentBuildNumber"),
            os_architecture=self._read_os_architecture(),
            executable_architecture=executable_architecture,
        )

        return environment, tuple(issues)

    def _read_default_value(
        self,
        root,
        subkey: str,
    ) -> Optional[str]:
        try:
            with self._registry.OpenKey(root, subkey) as key:
                value, _ = self._registry.QueryValueEx(key, None)

            if isinstance(value, str) and value.strip():
                return value.strip()

        except OSError:
            return None

        return None

    def _read_windows_metadata(self) -> dict[str, Optional[str]]:
        if not hasattr(self._registry, "HKEY_LOCAL_MACHINE"):
            return {}

        subkey = (
            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
        )

        value_names = (
            "ProductName",
            "EditionID",
            "DisplayVersion",
            "CurrentBuildNumber",
        )

        result = {}

        try:
            with self._registry.OpenKey(
                self._registry.HKEY_LOCAL_MACHINE,
                subkey,
            ) as key:
                for value_name in value_names:
                    try:
                        value, _ = self._registry.QueryValueEx(
                            key,
                            value_name,
                        )
                    except OSError:
                        continue

                    if isinstance(value, str) and value.strip():
                        result[value_name] = value.strip()

        except OSError:
            return {}

        return result

    @staticmethod
    def _get_long_path_name(
        path: str,
        kernel32=None,
    ) -> Optional[str]:
        if not path:
            return None

        try:
            if kernel32 is None:
                if os.name != "nt":
                    return path

                kernel32 = ctypes.windll.kernel32

            function = kernel32.GetLongPathNameW

            function.argtypes = [
                ctypes.c_wchar_p,
                ctypes.c_wchar_p,
                ctypes.c_uint32,
            ]
            function.restype = ctypes.c_uint32

            required_size = function(path, None, 0)

            if not required_size:
                return None

            buffer = ctypes.create_unicode_buffer(required_size)

            written = function(
                path,
                buffer,
                required_size,
            )

            if not written or written >= required_size:
                return None

            return buffer.value

        except (AttributeError, OSError, ValueError, TypeError):
            return None

    @staticmethod
    def _resolve_executable(
        local_server: Optional[str],
        long_path_resolver=None,
    ) -> Optional[str]:
        if not local_server:
            return None

        value = local_server.strip()

        if value.startswith('"'):
            end = value.find('"', 1)

            if end <= 1:
                return None

            executable = value[1:end]

        else:
            executable = value.split(" /", 1)[0].strip()

        try:
            expanded = os.path.expandvars(executable)
            resolved = os.path.abspath(expanded)

            if not Path(resolved).is_file():
                return None

            if long_path_resolver is not None:
                return long_path_resolver(resolved) or resolved

            if os.name == "nt":
                return (
                    WindowsEnvironmentCollector._get_long_path_name(
                        resolved
                    )
                    or resolved
                )

            return resolved

        except (OSError, ValueError):
            return None

    @staticmethod
    def _read_version_info(
        executable_path: Optional[str],
    ) -> dict[str, Optional[str]]:
        if not executable_path or os.name != "nt":
            return {}

        try:
            version = ctypes.windll.version

            version.GetFileVersionInfoSizeW.argtypes = [
                ctypes.c_wchar_p,
                ctypes.POINTER(ctypes.c_uint32),
            ]
            version.GetFileVersionInfoSizeW.restype = ctypes.c_uint32

            version.GetFileVersionInfoW.argtypes = [
                ctypes.c_wchar_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_void_p,
            ]
            version.GetFileVersionInfoW.restype = ctypes.c_int

            version.VerQueryValueW.argtypes = [
                ctypes.c_void_p,
                ctypes.c_wchar_p,
                ctypes.POINTER(ctypes.c_void_p),
                ctypes.POINTER(ctypes.c_uint),
            ]
            version.VerQueryValueW.restype = ctypes.c_int

            handle = ctypes.c_uint32()

            size = version.GetFileVersionInfoSizeW(
                executable_path,
                ctypes.byref(handle),
            )

            if not size:
                return {}

            buffer = ctypes.create_string_buffer(size)

            if not version.GetFileVersionInfoW(
                executable_path,
                0,
                size,
                buffer,
            ):
                return {}

            translation_pointer = ctypes.c_void_p()
            translation_size = ctypes.c_uint()

            if not version.VerQueryValueW(
                buffer,
                "\\VarFileInfo\\Translation",
                ctypes.byref(translation_pointer),
                ctypes.byref(translation_size),
            ):
                return {}

            if (
                not translation_pointer.value
                or translation_size.value < 2 * ctypes.sizeof(ctypes.c_ushort)
            ):
                return {}

            translations = ctypes.cast(
                translation_pointer,
                ctypes.POINTER(ctypes.c_ushort),
            )

            language = translations[0]
            code_page = translations[1]

            translation = f"{language:04x}{code_page:04x}"

            result = {}

            for field, key in (
                ("product_name", "ProductName"),
                ("company_name", "CompanyName"),
                ("product_version", "ProductVersion"),
            ):
                value_pointer = ctypes.c_void_p()
                value_size = ctypes.c_uint()

                query = f"\\StringFileInfo\\{translation}\\{key}"

                if version.VerQueryValueW(
                    buffer,
                    query,
                    ctypes.byref(value_pointer),
                    ctypes.byref(value_size),
                ):
                    if not value_pointer.value or not value_size.value:
                        continue

                    value = ctypes.wstring_at(value_pointer.value)

                    if value.strip():
                        result[field] = value.strip()

            return result

        except (AttributeError, OSError, ValueError, TypeError):
            return {}

    def _read_typelib_versions(
        self,
    ) -> Tuple[Tuple[str, str, str], ...]:
        root = self._registry.HKEY_CLASSES_ROOT
        subkey = rf"TypeLib\{POWERPOINT_TYPELIB_ID}"

        try:
            with self._registry.OpenKey(root, subkey) as typelib_key:
                version_entries = []
                index = 0

                while True:
                    try:
                        version = self._registry.EnumKey(
                            typelib_key,
                            index,
                        )
                    except OSError:
                        break

                    index += 1
                    version_path = subkey + "\\" + version

                    for registry_platform in ("win32", "win64"):
                        platform_path = (
                            version_path
                            + "\\0\\"
                            + registry_platform
                        )

                        try:
                            with self._registry.OpenKey(
                                root,
                                platform_path,
                            ) as platform_key:
                                registered_path, _ = (
                                    self._registry.QueryValueEx(
                                        platform_key,
                                        None,
                                    )
                                )

                            version_entries.append(
                                (
                                    version,
                                    registry_platform,
                                    str(registered_path),
                                )
                            )

                        except OSError:
                            continue

                return tuple(version_entries)

        except OSError:
            return ()

    @staticmethod
    def _read_os_architecture() -> Optional[str]:
        if os.name != "nt":
            return None

        architectures = {
            0x014C: "x86",
            0x8664: "x64",
            0xAA64: "arm64",
        }

        try:
            kernel32 = ctypes.windll.kernel32

            get_current_process = kernel32.GetCurrentProcess
            get_current_process.argtypes = []
            get_current_process.restype = ctypes.c_void_p

            if hasattr(kernel32, "IsWow64Process2"):
                is_wow64_process2 = kernel32.IsWow64Process2

                is_wow64_process2.argtypes = [
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_ushort),
                    ctypes.POINTER(ctypes.c_ushort),
                ]
                is_wow64_process2.restype = ctypes.c_int

                process_machine = ctypes.c_ushort()
                native_machine = ctypes.c_ushort()

                result = is_wow64_process2(
                    get_current_process(),
                    ctypes.byref(process_machine),
                    ctypes.byref(native_machine),
                )

                if result:
                    architecture = architectures.get(
                        native_machine.value
                    )

                    if architecture:
                        return architecture

            get_native_system_info = kernel32.GetNativeSystemInfo
            get_native_system_info.argtypes = [
                ctypes.c_void_p,
            ]
            get_native_system_info.restype = None

            system_info = ctypes.create_string_buffer(64)

            get_native_system_info(
                ctypes.cast(system_info, ctypes.c_void_p)
            )

            processor_architecture = ctypes.cast(
                system_info,
                ctypes.POINTER(ctypes.c_ushort),
            )[0]

            processor_architectures = {
                0: "x86",
                5: "arm",
                9: "x64",
                12: "arm64",
            }

            return processor_architectures.get(
                processor_architecture
            )

        except (AttributeError, OSError, ValueError, TypeError):
            return None

    @staticmethod
    def _read_pe_architecture(
        executable_path: Optional[str],
    ) -> Optional[str]:
        if not executable_path:
            return None

        try:
            with open(executable_path, "rb") as executable:
                if executable.read(2) != b"MZ":
                    return None

                executable.seek(0x3C)
                pe_offset_data = executable.read(4)

                if len(pe_offset_data) != 4:
                    return None

                pe_offset = struct.unpack("<I", pe_offset_data)[0]

                executable.seek(pe_offset)

                if executable.read(4) != b"PE\0\0":
                    return None

                machine_data = executable.read(2)

                if len(machine_data) != 2:
                    return None

                machine = struct.unpack("<H", machine_data)[0]

            architectures = {
                0x014C: "x86",
                0x8664: "x64",
                0xAA64: "arm64",
            }

            return architectures.get(machine)

        except (OSError, ValueError, struct.error):
            return None


class PowerPointProfileBuilder:
    """Builds an ApplicationProfile from collected environment facts."""

    @staticmethod
    def build(
        environment: WindowsEnvironment,
    ) -> PowerPointProfileDiscoveryResult:
        issues = []

        required_fields = {
            "product_name": environment.product_name,
            "company_name": environment.company_name,
            "product_version": environment.product_version,
            "operating_system": environment.operating_system,
            "os_version": environment.os_version,
        }

        missing_fields = [
            name
            for name, value in required_fields.items()
            if not value or not value.strip()
        ]

        if missing_fields:
            issues.append(
                DiscoveryIssue(
                    "insufficient_installation_metadata",
                    "Cannot build an application profile. Missing: "
                    + ", ".join(missing_fields),
                )
            )

            return PowerPointProfileDiscoveryResult(
                profile=None,
                issues=tuple(issues),
            )

        sources = []
        application_evidence = []
        installation_evidence = []
        mechanism_evidence = []

        if environment.executable_path:
            sources.append(
                SourceReference(
                    source_id="powerpoint_executable",
                    uri=environment.executable_path,
                    title="PowerPoint executable version information",
                    media_type="application/vnd.microsoft.portable-executable",
                )
            )

            application_evidence.extend(
                (
                    EvidenceReference(
                        source_id="powerpoint_executable",
                        locator="VersionInfo.ProductName",
                        excerpt=environment.product_name,
                    ),
                    EvidenceReference(
                        source_id="powerpoint_executable",
                        locator="VersionInfo.CompanyName",
                        excerpt=environment.company_name,
                    ),
                )
            )

            installation_evidence.append(
                EvidenceReference(
                    source_id="powerpoint_executable",
                    locator="VersionInfo.ProductVersion",
                    excerpt=environment.product_version,
                )
            )

            if environment.executable_architecture:
                installation_evidence.append(
                    EvidenceReference(
                        source_id="powerpoint_executable",
                        locator="PE.FileHeader.Machine",
                        excerpt=environment.executable_architecture,
                    )
                )

        if environment.clsid:
            sources.append(
                SourceReference(
                    source_id="powerpoint_com_registration",
                    uri=r"HKCR\PowerPoint.Application\CLSID",
                    title="PowerPoint COM registration",
                    media_type="application/x-windows-registry",
                )
            )

            mechanism_evidence.append(
                EvidenceReference(
                    source_id="powerpoint_com_registration",
                    locator=r"HKCR\PowerPoint.Application\CLSID",
                    excerpt=environment.clsid,
                )
            )

            if environment.local_server:
                mechanism_evidence.append(
                    EvidenceReference(
                        source_id="powerpoint_com_registration",
                        locator=(
                            rf"HKCR\CLSID\{environment.clsid}\LocalServer32"
                        ),
                        excerpt=environment.local_server,
                    )
                )

        if environment.typelib_versions:
            sources.append(
                SourceReference(
                    source_id="powerpoint_typelib_registration",
                    uri=(
                        "HKCR\\TypeLib\\"
                        + POWERPOINT_TYPELIB_ID
                    ),
                    title="PowerPoint Type Library registration",
                    media_type="application/x-windows-registry",
                )
            )

            for version, registry_platform, path in (
                environment.typelib_versions
            ):
                mechanism_evidence.append(
                    EvidenceReference(
                        source_id="powerpoint_typelib_registration",
                        locator=(
                            version
                            + "\\0\\"
                            + registry_platform
                        ),
                        excerpt=path,
                    )
                )

        sources.append(
            SourceReference(
                source_id="windows_environment",
                uri="Windows operating system metadata",
                title="Windows environment",
                media_type="application/x-windows-system-information",
            )
        )

        installation_evidence.extend(
            (
                EvidenceReference(
                    source_id="windows_environment",
                    locator="OperatingSystem",
                    excerpt=environment.operating_system,
                ),
                EvidenceReference(
                    source_id="windows_environment",
                    locator="OSVersion",
                    excerpt=environment.os_version,
                ),
            )
        )

        optional_os_evidence = (
            ("ProductName", environment.os_product_name),
            ("EditionID", environment.os_edition_id),
            ("DisplayVersion", environment.os_display_version),
            ("CurrentBuildNumber", environment.os_build_number),
        )

        for locator, value in optional_os_evidence:
            if value:
                installation_evidence.append(
                    EvidenceReference(
                        source_id="windows_environment",
                        locator=locator,
                        excerpt=value,
                    )
                )

        if environment.os_architecture:
            installation_evidence.append(
                EvidenceReference(
                    source_id="windows_environment",
                    locator="OSArchitecture",
                    excerpt=environment.os_architecture,
                )
            )

        mechanisms = ()

        if environment.clsid and environment.local_server:
            mechanisms = (
                ApplicationMechanism(
                    mechanism_id="com",
                    description=(
                        "COM automation is registered for PowerPoint "
                        "through its ProgID, CLSID and LocalServer32."
                    ),
                    evidence=tuple(mechanism_evidence),
                ),
            )
        else:
            issues.append(
                DiscoveryIssue(
                    "com_mechanism_not_confirmed",
                    "The COM registration is incomplete. "
                    "No COM mechanism was added to the profile.",
                )
            )

        executable_path = environment.executable_path or ""

        installation_identity = (
            executable_path.lower()
            + "|"
            + environment.product_version
        )

        import hashlib

        installation_hash = hashlib.sha256(
            installation_identity.encode("utf-8")
        ).hexdigest()[:16]

        installation = ApplicationInstallation(
            installation_id="powerpoint-installation-" + installation_hash,
            version=environment.product_version,
            platform=environment.operating_system,
            architecture=environment.executable_architecture,
            install_location=(
                str(Path(executable_path).parent)
                if executable_path
                else None
            ),
            evidence=tuple(installation_evidence),
        )

        application = ApplicationIdentity(
            application_id="microsoft-powerpoint",
            name="Microsoft PowerPoint",
            publisher=environment.company_name,
            evidence=tuple(application_evidence),
        )

        profile = ApplicationProfile(
            profile_id="microsoft-powerpoint-" + installation_hash,
            application=application,
            installation=installation,
            mechanisms=mechanisms,
            sources=tuple(sources),
            generated_at=datetime.now(timezone.utc).isoformat(),
        )

        return PowerPointProfileDiscoveryResult(
            profile=profile,
            issues=tuple(issues),
        )


class PowerPointProfileExplorer:
    """Discovers the profile of the registered PowerPoint installation."""

    def __init__(
        self,
        collector: Optional[WindowsEnvironmentCollector] = None,
        builder: Optional[PowerPointProfileBuilder] = None,
    ) -> None:
        self._collector = collector or WindowsEnvironmentCollector()
        self._builder = builder or PowerPointProfileBuilder()

    def discover(self) -> PowerPointProfileDiscoveryResult:
        environment, collection_issues = self._collector.collect()

        build_result = self._builder.build(environment)

        return PowerPointProfileDiscoveryResult(
            profile=build_result.profile,
            issues=collection_issues + build_result.issues,
        )
