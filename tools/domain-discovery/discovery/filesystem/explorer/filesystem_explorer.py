from __future__ import annotations

import hashlib
import json
import os
import stat

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Tuple

from common.models.domain_models import (
    EvidenceReference,
    SourceReference,
    TechnicalAttribute,
    TechnicalEntity,
    TechnicalModel,
    TechnicalRelationship,
)


_REPARSE_POINT = 0x400


@dataclass(frozen=True)
class DiscoveryIssue:
    path: str
    operation: str
    error_type: str
    message: str


@dataclass(frozen=True)
class FileSystemDiscoveryResult:
    technical_model: TechnicalModel
    issues: Tuple[DiscoveryIssue, ...]

    def issues_to_json(self) -> str:
        return json.dumps(
            [asdict(issue) for issue in self.issues],
            ensure_ascii=False,
            indent=2,
        )


def _normalized_path(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _stable_id(prefix: str, value: str) -> str:
    digest = hashlib.sha256(
        value.encode("utf-8", errors="surrogatepass")
    ).hexdigest()

    return prefix + "-" + digest[:24]


def _timestamp(value: float) -> str:
    return (
        datetime.fromtimestamp(value, timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _is_reparse_point(metadata) -> bool:
    attributes = getattr(metadata, "st_file_attributes", 0)
    return bool(attributes & _REPARSE_POINT)


def _inspect_path_components(path: Path):
    """
    Inspect every path component without traversing symbolic links
    or reparse points.
    Returns (reparse_component, final_metadata).
    """
    current = Path(path.anchor)

    metadata = os.lstat(current)

    if _is_reparse_point(metadata) or stat.S_ISLNK(metadata.st_mode):
        return current, None

    for part in path.parts[1:]:
        current = current / part
        metadata = os.lstat(current)

        if _is_reparse_point(metadata) or stat.S_ISLNK(metadata.st_mode):
            return current, None

    return None, metadata


def explore_filesystem(
    roots,
    max_depth: Optional[int] = None,
) -> FileSystemDiscoveryResult:
    """
    Discover filesystem directories and files without reading contents
    or following symbolic links and reparse points.

    Root depth is zero. A max_depth of zero discovers only the roots.
    """

    if max_depth is not None:
        if (
            not isinstance(max_depth, int)
            or isinstance(max_depth, bool)
            or max_depth < 0
        ):
            raise ValueError("max_depth must be a non-negative integer")

    if isinstance(roots, (str, os.PathLike)):
        roots = (roots,)

    roots = tuple(roots)

    if not roots:
        raise ValueError("At least one root path is required")

    sources = []
    entities = []
    relationships = []
    issues = []
    visited_roots = set()

    def add_issue(path, operation, error):
        issues.append(
            DiscoveryIssue(
                path=str(path),
                operation=operation,
                error_type=type(error).__name__,
                message=str(error),
            )
        )

    def make_evidence(source_id, path, attribute):
        return EvidenceReference(
            source_id=source_id,
            locator=str(path) + "#" + attribute,
        )

    def make_attributes(path, metadata, source_id, is_directory):
        attributes = [
            TechnicalAttribute(
                attribute_id="path",
                name="Path",
                value=str(path),
                value_type="filesystem-path",
                evidence=(make_evidence(source_id, path, "path"),),
            ),
            TechnicalAttribute(
                attribute_id="name",
                name="Name",
                value=path.name or str(path),
                value_type="string",
                evidence=(make_evidence(source_id, path, "name"),),
            ),
        ]

        try:
            modified_at = _timestamp(metadata.st_mtime)
        except (OSError, OverflowError, ValueError) as error:
            add_issue(path, "read_modification_time", error)
        else:
            attributes.append(
                TechnicalAttribute(
                    attribute_id="modified_at",
                    name="Modification time",
                    value=modified_at,
                    value_type="datetime",
                    evidence=(make_evidence(source_id, path, "modified_at"),),
                )
            )

        if not is_directory:
            attributes.extend((
                TechnicalAttribute(
                    attribute_id="extension",
                    name="Extension",
                    value=path.suffix,
                    value_type="string",
                    evidence=(make_evidence(source_id, path, "extension"),),
                ),
                TechnicalAttribute(
                    attribute_id="size_bytes",
                    name="Size",
                    value=metadata.st_size,
                    value_type="integer",
                    evidence=(make_evidence(source_id, path, "size_bytes"),),
                ),
            ))

        return tuple(attributes)

    normalized_candidates = sorted(
        (
            Path(os.path.abspath(os.fspath(root_value))),
            _normalized_path(os.path.abspath(os.fspath(root_value))),
        )
        for root_value in roots
    )

    for index, (_, candidate) in enumerate(normalized_candidates):
        for _, other in normalized_candidates[index + 1:]:
            try:
                common = os.path.commonpath((candidate, other))
            except ValueError:
                continue

            if common in (candidate, other):
                if candidate != other:
                    raise ValueError(
                        "Overlapping filesystem roots are not allowed: "
                        f"{candidate!r} and {other!r}"
                    )

    for root_path, normalized_root in normalized_candidates:

        if normalized_root in visited_roots:
            continue

        visited_roots.add(normalized_root)

        try:
            reparse_component, root_metadata = _inspect_path_components(
                root_path
            )
        except (OSError, ValueError) as error:
            add_issue(root_path, "stat_root", error)
            continue

        if reparse_component is not None:
            add_issue(
                root_path,
                "inspect_root",
                ValueError(
                    "Root contains a symbolic link or reparse point: "
                    f"{reparse_component}"
                ),
            )
            continue

        if not stat.S_ISDIR(root_metadata.st_mode):
            add_issue(
                root_path,
                "inspect_root",
                ValueError("Root is not a directory"),
            )
            continue

        source_id = _stable_id("filesystem-source", normalized_root)
        root_entity_id = _stable_id("filesystem-entity", normalized_root)

        sources.append(
            SourceReference(
                source_id=source_id,
                uri=root_path.as_uri(),
                title=str(root_path),
                media_type=None,
            )
        )

        entities.append(
            TechnicalEntity(
                entity_id=root_entity_id,
                name=root_path.name or str(root_path),
                kind="directory",
                attributes=make_attributes(
                    root_path,
                    root_metadata,
                    source_id,
                    True,
                ),
            )
        )

        pending = [(root_path, root_entity_id, 0)]

        while pending:
            directory, parent_id, depth = pending.pop()

            if max_depth is not None and depth >= max_depth:
                continue

            try:
                with os.scandir(directory) as iterator:
                    entries = sorted(
                        iterator,
                        key=lambda entry: (entry.name.casefold(), entry.name),
                    )
            except OSError as error:
                add_issue(directory, "list_directory", error)
                continue

            child_directories = []

            for entry in entries:
                child_path = Path(entry.path)

                try:
                    metadata = entry.stat(follow_symlinks=False)
                except OSError as error:
                    add_issue(child_path, "stat_entry", error)
                    continue

                if (
                    stat.S_ISLNK(metadata.st_mode)
                    or _is_reparse_point(metadata)
                ):
                    add_issue(
                        child_path,
                        "skip_reparse_point",
                        ValueError(
                            "Symbolic link or reparse point was not followed"
                        ),
                    )
                    continue

                is_directory = stat.S_ISDIR(metadata.st_mode)
                is_file = stat.S_ISREG(metadata.st_mode)

                if not is_directory and not is_file:
                    add_issue(
                        child_path,
                        "skip_entry",
                        ValueError("Unsupported filesystem entry type"),
                    )
                    continue

                normalized_child = _normalized_path(str(child_path))
                child_id = _stable_id(
                    "filesystem-entity",
                    normalized_child,
                )

                kind = "directory" if is_directory else "file"

                entities.append(
                    TechnicalEntity(
                        entity_id=child_id,
                        name=child_path.name,
                        kind=kind,
                        attributes=make_attributes(
                            child_path,
                            metadata,
                            source_id,
                            is_directory,
                        ),
                    )
                )

                relationship_id = _stable_id(
                    "filesystem-relationship",
                    parent_id + "->" + child_id,
                )

                relationships.append(
                    TechnicalRelationship(
                        relationship_id=relationship_id,
                        source_entity_id=parent_id,
                        target_entity_id=child_id,
                        relationship_type="contains",
                    )
                )

                if is_directory:
                    child_directories.append(
                        (child_path, child_id, depth + 1)
                    )

            pending.extend(reversed(child_directories))

    model = TechnicalModel(
        domain_id="filesystem",
        generated_at=datetime.now(timezone.utc).isoformat(),
        sources=tuple(sources),
        entities=tuple(entities),
        relationships=tuple(relationships),
    )

    return FileSystemDiscoveryResult(
        technical_model=model,
        issues=tuple(issues),
    )
