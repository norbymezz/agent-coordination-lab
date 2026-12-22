"""Tests for the local interaction HTTP server."""

from __future__ import annotations

import json
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import Mock
from unittest.mock import patch
from types import SimpleNamespace
from datetime import datetime, timezone

from coordinator.interaction.application import InteractionApplication
from coordinator.application import CoordinatorApplicationConfig
from coordinator.http_api.server import (
    InteractionHTTPServer,
    validate_loopback_host,
)


class InteractionHTTPServerTests(unittest.TestCase):

    def setUp(self) -> None:
        self.config = CoordinatorApplicationConfig(
            content_agent_url="http://127.0.0.1:8765",
            powerpoint_agent_url="http://127.0.0.1:8766",
            verification_agent_url="http://127.0.0.1:8767",
        )

        self.application = Mock()

        self.server = InteractionHTTPServer(
            self.config,
            host="127.0.0.1",
            port=0,
            token="test-token",
            application_factory=lambda config: self.application,
        )

        self.thread = threading.Thread(
            target=self.server.serve_forever,
            daemon=True,
        )
        self.thread.start()

        host, port = self.server.address
        self.base_url = f"http://{host}:{port}"

    def tearDown(self) -> None:
        self.server.close()
        self.thread.join(timeout=3)

        self.assertFalse(
            self.thread.is_alive(),
            "HTTP server thread did not stop.",
        )

    def _request(
        self,
        path: str,
        *,
        method: str = "GET",
        token: str | None = None,
    ):
        headers = {}

        if token is not None:
            headers["Authorization"] = f"Bearer {token}"

        request = Request(
            self.base_url + path,
            headers=headers,
            method=method,
        )

        try:
            with urlopen(request, timeout=3) as response:
                return response.status, response.headers, response.read()
        except HTTPError as error:
            return error.code, error.headers, error.read()

    def test_health_is_public(self) -> None:
        status, headers, body = self._request("/health")

        self.assertEqual(status, 200)
        self.assertIn(
            "application/json",
            headers["Content-Type"],
        )
        self.assertEqual(
            json.loads(body.decode("utf-8")),
            {"status": "ok"},
        )

    def test_protected_route_requires_token(self) -> None:
        status, _, body = self._request("/v1/sessions")

        self.assertEqual(status, 401)
        self.assertEqual(
            json.loads(body.decode("utf-8"))["error"]["code"],
            "unauthorized",
        )

    def test_invalid_token_is_rejected(self) -> None:
        status, _, _ = self._request(
            "/v1/sessions",
            token="wrong-token",
        )

        self.assertEqual(status, 401)

    def test_valid_token_passes_authentication(self) -> None:
        status, _, body = self._request(
            "/v1/sessions",
            token="test-token",
        )

        self.assertEqual(status, 404)
        self.assertEqual(
            json.loads(body.decode("utf-8"))["error"]["code"],
            "not_found",
        )

    def test_post_route_also_requires_authentication(self) -> None:
        status, _, _ = self._request(
            "/v1/sessions",
            method="POST",
        )

        self.assertEqual(status, 401)

    def test_unknown_post_route_returns_not_found_before_body_validation(
        self,
    ) -> None:
        status, _, body = self._request(
            "/v1/unknown",
            method="POST",
            token="test-token",
        )

        self.assertEqual(status, 404)
        self.assertEqual(
            json.loads(body.decode("utf-8"))["error"]["code"],
            "not_found",
        )

    def test_close_shuts_down_application_once(self) -> None:
        self.server.close()
        self.server.close()

        self.application.shutdown.assert_called_once_with(wait=True)

    def test_concurrent_close_waits_for_first_close_to_complete(self) -> None:
        shutdown_entered = threading.Event()
        allow_shutdown_to_finish = threading.Event()
        second_close_started = threading.Event()
        second_close_finished = threading.Event()

        def blocking_shutdown(*, wait: bool) -> None:
            self.assertTrue(wait)
            shutdown_entered.set()
            if not allow_shutdown_to_finish.wait(timeout=3):
                raise TimeoutError("Test did not release application shutdown.")

        self.application.shutdown.side_effect = blocking_shutdown

        first_thread = threading.Thread(target=self.server.close)
        first_thread.start()

        self.assertTrue(
            shutdown_entered.wait(timeout=3),
            "Application shutdown did not start.",
        )

        def close_from_second_thread() -> None:
            second_close_started.set()
            try:
                self.server.close()
            finally:
                second_close_finished.set()

        second_thread = threading.Thread(target=close_from_second_thread)
        second_thread.start()

        self.assertTrue(second_close_started.wait(timeout=3))
        self.assertFalse(
            second_close_finished.wait(timeout=0.1),
            "Concurrent close returned before the first close completed.",
        )

        allow_shutdown_to_finish.set()

        first_thread.join(timeout=3)
        second_thread.join(timeout=3)

        self.assertFalse(first_thread.is_alive())
        self.assertFalse(second_thread.is_alive())
        self.assertTrue(second_close_finished.is_set())
        self.application.shutdown.assert_called_once_with(wait=True)


