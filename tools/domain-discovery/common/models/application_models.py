
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from common.models.domain_models import (
    EvidenceReference,
    SourceReference,
    _normalize_tuple,
    _require_non_empty,
    _validate_unique_ids,
)


@dataclass(frozen=True)
class ApplicationIdentity:
    """Identifies an application independently of its installations."""

    application_id: str
    name: str
    publisher: str
    evidence: Tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.application_id, "application_id")
        _require_non_empty(self.name, "application name")
        _require_non_empty(self.publisher, "application publisher")

        object.__setattr__(
            self,
            "evidence",
            _normalize_tuple(
                self.evidence,
                "application identity evidence",
                EvidenceReference,
            ),
        )


@dataclass(frozen=True)
class ApplicationInstallation:
    """Describes one concrete installation of an application."""

    installation_id: str
    version: str
    platform: str
    architecture: Optional[str] = None
    edition: Optional[str] = None
    install_location: Optional[str] = None
    evidence: Tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.installation_id, "installation_id")
        _require_non_empty(self.version, "installation version")
        _require_non_empty(self.platform, "installation platform")

        if self.architecture is not None:
            _require_non_empty(
                self.architecture,
                "installation architecture",
            )

        if self.edition is not None:
            _require_non_empty(
                self.edition,
                "installation edition",
            )

        if self.install_location is not None:
            _require_non_empty(
                self.install_location,
                "installation location",
            )

        object.__setattr__(
            self,
            "evidence",
            _normalize_tuple(
                self.evidence,
                "installation evidence",
                EvidenceReference,
            ),
        )


@dataclass(frozen=True)
class ApplicationMechanism:
    """Describes a technical mechanism compatible with an installation."""

    mechanism_id: str
    description: str
    evidence: Tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.mechanism_id, "mechanism_id")
        _require_non_empty(self.description, "mechanism description")

        object.__setattr__(
            self,
            "evidence",
            _normalize_tuple(
                self.evidence,
                "mechanism evidence",
                EvidenceReference,
            ),
        )


@dataclass(frozen=True)
class ApplicationProfile:
    """Describes an application installation and its discovery context."""

    profile_id: str
    application: ApplicationIdentity
    installation: ApplicationInstallation
    mechanisms: Tuple[ApplicationMechanism, ...] = ()
    sources: Tuple[SourceReference, ...] = ()
    generated_at: str = ""
    schema_version: str = "1.0"

    def __post_init__(self) -> None:
        _require_non_empty(self.profile_id, "profile_id")
        _require_non_empty(self.generated_at, "generated_at")
        _require_non_empty(self.schema_version, "schema_version")

        if not isinstance(self.application, ApplicationIdentity):
            raise TypeError(
                "application must be an ApplicationIdentity"
            )

        if not isinstance(self.installation, ApplicationInstallation):
            raise TypeError(
                "installation must be an ApplicationInstallation"
            )

        object.__setattr__(
            self,
            "mechanisms",
            _normalize_tuple(
                self.mechanisms,
                "mechanisms",
                ApplicationMechanism,
            ),
        )

        object.__setattr__(
            self,
            "sources",
            _normalize_tuple(
                self.sources,
                "sources",
                SourceReference,
            ),
        )

        _validate_unique_ids(
            tuple(
                mechanism.mechanism_id
                for mechanism in self.mechanisms
            ),
            "mechanism_id",
        )

        _validate_unique_ids(
            tuple(
                source.source_id
                for source in self.sources
            ),
            "source_id",
        )

        source_ids = {
            source.source_id
            for source in self.sources
        }

        for evidence in self._all_evidence():
            if evidence.source_id not in source_ids:
                raise ValueError(
                    "Unknown evidence source: " + evidence.source_id
                )

    def _all_evidence(self) -> Tuple[EvidenceReference, ...]:
        evidence = []

        evidence.extend(self.application.evidence)
        evidence.extend(self.installation.evidence)

        for mechanism in self.mechanisms:
            evidence.extend(mechanism.evidence)

        return tuple(evidence)
