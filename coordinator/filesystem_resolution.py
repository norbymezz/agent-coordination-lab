"""Read-only local file discovery for information resolution."""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path
from typing import Iterable

from coordinator.information_resolution import (
    InformationRequirement,
    InformationResolver,
    ResolutionAttempt,
    ResolutionCandidate,
    ResolutionContext,
    ResolutionResult,
    ResolvedInformation,
    ResourceReference,
)


class FileSystemResourceProvider:
    """Search files below explicitly configured roots without following links."""

    def __init__(
        self,
        allowed_roots: Iterable[str],
        *,
        max_results: int = 100,
        max_depth: int = 8,
    ) -> None:
        if isinstance(max_results, bool) or not isinstance(max_results, int) or max_results < 1:
            raise ValueError("max_results must be a positive integer.")
        if isinstance(max_depth, bool) or not isinstance(max_depth, int) or max_depth < 0:
            raise ValueError("max_depth must be a non-negative integer.")

        roots = []
        for value in allowed_roots:
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Allowed filesystem roots must be non-empty paths.")
            path = Path(value).expanduser()
            try:
                resolved = path.resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                raise ValueError("An allowed filesystem root does not exist or cannot be resolved.") from exc
            if not resolved.is_dir():
                raise ValueError("Every allowed filesystem root must be a directory.")
            if resolved not in roots:
                roots.append(resolved)

        self._allowed_roots = tuple(roots)
        self._max_results = max_results
        self._max_depth = max_depth

    @property
    def allowed_roots(self) -> tuple[Path, ...]:
        return self._allowed_roots

    def search_files(
        self,
        requirement: InformationRequirement,
    ) -> tuple[ResourceReference, ...]:
        """Return matching files; an empty root list deliberately searches nothing."""
        if not isinstance(requirement, InformationRequirement):
            raise TypeError("requirement must be an InformationRequirement.")
        if requirement.kind != "file":
            raise ValueError("The filesystem provider only resolves file requirements.")

        constraints = requirement.constraints
        extensions = constraints.get("extensions", ())
        if isinstance(extensions, str):
            extensions = (extensions,)
        if not isinstance(extensions, (tuple, list, set, frozenset)):
            raise TypeError("The extensions constraint must be a sequence of strings.")
        normalized_extensions = set()
        for extension in extensions:
            if not isinstance(extension, str) or not extension.strip():
                raise ValueError("File extensions must be non-empty strings.")
            normalized_extensions.add(
                extension.casefold() if extension.startswith(".")
                else "." + extension.casefold()
            )

        name_contains = constraints.get("name_contains")
        if name_contains is not None and (
            not isinstance(name_contains, str) or not name_contains.strip()
        ):
            raise ValueError("name_contains must be a non-empty string when provided.")
        pattern = constraints.get("name_pattern")
        if pattern is not None and (
            not isinstance(pattern, str) or not pattern.strip()
        ):
            raise ValueError("name_pattern must be a non-empty string when provided.")
        relative_path_contains = constraints.get("relative_path_contains")
        if relative_path_contains is not None and (
            not isinstance(relative_path_contains, str)
            or not relative_path_contains.strip()
        ):
            raise ValueError("relative_path_contains must be a non-empty string when provided.")
        recursive = constraints.get("recursive", True)
        if not isinstance(recursive, bool):
            raise TypeError("recursive must be a boolean.")

        results = []
        for root in self._allowed_roots:
            if not root.exists():
                continue
            for current, directories, filenames in os.walk(
                str(root), topdown=True, followlinks=False
            ):
                current_path = Path(current)
                try:
                    depth = len(current_path.relative_to(root).parts)
                except ValueError:
                    directories[:] = []
                    continue
                directories.sort()
                filenames.sort()
                if not recursive or depth >= self._max_depth:
                    directories[:] = []
                else:
                    directories[:] = [
                        name for name in directories
                        if not (current_path / name).is_symlink()
                    ]

                for filename in filenames:
                    path = current_path / filename
                    try:
                        if path.is_symlink() or not path.is_file():
                            continue
                        resolved_path = path.resolve(strict=True)
                        relative = resolved_path.relative_to(root)
                        stat = resolved_path.stat()
                    except (OSError, RuntimeError, ValueError):
                        continue

                    extension = resolved_path.suffix.casefold()
                    if normalized_extensions and extension not in normalized_extensions:
                        continue
                    if name_contains and name_contains.casefold() not in filename.casefold():
                        continue
                    if pattern and not fnmatch.fnmatchcase(filename.casefold(), pattern.casefold()):
                        continue
                    relative_text = str(relative)
                    if (
                        relative_path_contains
                        and relative_path_contains.casefold() not in relative_text.casefold()
                    ):
                        continue

                    results.append(
                        ResourceReference(
                            resource_type="file",
                            resource_id=str(resolved_path),
                            metadata={
                                "name": filename,
                                "extension": extension,
                                "root": str(root),
                                "relative_path": relative_text,
                                "size_bytes": stat.st_size,
                                "modified_at": stat.st_mtime,
                            },
                        )
                    )
                    if len(results) >= self._max_results:
                        return tuple(results)
        return tuple(results)


