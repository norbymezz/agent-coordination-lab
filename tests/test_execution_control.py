"""Tests for per-run interruption control."""

import unittest
from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone

from coordinator.execution_control import ExecutionControl

BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)


class FakeClock:
    def __init__(self):
        self.current = BASE_TIME

    def __call__(self):
        value = self.current
        self.current += timedelta(seconds=1)
        return value


class ExecutionControlTests(unittest.TestCase):
    def setUp(self):
        self.control = ExecutionControl(run_id="run-1", clock=FakeClock())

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
        self.assertEqual(view.scope, "post_interruption_follow_up")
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
        control = ExecutionControl(run_id="run-2", clock=lambda: next(times))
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

    def test_invalid_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            ExecutionControl(run_id=" ")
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


if __name__ == "__main__":
    unittest.main()
