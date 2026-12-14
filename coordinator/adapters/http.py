"""HTTP/JSON transport and endpoint translation for the local agents."""

from __future__ import annotations

import json
import math
import socket
import urllib.error
import urllib.request
from typing import Any


class HttpAdapterError(RuntimeError):
    """Sanitized HTTP adapter failure; never includes response bodies or URLs."""

    def __init__(self, code: str, *, http_status: int | None = None) -> None:
        self.code = code
        self.http_status = http_status
        super().__init__(code)


class HttpAgentAdapter:
    """Communicate with the existing agents without owning workflow policy."""

    def get_json(self, base_url: str, endpoint: str, timeout_seconds: float) -> dict[str, Any]:
        return self._request_json(base_url, endpoint, None, timeout_seconds)

    def post_json(
        self,
        base_url: str,
        endpoint: str,
        payload: dict[str, Any],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise TypeError("HTTP JSON payload must be a dictionary.")
        return self._request_json(base_url, endpoint, payload, timeout_seconds)

    def health(self, base_url: str, timeout_seconds: float) -> dict[str, Any]:
        response = self.get_json(base_url, "/health", timeout_seconds)
        if response.get("status") != "ok":
            raise HttpAdapterError("invalid_health_response")
        return response

    def extract_content(
        self, base_url: str, input_path: str, timeout_seconds: float
    ) -> dict[str, Any]:
        response = self.post_json(
            base_url, "/extract", {"input_path": input_path}, timeout_seconds
        )
        return self._unwrap_result(response, "invalid_extraction_response")

    def create_slide(
        self,
        base_url: str,
        content: dict[str, Any],
        output_path: str,
        timeout_seconds: float,
    ) -> dict[str, Any]:
        response = self.post_json(
            base_url,
            "/create",
            {"content": content, "output_path": output_path},
            timeout_seconds,
        )
        return self._unwrap_result(response, "invalid_slide_response")

    def verify_artifact(
        self,
        base_url: str,
        output_path: str,
        expected_content: dict[str, Any],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        """Call the independent verifier; execution invokers must not use this."""
        response = self.post_json(
            base_url,
            "/verify",
            {"output_path": output_path, "expected_content": expected_content},
            timeout_seconds,
        )
        return self._unwrap_result(response, "invalid_verification_response")

    @staticmethod
    def _unwrap_result(response: dict[str, Any], error_code: str) -> dict[str, Any]:
        if response.get("status") != "success":
            raise HttpAdapterError("agent_reported_error")
        result = response.get("result")
        if not isinstance(result, dict):
            raise HttpAdapterError(error_code)
        return result

    @staticmethod
    def _request_json(
        base_url: str,
        endpoint: str,
        payload: dict[str, Any] | None,
        timeout_seconds: float,
    ) -> dict[str, Any]:
        if not isinstance(base_url, str) or not base_url.strip():
            raise ValueError("Agent base URL must be a non-empty string.")
        if not isinstance(endpoint, str) or not endpoint.startswith("/"):
            raise ValueError("Agent endpoint must be an absolute path.")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be a positive finite number.")

        data = (
            None
            if payload is None
            else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        )
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
        request = urllib.request.Request(
            base_url.rstrip("/") + endpoint,
            data=data,
            headers=headers,
            method="GET" if data is None else "POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=float(timeout_seconds)) as response:
                decoded = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise HttpAdapterError("http_error", http_status=exc.code) from None
        except (socket.timeout, TimeoutError):
            raise HttpAdapterError("request_timeout") from None
        except urllib.error.URLError:
            raise HttpAdapterError("transport_error") from None
        except (UnicodeError, json.JSONDecodeError):
            raise HttpAdapterError("invalid_json_response") from None
        except OSError:
            raise HttpAdapterError("transport_error") from None

        if not isinstance(decoded, dict):
            raise HttpAdapterError("invalid_json_response")
        return decoded