class FileSystemInformationResolver(InformationResolver):
    """Resolve file requirements using the configured local filesystem provider."""

    def __init__(self, provider: FileSystemResourceProvider) -> None:
        if not isinstance(provider, FileSystemResourceProvider):
            raise TypeError("provider must be a FileSystemResourceProvider.")
        self._provider = provider

    def resolve(
        self,
        requirements: tuple[InformationRequirement, ...],
        context: ResolutionContext,
    ) -> ResolutionResult:
        if not isinstance(context, ResolutionContext):
            raise TypeError("context must be a ResolutionContext.")
        requirements = tuple(requirements)
        if context.requirements != requirements:
            raise ValueError("The resolution context does not match the requirements.")

        resolved = list(context.resolved_information)
        candidates = list(context.candidates)
        attempts = list(context.attempts)
        selections = {
            item.requirement_id: item.resource_reference
            for item in context.selections
        }
        resolved_ids = {item.requirement_id for item in resolved}
        questions = []
        unavailable = []

        for requirement in requirements:
            if requirement.requirement_id in resolved_ids or not requirement.required:
                continue
            if requirement.kind != "file":
                unavailable.append(
                    "No hay una capacidad configurada para resolver: "
                    + requirement.description
                )
                attempts.append(
                    ResolutionAttempt(requirement.requirement_id, "needs_user_input")
                )
                continue

            selected_reference = selections.get(requirement.requirement_id)
            if selected_reference is not None:
                matching = next(
                    (
                        candidate for candidate in candidates
                        if candidate.requirement_id == requirement.requirement_id
                        and candidate.resource_reference == selected_reference
                    ),
                    None,
                )
                if matching is None:
                    questions.append(
                        "La selección ya no está disponible. Elegí uno de los archivos encontrados."
                    )
                    attempts.append(
                        ResolutionAttempt(requirement.requirement_id, "needs_user_input")
                    )
                    continue
                resolved.append(
                    ResolvedInformation(
                        requirement.requirement_id,
                        selected_reference.resource_id,
                        selected_reference,
                    )
                )
                resolved_ids.add(requirement.requirement_id)
                attempts.append(ResolutionAttempt(requirement.requirement_id, "resolved"))
                continue

            found = self._provider.search_files(requirement)
            known = {
                candidate.resource_reference.resource_id
                for candidate in candidates
                if candidate.requirement_id == requirement.requirement_id
            }
            for reference in found:
                if reference.resource_id not in known:
                    relative = reference.metadata.get(
                        "relative_path", reference.metadata.get("name", reference.resource_id)
                    )
                    root = reference.metadata.get("root")
                    description = f"{relative} ({root})" if root else str(relative)
                    candidates.append(
                        ResolutionCandidate(
                            requirement.requirement_id,
                            reference,
                            description,
                        )
                    )
                    known.add(reference.resource_id)

            matches = [
                candidate for candidate in candidates
                if candidate.requirement_id == requirement.requirement_id
            ]
            if not matches:
                unavailable.append(
                    "No encontré archivos que cumplan el requisito "
                    + requirement.description
                )
                attempts.append(ResolutionAttempt(requirement.requirement_id, "unavailable"))
            elif len(matches) == 1:
                reference = matches[0].resource_reference
                resolved.append(
                    ResolvedInformation(
                        requirement.requirement_id,
                        reference.resource_id,
                        reference,
                    )
                )
                resolved_ids.add(requirement.requirement_id)
                attempts.append(ResolutionAttempt(requirement.requirement_id, "resolved"))
            else:
                names = "; ".join(
                    candidate.description for candidate in matches[:10]
                )
                questions.append(
                    "Encontré varios archivos. ¿Cuál querés usar? " + names
                )
                attempts.append(ResolutionAttempt(requirement.requirement_id, "ambiguous"))

        updated = ResolutionContext(
            requirements=requirements,
            resolved_information=tuple(resolved),
            candidates=tuple(candidates),
            selections=context.selections,
            attempts=tuple(attempts),
        )
        if questions:
            return ResolutionResult(
                "ambiguous", updated, question=" ".join(questions)
            )
        if unavailable:
            return ResolutionResult(
                "unavailable", updated, message=" ".join(unavailable)
            )
        return ResolutionResult("resolved", updated)
