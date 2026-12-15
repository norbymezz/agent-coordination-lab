"""Tests for per-run interruption control."""

import unittest
from collections.abc import Mapping
from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone

from coordinator.execution_control import ExecutionControl, WorkPermit
from coordinator.event_stream import EventContract, EventStream
from coordinator.work_admission import (
    WorkAdmissionGate,
    create_executor_admission_gate,
    create_stage_work_runner,
)

BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)


class FakeClock:
    def __init__(self):
        self.current = BASE_TIME

    def __call__(self):
        value = self.current
        self.current += timedelta(seconds=1)
        return value


class FailingClock:
    def __init__(self, fail_on_call):
        self.current = BASE_TIME
        self.call_count = 0
        self.fail_on_call = fail_on_call

    def __call__(self):
        self.call_count += 1
        if self.call_count == self.fail_on_call:
            raise RuntimeError("clock failure")
        value = self.current
        self.current += timedelta(seconds=1)
        return value




_CONTROL_EVENT_TYPES = (
    "cancellation_requested", "cancellation_withdrawn",
    "interruption_acknowledged", "timeout_occurred",
    "cancellation_no_longer_applicable", "control_closed",
    "plan_stage_admitted", "child_work_admitted", "work_started", "work_admission_completed",
    "follow_up_scope_started", "follow_up_verification_admitted",
    "work_admission_superseded",
)


def _control_contract(event_type):
    def validate(data):
        if set(data) != {"_control", "payload"}:
            return False
        metadata, payload = data["_control"], data["payload"]
        if set(metadata) != {"request_id", "cause", "timeout_scope", "deadline"}:
            return False
        if metadata["request_id"] is not None and not isinstance(metadata["request_id"], str):
            return False
        if metadata["cause"] not in {None, "cancellation", "timeout"}:
            return False
        if metadata["timeout_scope"] not in {None, "plan", "operation"}:
            return False
        if metadata["deadline"] is not None and not isinstance(metadata["deadline"], str):
            return False
        if event_type in {"cancellation_requested", "cancellation_withdrawn", "cancellation_no_longer_applicable"}:
            if not metadata["request_id"] or any(metadata[k] is not None for k in ("cause", "timeout_scope", "deadline")):
                return False
        elif event_type == "interruption_acknowledged":
            if not metadata["request_id"] or metadata["cause"] != "cancellation" or metadata["timeout_scope"] is not None or metadata["deadline"] is not None:
                return False
        elif event_type == "timeout_occurred":
            if metadata["request_id"] is not None or metadata["cause"] != "timeout" or metadata["timeout_scope"] not in {"plan", "operation"} or metadata["deadline"] is None:
                return False
        elif event_type == "follow_up_scope_started":
            if any(metadata[key] is not None for key in ("request_id", "cause", "timeout_scope")) or metadata["deadline"] is None:
                return False
        elif any(value is not None for value in metadata.values()):
            return False
        if not isinstance(payload, Mapping):
            return False
        expected = {
            "timeout_occurred": {"effective"},
            "cancellation_no_longer_applicable": {"reason"},
            "plan_stage_admitted": {"admission_id", "work_id", "plan_operation_id"},
            "child_work_admitted": {
                "admission_id", "work_id", "work_kind",
                "stage_admission_id", "plan_operation_id",
            },
            "work_started": {"admission_id", "work_id", "work_kind"},
            "work_admission_completed": {"admission_id", "work_id"},
            "follow_up_scope_started": {"started_at"},
            "follow_up_verification_admitted": {"admission_id", "work_id", "work_kind", "plan_operation_id"},
            "work_admission_superseded": {"admission_id", "work_id", "reason"},
        }.get(event_type, set())
        return set(payload) == expected and all(isinstance(v, str) for v in payload.values())

    return EventContract(event_type, 1, frozenset({"execution_control"}), validate)


def new_control(run_id="run-1", *, clock=None):
    stream = EventStream(
        run_id=run_id,
        contracts=[_control_contract(name) for name in _CONTROL_EVENT_TYPES],
        clock=clock,
    )
    emitter = stream.register_emitter("execution_control")
    return ExecutionControl(run_id=run_id, event_stream=stream, emitter=emitter)


