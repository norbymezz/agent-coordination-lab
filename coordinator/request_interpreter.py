"""Deterministic interpretation of the initial console request."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class RequestInterpretation:
    """Candidate goal or operation identifier and explicitly extracted parameters."""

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
    """Recognize only explicitly supported request goals."""

    OPERATION_ID = "create_powerpoint_from_text_file"

    _PARAMETER_PATTERN = re.compile(
        r'\b(input_path|output_path)\s*=\s*(?:"([^"]+)"|\'([^\']+)\'|([^\s]+))',
        re.IGNORECASE,
    )
    # Accept both labelled destinations and ordinary spoken instructions such
    # as "Guarda el archivo en D:/.../salida.pptx". The path is captured only
    # when it is a Windows drive path ending in .pptx.
    _NATURAL_OUTPUT_PATH_PATTERN = re.compile(
        r"(?:"
        r"\b(?:archivo|ruta)\s+de\s+salida\b.*?"
        r"|"
        r"\b(?:guarda|guardar|guardá|guarde|guardes)\s+"
        r"(?:el\s+)?(?:archivo\s+)?(?:en\s+)?"
        r"(?:la\s+)?(?:carpeta\s+)?"
        r")"
        r"([A-Za-z]:[\\/][^\r\n]*?\.pptx)\b",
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

        if (
            re.search(r"\bno\s+(?:quiero|deseo|necesito)\b", normalized)
            or self._contains_term(normalized, self._NEGATION_TERMS)
        ):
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

        # Prefer explicit machine-style parameters. Otherwise accept a
        # clearly labelled natural-language output destination.
        if "output_path" not in parameters:
            natural_paths = list(
                self._NATURAL_OUTPUT_PATH_PATTERN.finditer(request)
            )
            if natural_paths:
                parameters["output_path"] = natural_paths[-1].group(1).rstrip(
                    ".,;:!?)"
                )

        return RequestInterpretation(
            operation_id=self.OPERATION_ID,
            parameters=parameters,
        )
