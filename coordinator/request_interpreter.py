"""Deterministic interpretation of the initial console request."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class RequestInterpretation:
    """Candidate semantic operation and explicitly extracted parameters."""

    operation_id: str | None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.operation_id is not None and (
            not isinstance(self.operation_id, str) or not self.operation_id
        ):
            raise ValueError("operation_id must be a non-empty string or None.")
        if not isinstance(self.parameters, Mapping):
            raise TypeError("parameters must be a mapping.")
        object.__setattr__(
            self, "parameters", MappingProxyType(dict(self.parameters))
        )


class RequestInterpreter:
    """Recognize the supported operation and its currently supported parameters."""

    OPERATION_ID = "create_slide_from_text"

    _PARAMETER_PATTERN = re.compile(
        r'\b(input_path|output_path)\s*=\s*(?:"([^"]+)"|\'([^\']+)\'|([^\s]+))',
        re.IGNORECASE,
    )

    # Initial conversational form for a Windows PowerPoint destination.
    # The extension provides a reliable boundary while allowing spaces in
    # directory and file names.
    _NATURAL_OUTPUT_PATH_PATTERN = re.compile(
        r"\b(?:guardar|guarda|guardá|guardarla|guardala|"
        r"salvar|salvala|salvarla)\b"
        r".{0,120}?\ben\s+"
        r"(?P<path>[A-Za-z]:\\.*?\.pptx)(?=$|[\s,;.!?\"'])",
        re.IGNORECASE | re.DOTALL,
    )

    _SLIDE_TERMS = (
        "diapositiva",
        "slide",
        "powerpoint",
        "power point",
    )

    _CREATION_TERMS = (
        "crear",
        "crea",
        "generar",
        "genera",
        "hacer",
        "arma",
    )

    _SOURCE_TERMS = (
        "texto",
        "archivo",
        "text file",
    )

    _NEGATION_TERMS = (
        "no",
        "nunca",
        "jamas",
        "cancelar",
        "cancela",
        "cancelá",
    )

    @staticmethod
    def _normalize(text: str) -> str:
        normalized = unicodedata.normalize("NFKD", text.casefold())
        return "".join(
            char for char in normalized
            if not unicodedata.combining(char)
        )

    @staticmethod
    def _contains_term(text: str, terms: tuple[str, ...]) -> bool:
        return any(
            re.search(rf"\b{re.escape(term)}\b", text)
            for term in terms
        )

    def interpret(self, request: str) -> RequestInterpretation:
        if not isinstance(request, str):
            raise TypeError("request must be a string.")

        normalized = self._normalize(request.strip())

        if not normalized:
            return RequestInterpretation(operation_id=None)

        if self._contains_term(normalized, self._NEGATION_TERMS):
            return RequestInterpretation(operation_id=None)

        mentions_slide = self._contains_term(
            normalized, self._SLIDE_TERMS
        )
        mentions_creation = self._contains_term(
            normalized, self._CREATION_TERMS
        )
        mentions_text_source = self._contains_term(
            normalized, self._SOURCE_TERMS
        )

        if not (
            mentions_slide
            and mentions_creation
            and mentions_text_source
        ):
            return RequestInterpretation(operation_id=None)

        parameters: dict[str, Any] = {}

        for match in self._PARAMETER_PATTERN.finditer(request):
            name = match.group(1).lower()
            value = next(
                group for group in match.groups()[1:]
                if group is not None
            )
            parameters[name] = value

        # A follow-up may express the destination conversationally rather
        # than repeating the operation and using output_path=...
        if "output_path" not in parameters:
            natural_match = self._NATURAL_OUTPUT_PATH_PATTERN.search(request)
            if natural_match is not None:
                parameters["output_path"] = natural_match.group("path").rstrip(
                    ".,;!?"
                )

        return RequestInterpretation(
            operation_id=self.OPERATION_ID,
            parameters=parameters,
        )