class WorkAdmissionGateTests(unittest.TestCase):
    def setUp(self):
        self.control = new_control(run_id="gate-run", clock=FakeClock())
        self.gate = create_executor_admission_gate(self.control)

    def test_gate_constructor_is_restricted_to_factory(self):
        with self.assertRaises(TypeError):
            WorkAdmissionGate(
                self.control, stage_permit=None, allowed_kinds=frozenset(),
                executor=True, _token=object(),
            )

    def test_gate_capability_is_immutable_and_cannot_be_subclassed(self):
        with self.assertRaises(AttributeError):
            self.gate._WorkAdmissionGate__allowed_kinds = frozenset({"invocation"})
        with self.assertRaises(TypeError):
            type("ExtendedGate", (WorkAdmissionGate,), {})

    def test_executor_gate_admits_stages_and_scopes_child_capability(self):
        stage = self.gate.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        self.assertTrue(stage.accepted)
        child_gate = self.gate.scope_stage(
            stage.permit, allowed_work_kinds={"condition_evaluation", "invocation"},
        )
        child = child_gate.admit_child_work(
            admission_id="child-1", work_id="child-work", work_kind="condition_evaluation",
        )
        self.assertTrue(child.accepted)
        self.assertFalse(hasattr(child_gate, "event_stream"))
        with self.assertRaises(PermissionError):
            child_gate.admit_stage(
                admission_id="stage-2", work_id="other-stage", plan_operation_id="operation-2",
            )
        with self.assertRaises(PermissionError):
            self.gate.admit_child_work(
                admission_id="child-2", work_id="other-child", work_kind="invocation",
            )

    def test_gates_start_only_work_within_their_capability(self):
        stage = self.gate.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        self.assertTrue(self.gate.start_stage(stage.permit).accepted)
        child_gate = self.gate.scope_stage(
            stage.permit, allowed_work_kinds={"condition_evaluation"},
        )
        child = child_gate.admit_child_work(
            admission_id="child-1", work_id="condition-work",
            work_kind="condition_evaluation",
        )
        self.assertTrue(self.gate.start_child_work(child.permit).accepted)
        self.assertEqual(self.control.admissions["stage-1"].status, "started")
        self.assertEqual(self.control.admissions["child-1"].status, "started")
        with self.assertRaises(PermissionError):
            child_gate.start_stage(stage.permit)
        with self.assertRaises(PermissionError):
            child_gate.start_child_work(child.permit)

    def test_stage_gate_cannot_expand_its_allowed_work_scope(self):
        stage = self.gate.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        child_gate = self.gate.scope_stage(
            stage.permit, allowed_work_kinds={"condition_evaluation"},
        )
        with self.assertRaises(PermissionError):
            child_gate.admit_child_work(
                admission_id="child-1", work_id="invoke-work", work_kind="invocation",
            )

    def test_child_gate_can_complete_only_its_own_admitted_kind_and_stage(self):
        stage = self.gate.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        child_gate = self.gate.scope_stage(
            stage.permit, allowed_work_kinds={"invocation"},
        )
        child = child_gate.admit_child_work(
            admission_id="child-1", work_id="invoke-work", work_kind="invocation",
        )
        self.assertTrue(child_gate.complete_child_work(child.permit).accepted)
        self.assertTrue(self.gate.complete_stage(stage.permit).accepted)

    def test_gate_rejects_stage_scope_after_interruption(self):
        stage = self.gate.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        self.control.request_cancel("request-1")
        self.control.acknowledge_cancel("request-1")
        with self.assertRaises(ValueError):
            self.gate.scope_stage(stage.permit, allowed_work_kinds={"invocation"})




