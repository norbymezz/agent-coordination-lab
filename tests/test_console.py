"""Tests for the interactive console application."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from coordinator.application import CoordinatorApplicationConfig
from coordinator.console import ConsoleApplication
from coordinator.plan import Plan


class FakeCoordinator:
    def __init__(self, final_view=None, accepted=True):
        self.final_view = final_view or SimpleNamespace(
            run_id="run-1",
            lifecycle="finished",
            result="succeeded",
            failure_code=None,
            execution=SimpleNamespace(status="success"),
            events=("execution_started", "execution_finished"),
        )
        self.accepted = accepted

        self.created = []
        self.executed = []
        self.shutdown_calls = []
        self.view_calls = 0

    def create_execution(self, **kwargs):
        self.created.append(kwargs)
        return "run-1"

    def execute(self, run_id):
        self.executed.append(run_id)
        return SimpleNamespace(
            accepted=self.accepted,
            reason=None if self.accepted else "execution_not_accepted",
        )

    def get_execution(self, run_id):
        self.view_calls += 1
        return self.final_view

    def shutdown(self, wait=True):
        self.shutdown_calls.append(wait)


class ConsoleApplicationTests(unittest.TestCase):

    def setUp(self):
        self.config = CoordinatorApplicationConfig(
            content_agent_url="http://localhost:8765",
            powerpoint_agent_url="http://localhost:8766",
            verification_agent_url="http://localhost:8767",
        )

        self.outputs = []
        self.inputs = []
        self.coordinators = []

    def input_fn(self, prompt):
        if not self.inputs:
            raise AssertionError(f"Unexpected input prompt: {prompt}")
        return self.inputs.pop(0)

    def coordinator_factory(self, config):
        self.assertIs(config, self.config)
        coordinator = FakeCoordinator()
        self.coordinators.append(coordinator)
        return coordinator

    def make_application(self, **kwargs):
        return ConsoleApplication(
            self.config,
            coordinator_factory=self.coordinator_factory,
            input_fn=self.input_fn,
            output_fn=self.outputs.append,
            sleep_fn=lambda _: None,
            **kwargs,
        )

    def valid_request(self):
        return (
            "Crear una diapositiva de PowerPoint a partir de texto "
            "input_path='source.txt' output_path='result.pptx'"
        )

    def test_successful_request_is_delegated_to_coordinator(self):
        self.inputs = [self.valid_request(), "yes"]

        application = self.make_application()
        result = application.run()

        self.assertEqual(result.status, "execution_finished")
        self.assertEqual(result.run_id, "run-1")
        self.assertEqual(result.lifecycle_result, "succeeded")
        self.assertEqual(result.execution_status, "success")

        coordinator = self.coordinators[0]

        self.assertEqual(len(coordinator.created), 1)
        self.assertEqual(coordinator.executed, ["run-1"])
        self.assertEqual(coordinator.shutdown_calls, [True])

        created = coordinator.created[0]

        self.assertEqual(created["timeout_seconds"], 120.0)
        self.assertIsInstance(created["plan"], Plan)

        self.assertEqual(
            dict(created["runtime_context"].environment),
            dict(created["execution_context"].environment),
        )

        implementation_config = (
            created["runtime_context"]
            .implementation_config["fixed_http_agent_workflow"]
        )

        self.assertEqual(
            implementation_config["content_agent_url"],
            "http://localhost:8765",
        )
        self.assertEqual(
            implementation_config["powerpoint_agent_url"],
            "http://localhost:8766",
        )

    def test_missing_parameters_are_requested(self):
        self.inputs = [
            "Crear una diapositiva de PowerPoint a partir de texto",
            "source.txt",
            "result.pptx",
            "yes",
        ]

        result = self.make_application().run()

        self.assertEqual(result.status, "execution_finished")
        self.assertEqual(len(self.coordinators[0].created), 1)

        plan = self.coordinators[0].created[0]["plan"]
        parameters = plan.operations[0].parameters

        self.assertEqual(parameters["input_path"], "source.txt")
        self.assertEqual(plan.operations[1].parameters["output_path"], "result.pptx")
        self.assertEqual(
            plan.operations[1].parameters["content"],
            {"$ref": "read-source.content"},
        )

    def test_unrecognized_request_does_not_create_coordinator(self):
        self.inputs = ["Abrir el navegador"]

        result = self.make_application().run()

        self.assertEqual(result.status, "request_rejected")
        self.assertEqual(self.coordinators, [])

    def test_operator_can_reject_plan(self):
        self.inputs = [self.valid_request(), "no"]

        result = self.make_application().run()

        self.assertEqual(result.status, "operator_declined")
        self.assertEqual(self.coordinators, [])

    def test_missing_parameter_input_can_be_interrupted(self):
        self.inputs = [
            "Crear una diapositiva de PowerPoint a partir de texto",
        ]

        def interrupted_input(prompt):
            raise EOFError

        application = ConsoleApplication(
            self.config,
            input_fn=interrupted_input,
            output_fn=self.outputs.append,
        )

        result = application.run()

        self.assertEqual(result.status, "input_unavailable")
        self.assertEqual(self.coordinators, [])

    def test_rejected_execution_is_reported_and_coordinator_closed(self):
        self.inputs = [self.valid_request(), "yes"]

        coordinator = FakeCoordinator(accepted=False)

        application = ConsoleApplication(
            self.config,
            coordinator_factory=lambda _: coordinator,
            input_fn=self.input_fn,
            output_fn=self.outputs.append,
        )

        result = application.run()

        self.assertEqual(result.status, "execution_rejected")
        self.assertEqual(result.error_code, "execution_not_accepted")
        self.assertEqual(coordinator.shutdown_calls, [True])
        self.assertEqual(coordinator.view_calls, 0)

    def test_console_waits_until_lifecycle_is_finished(self):
        self.inputs = [self.valid_request(), "yes"]

        views = [
            SimpleNamespace(lifecycle="running"),
            SimpleNamespace(lifecycle="finalizing"),
            SimpleNamespace(
                run_id="run-1",
                lifecycle="finished",
                result="succeeded",
                failure_code=None,
                execution=SimpleNamespace(status="success"),
                events=(),
            ),
        ]

        coordinator = FakeCoordinator()
        coordinator.get_execution = lambda _: views.pop(0)

        application = ConsoleApplication(
            self.config,
            coordinator_factory=lambda _: coordinator,
            input_fn=self.input_fn,
            output_fn=self.outputs.append,
            sleep_fn=lambda _: None,
        )

        result = application.run()

        self.assertEqual(result.status, "execution_finished")
        self.assertEqual(coordinator.executed, ["run-1"])
        self.assertEqual(coordinator.shutdown_calls, [True])

    def test_execution_timeout_is_passed_to_coordinator(self):
        self.inputs = [self.valid_request(), "yes"]

        application = self.make_application(
            execution_timeout_seconds=45.0,
        )

        application.run()

        self.assertEqual(
            self.coordinators[0].created[0]["timeout_seconds"],
            45.0,
        )

    def test_invalid_timeout_is_rejected(self):
        with self.assertRaises(ValueError):
            self.make_application(
                execution_timeout_seconds=0,
            )

    def test_invalid_poll_interval_is_rejected(self):
        with self.assertRaises(ValueError):
            self.make_application(
                poll_interval_seconds=0,
            )

    def test_missing_parameters_are_collected_iteratively(self):
        self.inputs = [
            "Crear una diapositiva de PowerPoint a partir de texto",
            "source.txt",
            "result.pptx",
            "yes",
        ]

        result = self.make_application().run()

        self.assertEqual(result.status, "execution_finished")

        plan = self.coordinators[0].created[0]["plan"]
        parameters = plan.operations[0].parameters

        self.assertEqual(parameters["input_path"], "source.txt")
        self.assertEqual(plan.operations[1].parameters["output_path"], "result.pptx")
        self.assertEqual(
            plan.operations[1].parameters["content"],
            {"$ref": "read-source.content"},
        )

    def test_run_id_is_preserved_when_status_polling_fails(self):
        self.inputs = [self.valid_request(), "yes"]

        coordinator = FakeCoordinator()

        def failing_get_execution(run_id):
            raise RuntimeError("status service unavailable")

        coordinator.get_execution = failing_get_execution

        application = ConsoleApplication(
            self.config,
            coordinator_factory=lambda _: coordinator,
            input_fn=self.input_fn,
            output_fn=self.outputs.append,
        )

        result = application.run()

        self.assertEqual(result.status, "console_error")
        self.assertEqual(result.run_id, "run-1")
        self.assertEqual(result.error_code, "RuntimeError")
        self.assertEqual(coordinator.shutdown_calls, [True])

if __name__ == "__main__":
    unittest.main()