class InteractionHTTPIntegrationTests(unittest.TestCase):

    def _cancelled_execution_snapshot(self):
        now = datetime.now(timezone.utc)
        return SimpleNamespace(
            run_id="run-123",
            lifecycle="finished",
            result="cancelled",
            failure_code=None,
            created_at=now,
            start_requested_at=now,
            started_at=now,
            finished_at=now,
            execution=None,
        )
    def setUp(self) -> None:
        self.config = CoordinatorApplicationConfig(
            content_agent_url="http://127.0.0.1:8765",
            powerpoint_agent_url="http://127.0.0.1:8766",
            verification_agent_url="http://127.0.0.1:8767",
        )

        self.coordinator = Mock()

        # Only replace the Coordinator construction.
        # The interaction application and its services remain real.
        with patch(
            "coordinator.interaction.application.build_coordinator",
            return_value=self.coordinator,
        ):
            self.server = InteractionHTTPServer(
                self.config,
                host="127.0.0.1",
                port=0,
                token="integration-token",
                application_factory=InteractionApplication,
            )

        host, port = self.server.address
        self.base_url = f"http://{host}:{port}"

        self.thread = threading.Thread(
            target=self.server.serve_forever,
            daemon=True,
        )
        self.thread.start()

    def tearDown(self) -> None:
        self.server.close()
        self.thread.join(timeout=3)

        self.assertFalse(
            self.thread.is_alive(),
            "HTTP server thread did not stop.",
        )

    def _request(
        self,
        path: str,
        *,
        method: str = "GET",
        payload: dict | None = None,
    ):
        headers = {
            "Authorization": "Bearer integration-token",
        }

        data = None

        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")

        request = Request(
            self.base_url + path,
            data=data,
            headers=headers,
            method=method,
        )

        try:
            with urlopen(request, timeout=3) as response:
                return (
                    response.status,
                    json.loads(response.read().decode("utf-8")),
                )
        except HTTPError as error:
            return (
                error.code,
                json.loads(error.read().decode("utf-8")),
            )

    def test_complete_interaction_cycle_without_execution(self) -> None:
        # 1. Create session.
        status, session_data = self._request(
            "/v1/sessions",
            method="POST",
            payload={},
        )

        self.assertEqual(status, 201)
        self.assertIn("session_id", session_data)

        session_id = session_data["session_id"]

        # 2. Submit an incomplete request.
        status, request_data = self._request(
            f"/v1/sessions/{session_id}/requests",
            method="POST",
            payload={
                "text": (
                    "Crear una diapositiva de PowerPoint "
                    "a partir de un archivo de texto."
                )
            },
        )

        self.assertEqual(status, 201)
        self.assertEqual(
            request_data["status"],
            "awaiting_parameters",
        )
        self.assertIsNone(request_data["plan"])
        self.assertIsNone(request_data["plan_description"])
        self.assertEqual(
            request_data["missing_parameters"],
            ["input_path", "output_path"],
        )

        request_id = request_data["request_id"]

        # 3. Retrieve the request.
        status, retrieved = self._request(
            f"/v1/sessions/{session_id}/requests/{request_id}",
        )

        self.assertEqual(status, 200)
        self.assertEqual(retrieved["request_id"], request_id)
        self.assertEqual(
            retrieved["status"],
            "awaiting_parameters",
        )
        self.assertIsNone(retrieved["plan_description"])
        # 4. Provide the missing parameters.
        status, updated = self._request(
            (
                f"/v1/sessions/{session_id}/requests/"
                f"{request_id}/responses"
            ),
            method="POST",
            payload={
                "text": (
                    'input_path="source.txt" '
                    'output_path="result.pptx"'
                )
            },
        )

        self.assertEqual(status, 200)
        self.assertEqual(updated["request_id"], request_id)
        self.assertEqual(updated["status"], "awaiting_approval")

        # 5. Verify the operational plan.
        self.assertIsNotNone(updated["plan"])
        self.assertIn("plan_id", updated["plan"])
        self.assertGreater(
            len(updated["plan"]["operations"]),
            0,
        )

        extraction, creation = updated["plan"]["operations"]

        self.assertEqual(extraction["operation"], "extract_slide_content")
        self.assertEqual(
            extraction["parameters"],
            {"input_path": "source.txt"},
        )
        self.assertEqual(creation["operation"], "create_slide_from_text")
        self.assertEqual(
            creation["parameters"],
            {
                "content": {"$ref": "read-source.content"},
                "output_path": "result.pptx",
            },
        )

        # 6. Verify the informational description.
        description = updated["plan_description"]

        self.assertIsNotNone(description)
        self.assertEqual(len(description["operations"]), 2)
        described_extraction, described_creation = description["operations"]

        self.assertEqual(described_extraction["operation"], "extract_slide_content")
        self.assertEqual(
            [parameter["name"] for parameter in described_extraction["parameters"]],
            ["input_path"],
        )
        self.assertEqual(described_creation["operation"], "create_slide_from_text")
        self.assertIn("PowerPoint slide", described_creation["description"])
        self.assertEqual(
            [parameter["name"] for parameter in described_creation["parameters"]],
            ["content", "output_path"],
        )
        self.assertEqual(
            [parameter["data_type"] for parameter in described_creation["parameters"]],
            ["object", "string"],
        )
        self.assertTrue(
            all(
                parameter["required"] is True and parameter["description"]
                for operation in description["operations"]
                for parameter in operation["parameters"]
            )
        )

        # 7. Verify the GET endpoint returns the same description.
        status, retrieved = self._request(
            f"/v1/sessions/{session_id}/requests/{request_id}",
        )

        self.assertEqual(status, 200)
        self.assertEqual(
            retrieved["plan_description"],
            description,
        )

        # 8. Verify that no execution was started.
        self.coordinator.create_execution.assert_not_called()
        self.coordinator.execute.assert_not_called()


    def test_request_cannot_be_accessed_from_another_session(self) -> None:
        status, first_session = self._request(
            "/v1/sessions",
            method="POST",
            payload={},
        )
        self.assertEqual(status, 201)

        status, second_session = self._request(
            "/v1/sessions",
            method="POST",
            payload={},
        )
        self.assertEqual(status, 201)

        first_id = first_session["session_id"]
        second_id = second_session["session_id"]

        status, request_data = self._request(
            f"/v1/sessions/{first_id}/requests",
            method="POST",
            payload={"text": "What is the weather today?"},
        )
        self.assertEqual(status, 201)

        request_id = request_data["request_id"]

        status, error = self._request(
            f"/v1/sessions/{second_id}/requests/{request_id}",
        )

        self.assertEqual(status, 403)
        self.assertEqual(error["error"]["code"], "forbidden")


    def _create_test_session(self) -> str:
        status, data = self._request(
            "/v1/sessions",
            method="POST",
            payload={},
        )
        self.assertEqual(status, 201)
        return data["session_id"]

    def _create_approval_ready_request(self):
        session_id = self._create_test_session()

        status, request_data = self._request(
            f"/v1/sessions/{session_id}/requests",
            method="POST",
            payload={
                "text": (
                    "Crear una diapositiva de PowerPoint "
                    "a partir de un archivo de texto."
                )
            },
        )
        self.assertEqual(status, 201)

        request_id = request_data["request_id"]

        status, updated = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/responses",
            method="POST",
            payload={
                "text": (
                    'input_path="source.txt" '
                    'output_path="result.pptx"'
                )
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["status"], "awaiting_approval")

        return session_id, request_id

    def _open_test_consent(self, session_id: str):
        return self.server.application.consent_broker.open_request(
            owner_session_id=session_id,
            run_id="run-consent-test",
            plan_operation_id="operation-1",
            operation_id="create_file",
            requirement_id="write_file",
            requirement_description="Create an output file.",
            timeout_seconds=10,
        )

    def test_get_pending_consents_and_approve(self) -> None:
        session_id = self._create_test_session()
        prompt = self._open_test_consent(session_id)

        path = f"/v1/sessions/{session_id}/consents"

        status, data = self._request(path)

        self.assertEqual(status, 200)
        self.assertEqual(len(data["consents"]), 1)

        consent = data["consents"][0]
        self.assertEqual(
            consent["consent_request_id"],
            prompt.consent_request_id,
        )
        self.assertEqual(consent["run_id"], "run-consent-test")
        self.assertEqual(consent["effects"], [])

        status, response = self._request(
            f"{path}/{prompt.consent_request_id}/response",
            method="POST",
            payload={"decision": "approved"},
        )

        self.assertEqual(status, 200)
        self.assertEqual(response["status"], "approved")

        status, data = self._request(path)

        self.assertEqual(status, 200)
        self.assertEqual(data["consents"], [])

    def test_consent_can_be_denied(self) -> None:
        session_id = self._create_test_session()
        prompt = self._open_test_consent(session_id)

        status, response = self._request(
            f"/v1/sessions/{session_id}/consents/"
            f"{prompt.consent_request_id}/response",
            method="POST",
            payload={"decision": "denied"},
        )

        self.assertEqual(status, 200)
        self.assertEqual(response["status"], "denied")

    def test_consent_response_requires_owner_session(self) -> None:
        owner_session_id = self._create_test_session()
        other_session_id = self._create_test_session()
        prompt = self._open_test_consent(owner_session_id)

        status, error = self._request(
            f"/v1/sessions/{other_session_id}/consents/"
            f"{prompt.consent_request_id}/response",
            method="POST",
            payload={"decision": "approved"},
        )

        self.assertEqual(status, 403)
        self.assertEqual(error["error"]["code"], "forbidden")

        self.assertEqual(
            self.server.application.consent_broker.get_status(
                prompt.consent_request_id
            ),
            "pending",
        )

    def test_duplicate_consent_response_returns_conflict(self) -> None:
        session_id = self._create_test_session()
        prompt = self._open_test_consent(session_id)

        path = (
            f"/v1/sessions/{session_id}/consents/"
            f"{prompt.consent_request_id}/response"
        )

        status, _ = self._request(
            path,
            method="POST",
            payload={"decision": "approved"},
        )
        self.assertEqual(status, 200)

        status, error = self._request(
            path,
            method="POST",
            payload={"decision": "denied"},
        )

        self.assertEqual(status, 409)
        self.assertEqual(
            error["error"]["code"],
            "consent_not_pending",
        )

    def test_unknown_consent_returns_not_found(self) -> None:
        session_id = self._create_test_session()

        status, error = self._request(
            f"/v1/sessions/{session_id}/consents/"
            "unknown-consent/response",
            method="POST",
            payload={"decision": "approved"},
        )

        self.assertEqual(status, 404)
        self.assertEqual(
            error["error"]["code"],
            "consent_not_found",
        )

    def test_invalid_consent_decision_returns_bad_request(self) -> None:
        session_id = self._create_test_session()
        prompt = self._open_test_consent(session_id)

        status, error = self._request(
            f"/v1/sessions/{session_id}/consents/"
            f"{prompt.consent_request_id}/response",
            method="POST",
            payload={"decision": "maybe"},
        )

        self.assertEqual(status, 400)
        self.assertEqual(
            error["error"]["code"],
            "invalid_request",
        )

    def test_expired_consent_is_removed_from_pending_list(self) -> None:
        session_id = self._create_test_session()
        prompt = self.server.application.consent_broker.open_request(
            owner_session_id=session_id,
            run_id="run-consent-test",
            plan_operation_id="operation-1",
            operation_id="create_file",
            requirement_id="write_file",
            requirement_description="Create an output file.",
            timeout_seconds=0.05,
        )

        import time
        time.sleep(0.08)

        status, data = self._request(
            f"/v1/sessions/{session_id}/consents"
        )

        self.assertEqual(status, 200)
        self.assertEqual(data["consents"], [])
        self.assertEqual(
            self.server.application.consent_broker.get_status(
                prompt.consent_request_id
            ),
            "expired",
        )

    def test_expired_consent_rejects_late_response(self) -> None:
        session_id = self._create_test_session()
        prompt = self.server.application.consent_broker.open_request(
            owner_session_id=session_id,
            run_id="run-consent-test",
            plan_operation_id="operation-1",
            operation_id="create_file",
            requirement_id="write_file",
            requirement_description="Create an output file.",
            timeout_seconds=0.05,
        )

        import time
        time.sleep(0.08)

        status, error = self._request(
            f"/v1/sessions/{session_id}/consents/"
            f"{prompt.consent_request_id}/response",
            method="POST",
            payload={"decision": "approved"},
        )

        self.assertEqual(status, 409)
        self.assertEqual(
            error["error"]["code"],
            "consent_not_pending",
        )
        self.assertEqual(
            self.server.application.consent_broker.get_status(
                prompt.consent_request_id
            ),
            "expired",
        )

    def test_invalid_json_is_rejected(self) -> None:
        request = Request(
            self.base_url + "/v1/sessions",
            data=b"{invalid json",
            headers={
                "Authorization": "Bearer integration-token",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=3) as response:
                status = response.status
                body = response.read()
        except HTTPError as error:
            status = error.code
            body = error.read()

        self.assertEqual(status, 400)
        self.assertEqual(
            json.loads(body.decode("utf-8"))["error"]["code"],
            "invalid_request",
        )

    def test_approval_execution_and_cancellation_cycle(self) -> None:
        self.coordinator.create_execution.return_value = "run-123"
        self.coordinator.get_execution.side_effect = [
            SimpleNamespace(
                run_id="run-123",
                lifecycle="created",
            ),
            self._cancelled_execution_snapshot(),
            self._cancelled_execution_snapshot(),
            SimpleNamespace(
                run_id="run-123",
                lifecycle="finished",
                result="cancelled",
                failure_code=None,
                execution=None,
            ),
            SimpleNamespace(
                run_id="run-123",
                lifecycle="finished",
                result="cancelled",
                failure_code=None,
                execution=None,
            ),
        ]
        self.coordinator.execute.return_value = SimpleNamespace(
            accepted=True,
            reason=None,
        )
        self.coordinator.cancel_execution.return_value = (
            SimpleNamespace(accepted=True, reason=None)
        )

        status, session = self._request(
            "/v1/sessions",
            method="POST",
            payload={},
        )
        self.assertEqual(status, 201)
        session_id = session["session_id"]

        status, request_data = self._request(
            f"/v1/sessions/{session_id}/requests",
            method="POST",
            payload={
                "text": (
                    "Crear una diapositiva de PowerPoint "
                    "a partir de un archivo de texto."
                )
            },
        )
        self.assertEqual(status, 201)
        request_id = request_data["request_id"]

        status, updated = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/responses",
            method="POST",
            payload={
                "text": (
                    'input_path="source.txt" '
                    'output_path="result.pptx"'
                )
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["status"], "awaiting_approval")

        # Explicit plan approval.
        status, approval = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/approval",
            method="POST",
            payload={},
        )
        self.assertEqual(status, 200)
        self.assertEqual(approval["status"], "approved")
        self.assertEqual(approval["request_id"], request_id)
        self.assertEqual(approval["approved_revision"], 1)
        self.assertEqual(len(approval["digest"]), 64)

        # Start execution.
        status, execution = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/execution",
            method="POST",
            payload={},
        )
        self.assertEqual(status, 202)
        self.assertEqual(execution["status"], "executing")
        self.assertEqual(execution["run_id"], "run-123")
        self.coordinator.execute.assert_called_once_with("run-123")

        # Request cancellation.
        status, cancellation = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/execution/cancellation",
            method="POST",
            payload={},
        )
        self.assertEqual(status, 202)
        self.assertEqual(cancellation["cancellation"], "accepted")
        self.assertNotIn("status", cancellation)
        self.coordinator.cancel_execution.assert_called_once_with(
            "run-123"
        )

        # A subsequent GET observes the terminal state.
        status, final_request = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/execution",
        )
        self.assertEqual(status, 200)
        self.assertEqual(final_request["status"], "cancelled")

        # Repeated GET must return the same terminal execution.
        status, repeated = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/execution",
        )

        self.assertEqual(status, 200)
        self.assertEqual(repeated["status"], "cancelled")
        self.assertEqual(repeated["execution"]["lifecycle"], "finished")
        self.assertEqual(repeated["execution"]["result"], "cancelled")
        self.assertEqual(
            self.coordinator.get_execution.call_count,
            3,
        )

    def test_execution_cancellation_rejection_returns_conflict(self) -> None:
        self.coordinator.create_execution.return_value = "run-456"
        self.coordinator.get_execution.return_value = SimpleNamespace(
            run_id="run-456",
            lifecycle="created",
        )
        self.coordinator.execute.return_value = SimpleNamespace(
            accepted=True,
            reason=None,
        )
        self.coordinator.cancel_execution.return_value = (
            SimpleNamespace(
                accepted=False,
                reason="execution_not_cancellable",
            )
        )

        status, session = self._request(
            "/v1/sessions",
            method="POST",
            payload={},
        )
        self.assertEqual(status, 201)
        session_id = session["session_id"]

        status, request_data = self._request(
            f"/v1/sessions/{session_id}/requests",
            method="POST",
            payload={
                "text": (
                    "Crear una diapositiva de PowerPoint "
                    "a partir de un archivo de texto."
                )
            },
        )
        self.assertEqual(status, 201)
        request_id = request_data["request_id"]

        status, updated = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/responses",
            method="POST",
            payload={
                "text": (
                    'input_path="source.txt" '
                    'output_path="result.pptx"'
                )
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["status"], "awaiting_approval")

        status, _ = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/approval",
            method="POST",
            payload={},
        )
        self.assertEqual(status, 200)

        status, execution = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/execution",
            method="POST",
            payload={},
        )
        self.assertEqual(status, 202)

        status, error = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/execution/cancellation",
            method="POST",
            payload={},
        )
        self.assertEqual(status, 409)
        self.assertEqual(
            error["error"]["code"],
            "execution_not_cancellable",
        )

    def test_plan_can_be_rejected_over_http(self) -> None:
        session_id, request_id = (
            self._create_approval_ready_request()
        )

        # Aprobar primero permite verificar que el rechazo
        # también revoca una aprobación ya registrada.
        status, approval = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/approval",
            method="POST",
            payload={},
        )
        self.assertEqual(status, 200)
        self.assertEqual(approval["status"], "approved")

        status, rejected = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/rejection",
            method="POST",
            payload={},
        )

        self.assertEqual(status, 200)
        self.assertEqual(rejected["request_id"], request_id)
        self.assertEqual(rejected["status"], "rejected")
        self.assertEqual(rejected["error_code"], "plan_rejected")

        service = self.server.application.interaction_service
        self.assertIsNone(service.get_plan_approval(request_id))

        status, session = self._request(
            f"/v1/sessions/{session_id}",
        )
        self.assertEqual(status, 200)
        self.assertIsNone(session["current_request_id"])

    def test_rejection_requires_owner_session(self) -> None:
        owner_session_id, request_id = (
            self._create_approval_ready_request()
        )
        other_session_id = self._create_test_session()

        status, error = self._request(
            f"/v1/sessions/{other_session_id}/requests/"
            f"{request_id}/rejection",
            method="POST",
            payload={},
        )

        self.assertEqual(status, 403)
        self.assertEqual(error["error"]["code"], "forbidden")

        status, request_data = self._request(
            f"/v1/sessions/{owner_session_id}/requests/{request_id}",
        )
        self.assertEqual(status, 200)
        self.assertEqual(request_data["status"], "awaiting_approval")

    def test_rejection_requires_awaiting_approval_state(self) -> None:
        session_id = self._create_test_session()

        status, request_data = self._request(
            f"/v1/sessions/{session_id}/requests",
            method="POST",
            payload={
                "text": (
                    "Crear una diapositiva de PowerPoint "
                    "a partir de un archivo de texto."
                )
            },
        )
        self.assertEqual(status, 201)

        request_id = request_data["request_id"]

        status, error = self._request(
            f"/v1/sessions/{session_id}/requests/"
            f"{request_id}/rejection",
            method="POST",
            payload={},
        )

        self.assertEqual(status, 409)
        self.assertEqual(
            error["error"]["code"],
            "operation_conflict",
        )

        status, unchanged = self._request(
            f"/v1/sessions/{session_id}/requests/{request_id}",
        )
        self.assertEqual(status, 200)
        self.assertEqual(unchanged["status"], "awaiting_parameters")


class LoopbackValidationTests(unittest.TestCase):

    def test_accepts_loopback_addresses(self) -> None:
        validate_loopback_host("127.0.0.1")
        validate_loopback_host("::1")

    def test_rejects_non_loopback_addresses(self) -> None:
        with self.assertRaises(ValueError):
            validate_loopback_host("0.0.0.0")

        with self.assertRaises(ValueError):
            validate_loopback_host("192.168.1.10")

    def test_rejects_hostnames(self) -> None:
        with self.assertRaises(ValueError):
            validate_loopback_host("localhost")


if __name__ == "__main__":
    unittest.main()