class WorkAdmissionRunnerTests(unittest.TestCase):
    def setUp(self):
        self.control = new_control(run_id="runner-run", clock=FakeClock())
        self.root_gate = create_executor_admission_gate(self.control)
        stage = self.root_gate.admit_stage(
            admission_id="stage-runner",
            work_id="stage-work-runner",
            plan_operation_id="operation-runner",
        )
        self.assertTrue(stage.accepted)
        self.stage_permit = stage.permit
        self.assertTrue(self.root_gate.start_stage(self.stage_permit).accepted)
        self.runner = create_stage_work_runner(
            self.root_gate,
            self.stage_permit,
            allowed_work_kinds={"condition_evaluation", "availability_probe"},
        )

    def test_runner_capability_is_immutable(self):
        with self.assertRaises(AttributeError):
            self.runner._WorkAdmissionRunner__root_gate = None

    def test_runner_admits_starts_executes_and_completes_one_child(self):
        observed = self.runner.run(
            "condition_evaluation",
            "operation-runner:condition:input_exists",
            lambda: self.control.admissions[
                next(
                    key for key, item in self.control.admissions.items()
                    if item.work_kind == "condition_evaluation"
                )
            ].status,
        )
        self.assertEqual(observed, "started")
        child = next(
            item for item in self.control.admissions.values()
            if item.work_kind == "condition_evaluation"
        )
        self.assertEqual(child.status, "completed")
        self.assertEqual(
            [event.event_type for event in self.control.events[-3:]],
            ["child_work_admitted", "work_started", "work_admission_completed"],
        )

    def test_runner_completes_admission_when_callback_raises(self):
        def fail():
            raise RuntimeError("provider failed")

        with self.assertRaisesRegex(RuntimeError, "provider failed"):
            self.runner.run(
                "availability_probe",
                "operation-runner:availability:implementation-a",
                fail,
            )
        child = next(
            item for item in self.control.admissions.values()
            if item.work_kind == "availability_probe"
        )
        self.assertEqual(child.status, "completed")

    def test_runner_rejects_new_child_after_interruption(self):
        self.control.request_cancel("cancel-runner")
        self.control.acknowledge_cancel("cancel-runner")
        called = []
        with self.assertRaises(Exception):
            self.runner.run(
                "condition_evaluation",
                "operation-runner:condition-after-interruption",
                lambda: called.append(True),
            )
        self.assertEqual(called, [])

    def test_runner_does_not_allow_unlisted_work_kind(self):
        with self.assertRaises(PermissionError):
            self.runner.run("unknown_kind", "operation-runner:unknown", lambda: None)


