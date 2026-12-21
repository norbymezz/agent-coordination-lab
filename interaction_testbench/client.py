"""Small standard-library HTTP client for the interaction testbench."""

from __future__ import annotations

import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen


class ApiError(RuntimeError):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"HTTP {status} — {code}: {message}")
        self.status = status
        self.code = code
        self.message = message


class InteractionApiClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout: float = 8.0,
    ) -> None:
        parsed = urlsplit(base_url.strip().rstrip("/"))
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("La URL debe incluir http:// o https://.")
        if parsed.query or parsed.fragment:
            raise ValueError("La URL base no debe incluir query ni fragmento.")
        if not token.strip():
            raise ValueError("El token Bearer es obligatorio.")

        self.base_url = base_url.strip().rstrip("/")
        self.token = token.strip()
        self.timeout = timeout

    def request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        *,
        authenticated: bool = True,
    ) -> tuple[dict, float]:
        headers = {"Accept": "application/json"}
        if authenticated:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            data = json.dumps(
                payload, ensure_ascii=False, allow_nan=False
            ).encode("utf-8")

        request = Request(
            self.base_url + path,
            data=data,
            headers=headers,
            method=method,
        )
        started = time.perf_counter()
        try:
            with urlopen(request, timeout=self.timeout) as response:
                body = response.read()
                status = response.status
        except HTTPError as error:
            body = error.read()
            status = error.code
        except URLError as error:
            raise RuntimeError(f"No se pudo conectar con el servidor: {error.reason}") from error
        elapsed_ms = (time.perf_counter() - started) * 1000

        try:
            result = json.loads(body.decode("utf-8")) if body else {}
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RuntimeError("El servidor devolvió una respuesta JSON inválida.") from error

        if status >= 400:
            details = result.get("error", {}) if isinstance(result, dict) else {}
            raise ApiError(
                status,
                str(details.get("code", "http_error")),
                str(details.get("message", "Error HTTP")),
            )
        if not isinstance(result, dict):
            raise RuntimeError("La respuesta JSON no es un objeto.")
        return result, elapsed_ms

    @staticmethod
    def segment(value: str) -> str:
        return quote(value, safe="")

    def health(self) -> tuple[dict, float]:
        return self.request("GET", "/health", authenticated=False)

    def create_session(self) -> tuple[dict, float]:
        return self.request("POST", "/v1/sessions", {})

    def submit_request(self, session_id: str, text: str):
        return self.request(
            "POST",
            f"/v1/sessions/{self.segment(session_id)}/requests",
            {"text": text},
        )

    def get_request(self, session_id: str, request_id: str):
        return self.request(
            "GET",
            f"/v1/sessions/{self.segment(session_id)}/requests/{self.segment(request_id)}",
        )

    def respond(self, session_id: str, request_id: str, text: str):
        return self.request(
            "POST",
            f"/v1/sessions/{self.segment(session_id)}/requests/{self.segment(request_id)}/responses",
            {"text": text},
        )

    def approve(self, session_id: str, request_id: str):
        return self.request(
            "POST",
            f"/v1/sessions/{self.segment(session_id)}/requests/{self.segment(request_id)}/approval",
            {},
        )

    def reject(self, session_id: str, request_id: str):
        return self.request(
            "POST",
            f"/v1/sessions/{self.segment(session_id)}/requests/{self.segment(request_id)}/rejection",
            {},
        )

    def start_execution(self, session_id: str, request_id: str):
        return self.request(
            "POST",
            f"/v1/sessions/{self.segment(session_id)}/requests/{self.segment(request_id)}/execution",
            {},
        )

    def cancel_execution(self, session_id: str, request_id: str):
        return self.request(
            "POST",
            f"/v1/sessions/{self.segment(session_id)}/requests/{self.segment(request_id)}/execution/cancellation",
            {},
        )

    def get_execution(self, session_id: str, request_id: str):
        return self.request(
            "GET",
            f"/v1/sessions/{self.segment(session_id)}/requests/{self.segment(request_id)}/execution",
        )

    def get_consents(self, session_id: str):
        return self.request(
            "GET",
            f"/v1/sessions/{self.segment(session_id)}/consents",
        )

    def respond_consent(
        self, session_id: str, consent_request_id: str, decision: str
    ):
        return self.request(
            "POST",
            f"/v1/sessions/{self.segment(session_id)}/consents/{self.segment(consent_request_id)}/response",
            {"decision": decision},
        )
