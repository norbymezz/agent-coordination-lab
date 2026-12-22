
"""HTTP request handler for the local interaction API."""

from __future__ import annotations

import json
import secrets
from datetime import datetime
from http.server import BaseHTTPRequestHandler
from typing import Any
from urllib.parse import unquote, urlsplit
from coordinator.consent import (
    ConsentRequestNotFoundError,
    ConsentRequestNotPending,
)
from coordinator.interaction.plan_approval import (
    DuplicatePlanApprovalError,
)
from coordinator.interaction.request_manager import (
    ActiveRequestError,
    InvalidRequestTransitionError,
    RequestNotFoundError,
)
from coordinator.interaction.session_manager import SessionNotFoundError


MAX_BODY_SIZE = 1024 * 1024


class _InvalidPayload(Exception):
    """Raised when the HTTP request payload is invalid."""


class InteractionRequestHandler(BaseHTTPRequestHandler):
    """Handle health checks and authenticated interaction requests."""

    server_version = "InteractionHTTP/1.0"

    def do_GET(self) -> None:
        path = urlsplit(self.path).path

        if path == "/health":
            self._send_json(200, {"status": "ok"})
            return

        if not self._is_authorized():
            self._send_unauthorized()
            return

        try:
            self._dispatch_get(path)
        except SessionNotFoundError:
            self._send_error(404, "session_not_found")
        except RequestNotFoundError:
            self._send_error(404, "request_not_found")
        except PermissionError:
            self._send_error(403, "forbidden")
        except ValueError:
            self._send_error(409, "invalid_request_state")
        except _InvalidPayload:
            self._send_error(400, "invalid_request")
        except ConsentRequestNotFoundError:
            self._send_error(404, "consent_not_found")
        except Exception:
            self._send_error(500, "internal_error")

    def do_POST(self) -> None:
        if not self._is_authorized():
            self._send_unauthorized()
            return

        try:
            path = urlsplit(self.path).path
            parts = self._path_parts(path)

            if not self._is_supported_post_route(parts):
                self._send_not_found()
                return

            payload = self._read_json_body()
            self._dispatch_post(path, payload)

        except _InvalidPayload as exc:
            self._send_error(400, "invalid_request", str(exc))
        except SessionNotFoundError:
            self._send_error(404, "session_not_found")
        except RequestNotFoundError:
            self._send_error(404, "request_not_found")
        except PermissionError:
            self._send_error(403, "forbidden")
        except ActiveRequestError:
            self._send_error(409, "active_request_conflict")
        except InvalidRequestTransitionError:
            self._send_error(409, "invalid_request_state")
        except (ValueError, DuplicatePlanApprovalError):
            self._send_error(409, "operation_conflict")
        except ConsentRequestNotFoundError:
            self._send_error(404, "consent_not_found")
        except ConsentRequestNotPending:
            self._send_error(409, "consent_not_pending")
        except Exception:
            self._send_error(500, "internal_error")

    def do_PUT(self) -> None:
        self._handle_method_not_allowed()

    def do_PATCH(self) -> None:
        self._handle_method_not_allowed()

    def do_DELETE(self) -> None:
        self._handle_method_not_allowed()

    def _dispatch_get(self, path: str) -> None:
        parts = self._path_parts(path)
        service = self.server.application.interaction_service

        # GET /v1/sessions/{session_id}
        if len(parts) == 3 and parts[:2] == ["v1", "sessions"]:
            session = service.get_session(parts[2])
            self._send_json(200, self._session_dto(session))
            return

        # GET /v1/sessions/{session_id}/requests/{request_id}
        if (
            len(parts) == 5
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "requests"
        ):
            session_id, request_id = parts[2], parts[4]
            request = service.get_request(request_id)

            if not self._verify_ownership(request, session_id):
                return

            self._send_json(200, self._request_dto(request))
            return

        # GET /v1/sessions/{session_id}/requests/{request_id}/execution
        if (
            len(parts) == 6
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "requests"
            and parts[5] == "execution"
        ):
            session_id, request_id = parts[2], parts[4]
            request = service.get_request(request_id)

            if not self._verify_ownership(request, session_id):
                return

            if request.status == "executing":
                snapshot = service.refresh_execution_snapshot(request_id)
                request = service.get_request(request_id)
            else:
                snapshot = service.get_execution_snapshot(request_id)
            payload = self._request_dto(request)
            payload["execution"] = self._execution_snapshot_dto(snapshot)

            self._send_json(200, payload)
            return

        # GET /v1/sessions/{session_id}/consents
        if (
            len(parts) == 4
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "consents"
        ):
            session_id = parts[2]

            # Ensure the requested session exists.
            service.get_session(session_id)

            prompts = self.server.application.consent_broker.get_pending(
                session_id
            )

            broker = self.server.application.consent_broker

            pending = broker.get_pending(session_id)
            history = broker.get_history(session_id)

            self._send_json(
                200,
                {
                    "consents": [
                        self._consent_dto(prompt)
                        for prompt in pending
                    ],
                    "history": [
                        self._consent_history_dto(request)
                        for request in history
                    ],
                },
            )
            return

        self._send_not_found()

    def _is_supported_post_route(self, parts: list[str]) -> bool:
        if parts == ["v1", "sessions"]:
            return True

        if (
            len(parts) == 4
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "requests"
        ):
            return True

        if (
            len(parts) == 6
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "requests"
            and parts[5] in {
                "responses",
                "approval",
                "rejection",
                "execution",
            }
        ):
            return True

        if (
            len(parts) == 7
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "requests"
            and parts[5:] == ["execution", "cancellation"]
        ):
            return True

        if (
            len(parts) == 6
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "consents"
            and parts[5] == "response"
        ):
            return True

        return False

    def _dispatch_post(
        self,
        path: str,
        payload: dict[str, Any],
    ) -> None:
        parts = self._path_parts(path)
        service = self.server.application.interaction_service

        # POST /v1/sessions
        if parts == ["v1", "sessions"]:
            self._require_empty_object(payload)
            session = service.create_session()
            self._send_json(201, self._session_dto(session))
            return

        # POST /v1/sessions/{session_id}/requests
        if (
            len(parts) == 4
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "requests"
        ):
            session_id = parts[2]
            text = self._require_text(payload)

            result = service.submit_request(session_id, text)
            request = service.get_request(result.request_id)

            self._send_json(201, self._request_dto(request))
            return

        # POST /v1/sessions/{session_id}/requests/{request_id}/responses
        if (
            len(parts) == 6
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "requests"
            and parts[5] == "responses"
        ):
            session_id, request_id = parts[2], parts[4]
            request = service.get_request(request_id)

            if not self._verify_ownership(request, session_id):
                return

            text = self._require_text(payload)
            service.respond_to_request(request_id, text)

            request = service.get_request(request_id)
            self._send_json(200, self._request_dto(request))
            return

        # POST /v1/sessions/{session_id}/requests/{request_id}/approval
        if (
            len(parts) == 6
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "requests"
            and parts[5] == "approval"
        ):
            self._require_empty_object(payload)

            session_id, request_id = parts[2], parts[4]
            request = service.get_request(request_id)

            if not self._verify_ownership(request, session_id):
                return

            service.approve_request(request_id)
            approval = service.get_plan_approval(request_id)

            if approval is None:
                raise RuntimeError(
                    "Approval was not registered."
                )

            self._send_json(200, self._approval_dto(approval))
            return

        # POST /v1/sessions/{session_id}/requests/{request_id}/rejection
        if (
            len(parts) == 6
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "requests"
            and parts[5] == "rejection"
        ):
            self._require_empty_object(payload)

            session_id, request_id = parts[2], parts[4]
            request = service.get_request(request_id)

            if not self._verify_ownership(request, session_id):
                return

            service.reject_request(request_id)
            request = service.get_request(request_id)

            self._send_json(200, self._request_dto(request))
            return

        # POST /v1/sessions/{session_id}/requests/{request_id}/execution
        if (
            len(parts) == 6
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "requests"
            and parts[5] == "execution"
        ):
            self._require_empty_object(payload)

            session_id, request_id = parts[2], parts[4]
            request = service.get_request(request_id)

            if not self._verify_ownership(request, session_id):
                return

            result = service.start_execution(request_id)

            if result.status != "executing":
                self._send_error(
                    409,
                    result.error_code or "execution_not_started",
                )
                return

            self._send_json(
                202,
                {
                    "request_id": request_id,
                    "run_id": service.get_request(request_id).run_id,
                    "status": "executing",
                },
            )
            return

        # POST /v1/sessions/{session_id}/requests/{request_id}/execution/cancellation
        if (
            len(parts) == 7
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "requests"
            and parts[5:] == ["execution", "cancellation"]
        ):
            self._require_empty_object(payload)

            session_id, request_id = parts[2], parts[4]
            request = service.get_request(request_id)

            if not self._verify_ownership(request, session_id):
                return

            cancellation = service.cancel_execution(request_id)

            if not cancellation.accepted:
                self._send_error(
                    409,
                    cancellation.reason or "cancellation_rejected",
                )
                return

            self._send_json(
                202,
                {
                    "request_id": request_id,
                    "run_id": request.run_id,
                    "cancellation": "accepted",
                },
            )
            return


        # POST /v1/sessions/{session_id}/consents/{consent_request_id}/response
        if (
            len(parts) == 6
            and parts[:2] == ["v1", "sessions"]
            and parts[3] == "consents"
            and parts[5] == "response"
        ):
            session_id, consent_request_id = parts[2], parts[4]

            decision = self._require_consent_decision(payload)
            service.get_session(session_id)

            status = self.server.application.consent_broker.respond(
                owner_session_id=session_id,
                consent_request_id=consent_request_id,
                decision=decision,
            )

            self._send_json(
                200,
                {
                    "consent_request_id": consent_request_id,
                    "status": status,
                },
            )
            return

        self._send_not_found()

    def _require_consent_decision(
        self,
        payload: dict[str, Any],
    ) -> str:
        if set(payload) != {"decision"}:
            raise _InvalidPayload(
                "The payload must contain only 'decision'."
            )

        decision = payload["decision"]

        if not isinstance(decision, str) or decision not in {
            "approved",
            "denied",
        }:
            raise _InvalidPayload(
                "'decision' must be 'approved' or 'denied'."
            )

        return decision

    def _consent_dto(self, prompt: Any) -> dict[str, Any]:
        return {
            "consent_request_id": prompt.consent_request_id,
            "run_id": prompt.run_id,
            "plan_operation_id": prompt.plan_operation_id,
            "operation_id": prompt.operation_id,
            "requirement_id": prompt.requirement_id,
            "requirement_description": prompt.requirement_description,
            "status": "pending",
            "created_at": None,
            "resolved_at": None,
            "effects": [
                {
                    "description": effect.description,
                    "scope": effect.scope,
                    "persistence": effect.persistence,
                    "reversibility": effect.reversibility,
                }
                for effect in prompt.effects
            ],
        }


    def _path_parts(self, path: str) -> list[str]:
        if not path.startswith("/"):
            raise _InvalidPayload("Invalid request path.")

        raw_parts = path.strip("/").split("/")

        if any(not part for part in raw_parts):
            raise _InvalidPayload("Invalid request path.")

        parts = [unquote(part) for part in raw_parts]

        if any("/" in part or part in {".", ".."} for part in parts):
            raise _InvalidPayload("Invalid path segment.")

        return parts

    def _read_json_body(self) -> dict[str, Any]:
        content_type = self.headers.get("Content-Type", "")
        media_type = content_type.split(";", 1)[0].strip().lower()

        if media_type != "application/json":
            raise _InvalidPayload(
                "Content-Type must be application/json."
            )

        charset = "utf-8"

        for parameter in content_type.split(";")[1:]:
            name, separator, value = parameter.partition("=")

            if separator and name.strip().lower() == "charset":
                charset = value.strip().strip('"').lower()

        if charset not in {"utf-8", "utf8"}:
            raise _InvalidPayload("JSON charset must be UTF-8.")

        raw_length = self.headers.get("Content-Length")

        if raw_length is None:
            raise _InvalidPayload("Content-Length is required.")

        try:
            length = int(raw_length)
        except ValueError as exc:
            raise _InvalidPayload("Invalid Content-Length.") from exc

        if length < 0:
            raise _InvalidPayload("Invalid Content-Length.")

        if length > MAX_BODY_SIZE:
            raise _InvalidPayload("Request body is too large.")

        raw_body = self.rfile.read(length)

        if len(raw_body) != length:
            raise _InvalidPayload("Incomplete request body.")

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise _InvalidPayload("Invalid UTF-8 JSON body.") from exc

        if not isinstance(payload, dict):
            raise _InvalidPayload("JSON body must be an object.")

        return payload

    def _require_empty_object(self, payload: dict[str, Any]) -> None:
        if payload:
            raise _InvalidPayload(
                "This endpoint accepts an empty JSON object."
            )

    def _require_text(self, payload: dict[str, Any]) -> str:
        text = payload.get("text")

        if not isinstance(text, str) or not text.strip():
            raise _InvalidPayload(
                "'text' must be a non-empty string."
            )

        return text.strip()

    def _verify_ownership(
        self,
        request: Any,
        session_id: str,
    ) -> bool:
        if request.session_id != session_id:
            self._send_error(403, "forbidden")
            return False

        return True

    def _session_dto(self, session: Any) -> dict[str, Any]:
        return {
            "session_id": session.session_id,
            "created_at": self._datetime(session.created_at),
            "last_activity_at": self._datetime(session.last_activity_at),
            "current_request_id": session.current_request_id,
        }

    def _request_dto(self, request: Any) -> dict[str, Any]:
        return {
            "request_id": request.request_id,
            "session_id": request.session_id,
            "original_text": request.original_text,
            "responses": list(request.responses),
            "status": self._enum_value(request.status),
            "question": request.question,
            "missing_parameters": list(request.missing_parameters),
            "interpretation": self._interpretation_dto(
                request.interpretation
            ),
            "resolution_context": self._resolution_context_dto(
                request.resolution_context
            ),
            "plan": self._plan_dto(request.plan),
            "plan_description": self._plan_description_dto(
                self.server.application.interaction_service.describe_plan(
                    request.plan
                )
            ),
            "run_id": request.run_id,
            "error_code": request.error_code,
            "created_at": self._datetime(request.created_at),
            "updated_at": self._datetime(request.updated_at),
        }

    def _interpretation_dto(self, interpretation: Any) -> dict[str, Any] | None:
        if interpretation is None:
            return None

        return {
            "operation_id": interpretation.operation_id,
            "parameters": self._json_compatible(
                interpretation.parameters
            ),
        }

    def _resource_reference_dto(self, reference: Any) -> dict[str, Any] | None:
        if reference is None:
            return None

        return {
            "resource_type": reference.resource_type,
            "resource_id": reference.resource_id,
            "metadata": self._json_compatible(reference.metadata),
        }

    def _resolution_context_dto(self, context: Any) -> dict[str, Any]:
        return {
            "requirements": [
                {
                    "requirement_id": item.requirement_id,
                    "description": item.description,
                    "kind": item.kind,
                    "constraints": self._json_compatible(item.constraints),
                    "required": item.required,
                }
                for item in context.requirements
            ],
            "resolved_information": [
                {
                    "requirement_id": item.requirement_id,
                    "value": self._json_compatible(item.value),
                    "resource_reference": self._resource_reference_dto(
                        item.resource_reference
                    ),
                }
                for item in context.resolved_information
            ],
            "candidates": [
                {
                    "requirement_id": item.requirement_id,
                    "description": item.description,
                    "resource_reference": self._resource_reference_dto(
                        item.resource_reference
                    ),
                }
                for item in context.candidates
            ],
            "selections": [
                {
                    "requirement_id": item.requirement_id,
                    "resource_reference": self._resource_reference_dto(
                        item.resource_reference
                    ),
                }
                for item in context.selections
            ],
            "attempts": [
                {
                    "requirement_id": item.requirement_id,
                    "status": item.status,
                    "message": item.message,
                }
                for item in context.attempts
            ],
        }

    def _json_compatible(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {
                str(key): self._json_compatible(item)
                for key, item in value.items()
            }
        if hasattr(value, "items"):
            return {
                str(key): self._json_compatible(item)
                for key, item in value.items()
            }
        if isinstance(value, (tuple, list)):
            return [self._json_compatible(item) for item in value]
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        return str(value)

    def _execution_snapshot_dto(self, snapshot: Any) -> dict[str, Any]:
        record = snapshot.execution
        return {
            "run_id": snapshot.run_id,
            "lifecycle": snapshot.lifecycle,
            "result": snapshot.result,
            "failure_code": snapshot.failure_code,
            "created_at": self._datetime(snapshot.created_at),
            "start_requested_at": (
                self._datetime(snapshot.start_requested_at)
                if snapshot.start_requested_at is not None else None
            ),
            "started_at": (
                self._datetime(snapshot.started_at)
                if snapshot.started_at is not None else None
            ),
            "finished_at": (
                self._datetime(snapshot.finished_at)
                if snapshot.finished_at is not None else None
            ),
            "record": None if record is None else {
                "status": record.status,
                "operation_results": [
                    {
                        "plan_operation_id": item.plan_operation_id,
                        "execution_status": item.execution_status,
                        "data": self._json_compatible(item.data),
                        "evidence": self._json_compatible(item.evidence),
                        "error": item.error,
                    }
                    for item in record.operation_results
                ],
                "verification_results": [
                    {
                        "plan_operation_id": item.plan_operation_id,
                        "status": item.status,
                        "evidence": list(item.evidence),
                        "errors": list(item.errors),
                    }
                    for item in record.verification_results
                ],
                "events": [
                    {
                        "sequence": item.sequence,
                        "timestamp": self._datetime(item.timestamp),
                        "event_type": item.event_type,
                        "plan_operation_id": item.plan_operation_id,
                        "operation_id": item.operation_id,
                        "implementation_id": item.implementation_id,
                        "data": self._json_compatible(item.data),
                    }
                    for item in record.events
                ],
            },
        }

    def _plan_dto(self, plan: Any) -> dict[str, Any] | None:
        if plan is None:
            return None

        return {
            "plan_id": plan.plan_id,
            "operations": [
                {
                    "id": operation.id,
                    "operation": operation.operation,
                    "parameters": operation.parameters,
                }
                for operation in plan.operations
            ],
        }

    def _plan_description_dto(
        self,
        definitions: tuple[Any, ...] | None,
    ) -> dict[str, Any] | None:
        if definitions is None:
            return None

        return {
            "operations": [
                {
                    "operation": definition.operation_id,
                    "description": definition.description,
                    "parameters": [
                        {
                            "name": parameter.name,
                            "data_type": parameter.data_type,
                            "required": parameter.required,
                            "description": parameter.description,
                        }
                        for parameter in definition.parameters
                    ],
                }
                for definition in definitions
            ]
        }

    def _approval_dto(self, approval: Any) -> dict[str, Any]:
        return {
            "request_id": approval.request_id,
            "plan_id": approval.plan_id,
            "approved_revision": approval.approved_revision,
            "digest": approval.digest,
            "approved_at": self._datetime(approval.approved_at),
            "status": "approved",
        }

    def _datetime(self, value: datetime) -> str:
        return value.isoformat()

    def _enum_value(self, value: Any) -> Any:
        return value.value if hasattr(value, "value") else value

    def _is_authorized(self) -> bool:
        authorization = self.headers.get("Authorization", "")
        scheme, separator, supplied_token = authorization.partition(" ")

        if (
            not separator
            or scheme.lower() != "bearer"
            or not supplied_token
        ):
            return False

        return secrets.compare_digest(
            supplied_token,
            self.server.auth_token,
        )

    def _handle_method_not_allowed(self) -> None:
        if not self._is_authorized():
            self._send_unauthorized()
            return

        self._send_json(
            405,
            {
                "error": {
                    "code": "method_not_allowed",
                    "message": "The HTTP method is not supported.",
                    "details": None,
                }
            },
            headers={"Allow": "GET, POST"},
        )

    def _send_unauthorized(self) -> None:
        self._send_json(
            401,
            {
                "error": {
                    "code": "unauthorized",
                    "message": "A valid bearer token is required.",
                    "details": None,
                }
            },
            headers={"WWW-Authenticate": "Bearer"},
        )

    def _send_not_found(self) -> None:
        self._send_error(404, "not_found")

    def _send_error(
        self,
        status: int,
        code: str,
        message: str | None = None,
    ) -> None:
        self._send_json(
            status,
            {
                "error": {
                    "code": code,
                    "message": message or code.replace("_", " "),
                    "details": None,
                }
            },
        )

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        try:
            body = json.dumps(
                payload,
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")
        except (TypeError, ValueError):
            status = 500
            body = json.dumps({
                "error": {
                    "code": "internal_error",
                    "message": "Internal server error.",
                    "details": None,
                }
            }).encode("utf-8")

        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))

        for name, value in (headers or {}).items():
            self.send_header(name, value)

        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        """Keep the standard HTTP log, without logging request headers."""
        super().log_message(format, *args)

    def _consent_history_dto(self, request: Any) -> dict[str, Any]:
        return {
            **self._consent_dto(request.prompt),
            "status": request.status,
            "created_at": self._datetime(request.created_at),
            "resolved_at": (
                self._datetime(request.resolved_at)
                if request.resolved_at is not None
                else None
            ),
        }