class ExecutionControlTests(unittest.TestCase):
    def setUp(self):
        self.control = new_control(run_id="run-1", clock=FakeClock())

    def test_initial_state_and_view(self):
        view = self.control.view()
        self.assertEqual(view.state, "active")
        self.assertEqual(view.scope, "plan_execution")
        self.assertIsNone(view.interruption_cause)
        self.assertEqual(self.control.events, ())

    def test_request_cancel_enters_pending_and_is_idempotent(self):
        first = self.control.request_cancel("request-1")
        second = self.control.request_cancel("request-1")
        self.assertTrue(first.accepted)
        self.assertFalse(first.idempotent)
        self.assertTrue(second.accepted)
        self.assertTrue(second.idempotent)
        self.assertEqual(len(self.control.events), 1)
        self.assertEqual(self.control.state, "cancellation_pending")

    def test_different_request_is_rejected_while_one_is_pending(self):
        self.control.request_cancel("request-1")
        result = self.control.request_cancel("request-2")
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "cancellation_already_pending")
        self.assertEqual(len(self.control.events), 1)

    def test_withdrawal_returns_to_active_and_cannot_be_reused(self):
        self.control.request_cancel("request-1")
        result = self.control.withdraw_cancel("request-1")
        self.assertTrue(result.accepted)
        self.assertEqual(self.control.state, "active")
        repeated = self.control.request_cancel("request-1")
        self.assertTrue(repeated.idempotent)
        self.assertFalse(repeated.accepted)
        self.assertEqual(len(self.control.events), 2)

    def test_acknowledgement_is_irreversible(self):
        self.control.request_cancel("request-1")
        result = self.control.acknowledge_cancel("request-1")
        self.assertTrue(result.accepted)
        view = self.control.view()
        self.assertEqual(view.state, "interrupted")
        self.assertEqual(view.interruption_cause, "cancellation")
        self.assertEqual(view.interruption_sequence, 2)
        self.assertEqual(view.scope, "interrupted")
        withdrawal = self.control.withdraw_cancel("request-1")
        self.assertFalse(withdrawal.accepted)
        self.assertEqual(withdrawal.reason, "already_acknowledged")
        self.assertEqual(len(self.control.events), 2)

    def test_acknowledgement_after_withdrawal_is_rejected(self):
        self.control.request_cancel("request-1")
        self.control.withdraw_cancel("request-1")
        result = self.control.acknowledge_cancel("request-1")
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "already_withdrawn")
        self.assertEqual(self.control.state, "active")

    def test_timeout_interrupts_active_run(self):
        deadline = BASE_TIME + timedelta(minutes=5)
        result = self.control.acknowledge_timeout(scope="plan", deadline=deadline)
        self.assertTrue(result.accepted)
        view = self.control.view()
        self.assertEqual(view.state, "interrupted")
        self.assertEqual(view.interruption_cause, "timeout")
        self.assertEqual(self.control.events[0].event_type, "timeout_occurred")
        self.assertEqual(self.control.events[0].timeout_scope, "plan")
        self.assertEqual(self.control.events[0].deadline, deadline)

    def test_timeout_supersedes_pending_cancellation(self):
        self.control.request_cancel("request-1")
        result = self.control.acknowledge_timeout(
            scope="operation", deadline=BASE_TIME + timedelta(seconds=30)
        )
        self.assertTrue(result.accepted)
        view = self.control.view()
        self.assertEqual(view.interruption_cause, "timeout")
        self.assertIsNone(view.pending_request_id)
        self.assertFalse(self.control.withdraw_cancel("request-1").accepted)
        self.assertEqual([event.event_type for event in self.control.events], [
            "cancellation_requested", "timeout_occurred",
            "cancellation_no_longer_applicable"
        ])
        self.assertEqual(self.control.events[-1].data["reason"], "timeout_superseded")

    def test_first_acknowledgement_wins_and_later_timeout_is_retained(self):
        self.control.request_cancel("request-1")
        self.control.acknowledge_cancel("request-1")
        result = self.control.acknowledge_timeout(
            scope="plan", deadline=BASE_TIME + timedelta(minutes=1)
        )
        self.assertTrue(result.accepted)
        self.assertEqual(result.reason, "secondary_interruption")
        view = self.control.view()
        self.assertEqual(view.interruption_cause, "cancellation")
        self.assertEqual(view.interruption_sequence, 2)
        self.assertEqual(self.control.events[-1].sequence, 3)
        self.assertEqual(self.control.events[-1].data["effective"], "False")
        with self.assertRaises(TypeError):
            self.control.events[-1].data["effective"] = "True"

    def test_timeout_first_rejects_later_cancellation_request(self):
        self.control.acknowledge_timeout(
            scope="plan", deadline=BASE_TIME + timedelta(minutes=1)
        )
        result = self.control.request_cancel("request-1")
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "already_interrupted")
        self.assertEqual(len(self.control.events), 1)

    def test_close_with_pending_request_marks_it_not_applicable(self):
        self.control.request_cancel("request-1")
        result = self.control.close()
        self.assertTrue(result.accepted)
        view = self.control.view()
        self.assertEqual(view.state, "closed")
        self.assertEqual(view.scope, "closed")
        self.assertIsNone(view.pending_request_id)
        self.assertEqual(self.control.events[-2].event_type, "cancellation_no_longer_applicable")
        self.assertEqual(self.control.events[-2].data["reason"], "execution_completed")
        self.assertFalse(self.control.request_cancel("request-2").accepted)

    def test_close_after_interruption_preserves_cause_and_closes_scope(self):
        self.control.acknowledge_timeout(
            scope="plan", deadline=BASE_TIME + timedelta(minutes=1)
        )
        self.control.close()
        view = self.control.view()
        self.assertEqual(view.state, "interrupted")
        self.assertEqual(view.interruption_cause, "timeout")
        self.assertEqual(view.scope, "closed")

    def test_event_sequence_is_monotonic_even_if_timestamps_are_not(self):
        times = iter([BASE_TIME + timedelta(seconds=5), BASE_TIME])
        control = new_control(run_id="run-2", clock=lambda: next(times))
        control.request_cancel("request-1")
        control.withdraw_cancel("request-1")
        self.assertEqual([event.sequence for event in control.events], [1, 2])
        self.assertGreater(control.events[0].timestamp, control.events[1].timestamp)

    def test_view_and_events_are_immutable_snapshots(self):
        self.control.request_cancel("request-1")
        view = self.control.view()
        events_snapshot = self.control.events
        with self.assertRaises(FrozenInstanceError):
            view.state = "interrupted"
        with self.assertRaises(AttributeError):
            events_snapshot.append("event")
        self.control.withdraw_cancel("request-1")
        self.assertEqual(len(events_snapshot), 1)
        self.assertEqual(len(self.control.events), 2)

    def test_failed_event_creation_leaves_single_event_transitions_unchanged(self):
        for action in ("request", "withdraw", "acknowledge"):
            with self.subTest(action=action):
                clock = FailingClock(fail_on_call=2 if action != "request" else 1)
                control = new_control(run_id="run-atomic", clock=clock)
                if action != "request":
                    control.request_cancel("request-1")
                before_events = control.events
                before_view = control.view()

                with self.assertRaises(RuntimeError):
                    if action == "request":
                        control.request_cancel("request-1")
                    elif action == "withdraw":
                        control.withdraw_cancel("request-1")
                    else:
                        control.acknowledge_cancel("request-1")

                self.assertEqual(control.events, before_events)
                self.assertEqual(control.view(), before_view)

    def test_failed_timeout_event_batch_leaves_pending_cancellation_unchanged(self):
        clock = FailingClock(fail_on_call=3)
        control = new_control(run_id="run-timeout-atomic", clock=clock)
        control.request_cancel("request-1")
        before_events = control.events
        before_view = control.view()

        with self.assertRaises(RuntimeError):
            control.acknowledge_timeout(
                scope="plan", deadline=BASE_TIME + timedelta(minutes=1)
            )

        self.assertEqual(control.events, before_events)
        self.assertEqual(control.view(), before_view)

    def test_failed_close_event_batch_leaves_pending_cancellation_unchanged(self):
        clock = FailingClock(fail_on_call=3)
        control = new_control(run_id="run-close-atomic", clock=clock)
        control.request_cancel("request-1")
        before_events = control.events
        before_view = control.view()

        with self.assertRaises(RuntimeError):
            control.close()

        self.assertEqual(control.events, before_events)
        self.assertEqual(control.view(), before_view)

    def test_invalid_inputs_are_rejected(self):
        stream = EventStream(run_id="run-valid", contracts=[_control_contract(name) for name in _CONTROL_EVENT_TYPES])
        emitter = stream.register_emitter("execution_control")
        with self.assertRaises(ValueError):
            ExecutionControl(run_id=" ", event_stream=stream, emitter=emitter)
        with self.assertRaises(ValueError):
            self.control.request_cancel("")
        with self.assertRaises(ValueError):
            self.control.acknowledge_timeout(
                scope="invalid", deadline=BASE_TIME
            )
        with self.assertRaises(ValueError):
            self.control.acknowledge_timeout(
                scope="plan", deadline=datetime(2026, 1, 1)
            )


    def test_stage_admission_is_atomic_and_returns_run_scoped_permit(self):
        result = self.control.admit_stage(
            admission_id="stage-admission-1", work_id="stage-1",
            plan_operation_id="operation-1",
        )
        self.assertTrue(result.accepted)
        self.assertIsInstance(result.permit, WorkPermit)
        self.assertEqual(result.permit.run_id, "run-1")
        self.assertEqual(result.permit.admission_sequence, 1)
        self.assertEqual(self.control.admissions["stage-admission-1"].status, "admitted")
        self.assertEqual(self.control.events[-1].event_type, "plan_stage_admitted")
        with self.assertRaises(FrozenInstanceError):
            result.permit.work_id = "changed"

    def test_admission_ledger_and_canonical_event_share_atomic_snapshot(self):
        self.control.request_cancel("request-1")
        self.control.withdraw_cancel("request-1")
        result = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        snapshot = self.control.event_stream.snapshot()
        state = snapshot.states["execution_control"]
        event = snapshot.events[-1]
        self.assertEqual(result.permit.admission_sequence, event.sequence)
        self.assertEqual(event.event_type, "plan_stage_admitted")
        self.assertEqual(state.admissions["stage-1"], self.control.admissions["stage-1"])
        self.assertEqual(event.data["payload"]["admission_id"], "stage-1")

    def test_only_one_stage_can_be_active_and_work_ids_are_unique(self):
        first = self.control.admit_stage(
            admission_id="stage-1", work_id="work-1", plan_operation_id="operation-1",
        )
        second = self.control.admit_stage(
            admission_id="stage-2", work_id="work-2", plan_operation_id="operation-2",
        )
        duplicate = self.control.admit_stage(
            admission_id="stage-3", work_id="work-1", plan_operation_id="operation-3",
        )
        self.assertTrue(first.accepted)
        self.assertFalse(second.accepted)
        self.assertEqual(second.reason, "stage_already_active")
        self.assertFalse(duplicate.accepted)
        self.assertEqual(duplicate.reason, "duplicate_work")
        self.assertEqual(len(self.control.events), 1)

    def test_child_admission_requires_active_parent_and_matching_operation(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        mismatch = self.control.admit_child_work(
            admission_id="child-1", work_id="child-work", work_kind="invocation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="operation-2",
        )
        accepted = self.control.admit_child_work(
            admission_id="child-2", work_id="child-work-2", work_kind="invocation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="operation-1",
        )
        self.assertFalse(mismatch.accepted)
        self.assertEqual(mismatch.reason, "stage_operation_mismatch")
        self.assertTrue(accepted.accepted)
        self.assertEqual(self.control.events[-1].event_type, "child_work_admitted")

    def test_cancellation_pending_allows_children_but_blocks_new_stages(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        self.control.request_cancel("request-1")
        blocked = self.control.admit_stage(
            admission_id="stage-2", work_id="stage-work-2", plan_operation_id="operation-2",
        )
        child = self.control.admit_child_work(
            admission_id="child-1", work_id="child-work", work_kind="condition_evaluation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="operation-1",
        )
        self.assertFalse(blocked.accepted)
        self.assertEqual(blocked.reason, "cancellation_pending")
        self.assertTrue(child.accepted)

    def test_acknowledged_interruption_blocks_new_child_admissions(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        self.control.request_cancel("request-1")
        self.control.acknowledge_cancel("request-1")
        result = self.control.admit_child_work(
            admission_id="child-1", work_id="child-work", work_kind="verification",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="operation-1",
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "work_scope_not_permitted")

    def test_stage_cannot_complete_until_all_children_complete(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        child = self.control.admit_child_work(
            admission_id="child-1", work_id="child-work", work_kind="invocation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="operation-1",
        )
        blocked = self.control.complete_admission(stage.permit)
        self.assertFalse(blocked.accepted)
        self.assertEqual(blocked.reason, "stage_has_pending_children")
        completed_child = self.control.complete_admission(child.permit)
        completed_stage = self.control.complete_admission(stage.permit)
        self.assertTrue(completed_child.accepted)
        self.assertTrue(completed_stage.accepted)
        self.assertEqual(self.control.admissions["stage-1"].status, "completed")
        self.assertEqual(self.control.admissions["child-1"].status, "completed")

    def test_started_child_remains_pending_until_terminal_completion(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        child = self.control.admit_child_work(
            admission_id="child-1", work_id="child-work",
            work_kind="availability_probe",
            stage_admission_id=stage.permit.admission_id,
            plan_operation_id="operation-1",
        )
        self.assertTrue(self.control.start_work(child.permit).accepted)
        blocked_stage = self.control.complete_admission(stage.permit)
        blocked_close = self.control.close()
        self.assertEqual(blocked_stage.reason, "stage_has_pending_children")
        self.assertEqual(blocked_close.reason, "pending_admissions")
        self.assertTrue(self.control.complete_admission(child.permit).accepted)
        self.assertTrue(self.control.complete_admission(stage.permit).accepted)

    def test_previously_admitted_child_can_complete_after_interruption(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        child = self.control.admit_child_work(
            admission_id="child-1", work_id="invocation-1", work_kind="invocation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="operation-1",
        )
        self.control.request_cancel("request-1")
        self.control.acknowledge_cancel("request-1")
        completed = self.control.complete_admission(child.permit)
        self.assertTrue(completed.accepted)
        self.assertTrue(self.control.complete_admission(stage.permit).accepted)

    def test_follow_up_eligibility_uses_canonical_invocation_admission_order(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        condition = self.control.admit_child_work(
            admission_id="check-1", work_id="check-work", work_kind="condition_evaluation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="operation-1",
        )
        invocation = self.control.admit_child_work(
            admission_id="invoke-1", work_id="invoke-work", work_kind="invocation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="operation-1",
        )
        self.assertEqual(self.control.pre_interruption_dispatch_operations(), ())
        self.control.request_cancel("request-1")
        self.control.acknowledge_cancel("request-1")
        self.assertEqual(self.control.pre_interruption_dispatch_operations(), ("operation-1",))
        self.assertTrue(self.control.complete_admission(condition.permit).accepted)
        self.assertTrue(self.control.complete_admission(invocation.permit).accepted)
        self.assertTrue(self.control.complete_admission(stage.permit).accepted)
        self.control.close()
        self.assertEqual(self.control.pre_interruption_dispatch_operations(), ())

    def test_follow_up_eligibility_excludes_invocation_admitted_after_interruption(self):
        self.control.acknowledge_timeout(
            scope="plan", deadline=BASE_TIME + timedelta(minutes=1),
        )
        self.assertEqual(self.control.pre_interruption_dispatch_operations(), ())

    def test_permit_must_match_canonical_admission_sequence(self):
        result = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        forged = WorkPermit(
            run_id=result.permit.run_id,
            admission_id=result.permit.admission_id,
            work_id=result.permit.work_id,
            work_kind=result.permit.work_kind,
            stage_admission_id=result.permit.stage_admission_id,
            plan_operation_id=result.permit.plan_operation_id,
            admission_sequence=result.permit.admission_sequence + 1,
            _token=object(),
        )
        rejected = self.control.complete_admission(forged)
        self.assertFalse(rejected.accepted)
        self.assertEqual(rejected.reason, "invalid_permit")
        self.assertEqual(self.control.admissions["stage-1"].status, "admitted")

    def test_work_start_is_permit_bound_and_atomically_recorded(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        child = self.control.admit_child_work(
            admission_id="child-1", work_id="child-work",
            work_kind="condition_evaluation",
            stage_admission_id=stage.permit.admission_id,
            plan_operation_id="operation-1",
        )
        started = self.control.start_work(child.permit)
        self.assertTrue(started.accepted)
        self.assertEqual(self.control.admissions["child-1"].status, "started")
        self.assertEqual(self.control.events[-1].event_type, "work_started")
        self.assertEqual(self.control.events[-1].data, {
            "admission_id": "child-1", "work_id": "child-work",
            "work_kind": "condition_evaluation",
        })
        snapshot = self.control.event_stream.snapshot()
        self.assertEqual(
            snapshot.states["execution_control"].admissions["child-1"].status,
            "started",
        )
        self.assertEqual(
            snapshot.events[-1].data["payload"]["admission_id"], "child-1",
        )

    def test_work_start_is_one_shot_and_completed_admissions_cannot_start(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        first = self.control.start_work(stage.permit)
        repeated = self.control.start_work(stage.permit)
        self.assertTrue(first.accepted)
        self.assertFalse(repeated.accepted)
        self.assertTrue(repeated.idempotent)
        self.assertEqual(repeated.reason, "already_started")
        self.assertEqual(len(self.control.events), 2)
        self.assertTrue(self.control.complete_admission(stage.permit).accepted)
        after_completion = self.control.start_work(stage.permit)
        self.assertFalse(after_completion.accepted)
        self.assertEqual(after_completion.reason, "already_completed")

    def test_work_start_rejects_forged_and_cross_run_permits(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        forged = WorkPermit(
            run_id=stage.permit.run_id,
            admission_id=stage.permit.admission_id,
            work_id=stage.permit.work_id,
            work_kind=stage.permit.work_kind,
            stage_admission_id=stage.permit.stage_admission_id,
            plan_operation_id=stage.permit.plan_operation_id,
            admission_sequence=stage.permit.admission_sequence,
            _token=object(),
        )
        self.assertEqual(self.control.start_work(forged).reason, "invalid_permit")
        other = new_control(run_id="run-2")
        self.assertEqual(other.start_work(stage.permit).reason, "wrong_run")
        self.assertEqual(self.control.admissions["stage-1"].status, "admitted")

    def test_prepared_work_start_loses_atomically_to_interruption(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        prepared = self.control.prepare_work_start(stage.permit)
        self.assertIsNotNone(prepared.transition)
        self.control.acknowledge_timeout(
            scope="plan", deadline=BASE_TIME + timedelta(minutes=1),
        )
        rejected = self.control.event_stream.commit(prepared.transition)
        self.assertFalse(rejected.committed)
        self.assertEqual(rejected.rejection_reason, "stale_state")
        self.assertEqual(self.control.admissions["stage-1"].status, "admitted")
        self.assertEqual(self.control.events[-1].event_type, "timeout_occurred")

    def test_unstarted_admission_cannot_begin_after_interruption(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        self.control.acknowledge_timeout(
            scope="plan", deadline=BASE_TIME + timedelta(minutes=1),
        )
        result = self.control.start_work(stage.permit)
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "work_scope_not_permitted")
        self.assertEqual(self.control.admissions["stage-1"].status, "admitted")
        self.assertEqual(self.control.events[-1].event_type, "timeout_occurred")

    def test_admitted_but_unstarted_work_can_be_terminally_completed(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        child = self.control.admit_child_work(
            admission_id="child-1", work_id="child-work",
            work_kind="availability_probe",
            stage_admission_id=stage.permit.admission_id,
            plan_operation_id="operation-1",
        )
        self.assertTrue(self.control.complete_admission(child.permit).accepted)
        self.assertEqual(self.control.admissions["child-1"].status, "completed")
        self.assertEqual(
            [event.event_type for event in self.control.events],
            ["plan_stage_admitted", "child_work_admitted", "work_admission_completed"],
        )

    def test_permits_cannot_cross_runs_or_be_replayed(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        other = new_control(run_id="run-2")
        self.assertEqual(other.complete_admission(stage.permit).reason, "wrong_run")
        self.assertTrue(self.control.complete_admission(stage.permit).accepted)
        replay = self.control.complete_admission(stage.permit)
        self.assertFalse(replay.accepted)
        self.assertEqual(replay.reason, "already_completed")

    def test_close_rejects_pending_admissions_without_mutation(self):
        self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        before = self.control.event_stream.snapshot()
        result = self.control.close()
        after = self.control.event_stream.snapshot()
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "pending_admissions")
        self.assertIs(before.states["execution_control"], after.states["execution_control"])
        self.assertEqual(before.events, after.events)

    def test_stage_admission_loses_atomically_to_prior_cancellation_commit(self):
        prepared = self.control.prepare_stage_admission(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        self.assertTrue(self.control.request_cancel("request-1").accepted)
        rejected = self.control.event_stream.commit(prepared.transition)
        self.assertFalse(rejected.committed)
        self.assertEqual(rejected.rejection_reason, "stale_state")
        self.assertEqual(self.control.state, "cancellation_pending")
        self.assertEqual(self.control.admissions, {})
        self.assertEqual([event.event_type for event in self.control.events], ["cancellation_requested"])

    def test_child_admission_loses_atomically_to_interruption_acknowledgement(self):
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        prepared = self.control.prepare_child_work_admission(
            admission_id="child-1", work_id="child-work", work_kind="invocation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="operation-1",
        )
        self.control.request_cancel("request-1")
        self.control.acknowledge_cancel("request-1")
        rejected = self.control.event_stream.commit(prepared.transition)
        self.assertFalse(rejected.committed)
        self.assertEqual(rejected.rejection_reason, "stale_state")
        self.assertNotIn("child-1", self.control.admissions)
        self.assertEqual(self.control.state, "interrupted")

    def test_prepared_admission_is_pure_and_stale_commit_is_rejected(self):
        prepared = self.control.prepare_stage_admission(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="operation-1",
        )
        self.assertIsNotNone(prepared.transition)
        self.assertEqual(self.control.admissions, {})
        self.control.admit_stage(
            admission_id="stage-2", work_id="stage-work-2", plan_operation_id="operation-2",
        )
        rejected = self.control.event_stream.commit(prepared.transition)
        self.assertFalse(rejected.committed)
        self.assertEqual(rejected.rejection_reason, "stale_state")
        self.assertEqual(set(self.control.admissions), {"stage-2"})

    def test_control_state_and_events_share_one_stream_snapshot(self):
        self.control.request_cancel("request-1")
        self.control.acknowledge_cancel("request-1")
        snapshot = self.control.event_stream.snapshot()
        self.assertIs(snapshot.states["execution_control"], self.control._state_cell.read())
        self.assertEqual(snapshot.events, tuple(event.canonical_event for event in self.control.events))
        self.assertIs(self.control.events[-1].canonical_event, snapshot.events[-1])
        self.assertEqual(self.control.view().interruption_sequence, snapshot.events[-1].sequence)

    def test_preparation_is_pure_until_commit(self):
        before = self.control.event_stream.snapshot()
        prepared = self.control.prepare_request_cancel("request-1")
        after = self.control.event_stream.snapshot()
        self.assertIsNotNone(prepared.transition)
        self.assertIs(before.states["execution_control"], after.states["execution_control"])
        self.assertEqual(before.events, after.events)
        self.assertEqual(self.control.state, "active")
        result = self.control.request_cancel("request-1")
        self.assertTrue(result.accepted)
        self.assertEqual(self.control.state, "cancellation_pending")

    def test_stale_prepared_control_transition_is_rejected(self):
        prepared = self.control.prepare_request_cancel("request-1")
        self.control.request_cancel("request-2")
        result = self.control.event_stream.commit(prepared.transition)
        self.assertFalse(result.committed)
        self.assertEqual(result.rejection_reason, "stale_state")
        self.assertEqual(self.control.state, "cancellation_pending")
        self.assertEqual(self.control.events[-1].request_id, "request-2")


if __name__ == "__main__":
    unittest.main()
