"""Tests for the per-run global execution event stream."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from threading import Lock

from coordinator.event_stream import (
    CommitResult,
    EventContract,
    EventEmitter,
    EventSpecification,
    EventStream,
    PreparationResult,
    PreparedEventBatch,
    PreparedTransition,
    StateCell,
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
    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("clock failure")
        return BASE_TIME


def validate_payload(data):
    if not isinstance(data.get("message"), str) or not data["message"]:
        raise ValueError("message is required")


class EventStreamTests(unittest.TestCase):
    def setUp(self):
        contracts = (
            EventContract(
                event_type="record_created",
                version=2,
                allowed_sources=frozenset({"execution_record"}),
                validator=validate_payload,
            ),
            EventContract(
                event_type="cancel_requested",
                version=1,
                allowed_sources=frozenset({"execution_control"}),
            ),
        )
        self.stream = EventStream(run_id="run-1", contracts=contracts, clock=FakeClock())
        self.record_emitter = self.stream.register_emitter("execution_record")
        self.control_emitter = self.stream.register_emitter("execution_control")

    def test_records_event_with_stream_assigned_metadata(self):
        result = self.record_emitter.record("record_created", {"message": "created"})
        self.assertTrue(result.accepted)
        event = result.event
        self.assertEqual(event.run_id, "run-1")
        self.assertEqual(event.sequence, 1)
        self.assertEqual(event.event_type, "record_created")
        self.assertEqual(event.source, "execution_record")
        self.assertEqual(event.contract_version, 2)
        self.assertEqual(event.timestamp, BASE_TIME)
        self.assertEqual(dict(event.data), {"message": "created"})

    def test_emitter_cannot_claim_another_source(self):
        result = self.record_emitter.record("cancel_requested", {"request_id": "r-1"})
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "emitter_not_authorized")
        self.assertEqual(self.stream.events, ())

    def test_unknown_event_type_is_rejected_without_consuming_sequence(self):
        rejected = self.record_emitter.record("unknown", {})
        accepted = self.record_emitter.record("record_created", {"message": "created"})
        self.assertFalse(rejected.accepted)
        self.assertEqual(rejected.reason, "unknown_event_type")
        self.assertEqual(accepted.event.sequence, 1)

    def test_malformed_event_type_is_rejected_without_consuming_sequence(self):
        rejected = self.record_emitter.record([], {})
        accepted = self.record_emitter.record("record_created", {"message": "created"})
        self.assertFalse(rejected.accepted)
        self.assertEqual(rejected.reason, "invalid_event_type")
        self.assertEqual(accepted.event.sequence, 1)

    def test_invalid_payload_is_rejected_without_consuming_sequence(self):
        rejected = self.record_emitter.record("record_created", {"message": ""})
        accepted = self.record_emitter.record("record_created", {"message": "ok"})
        self.assertFalse(rejected.accepted)
        self.assertEqual(rejected.reason, "invalid_event_data")
        self.assertEqual(accepted.event.sequence, 1)

    def test_nested_data_is_copied_and_deeply_immutable(self):
        original = {"nested": {"items": [1, {"value": "before"}]}}
        result = self.control_emitter.record("cancel_requested", original)
        original["nested"]["items"][1]["value"] = "after"
        event = result.event
        self.assertEqual(event.data["nested"]["items"][1]["value"], "before")
        with self.assertRaises(TypeError):
            event.data["nested"]["new"] = "value"
        with self.assertRaises(TypeError):
            event.data["nested"]["items"][1]["value"] = "changed"
        with self.assertRaises(FrozenInstanceError):
            event.sequence = 10

    def test_unsupported_values_are_rejected(self):
        result = self.control_emitter.record("cancel_requested", {"value": object()})
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "invalid_event_data")
        self.assertEqual(self.stream.events, ())

    def test_queries_return_ordered_read_only_snapshots(self):
        self.record_emitter.record("record_created", {"message": "one"})
        self.control_emitter.record("cancel_requested", {"request_id": "r-1"})
        self.record_emitter.record("record_created", {"message": "two"})
        self.assertEqual([e.sequence for e in self.stream.events], [1, 2, 3])
        self.assertEqual([e.sequence for e in self.stream.events_by_type("record_created")], [1, 3])
        self.assertEqual([e.sequence for e in self.stream.events_by_source("execution_control")], [2])
        self.assertEqual([e.sequence for e in self.stream.events_from(2)], [2, 3])
        with self.assertRaises(AttributeError):
            self.stream.events.append("not an event")

    def test_close_rejects_new_events_and_preserves_history(self):
        accepted = self.record_emitter.record("record_created", {"message": "created"})
        self.stream.close()
        rejected = self.record_emitter.record("record_created", {"message": "late"})
        self.assertTrue(self.stream.is_closed)
        self.assertFalse(rejected.accepted)
        self.assertEqual(rejected.reason, "stream_closed")
        self.assertEqual(self.stream.events, (accepted.event,))
        self.assertEqual(accepted.event.sequence, 1)

    def test_close_is_idempotent(self):
        self.stream.close()
        self.stream.close()
        self.assertTrue(self.stream.is_closed)

    def test_clock_failure_does_not_consume_sequence_or_append(self):
        stream = EventStream(
            run_id="run-clock",
            contracts=(EventContract("event", 1, frozenset({"worker"})),),
            clock=FailingClock(),
        )
        emitter = stream.register_emitter("worker")
        with self.assertRaises(RuntimeError):
            emitter.record("event", {})
        self.assertEqual(stream.events, ())
        result = emitter.record("event", {})
        self.assertEqual(result.event.sequence, 1)

    def test_concurrent_registrations_receive_unique_monotonic_sequences(self):
        def record(index):
            return self.control_emitter.record("cancel_requested", {"index": index})

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(record, range(40)))
        self.assertTrue(all(result.accepted for result in results))
        sequences = [event.sequence for event in self.stream.events]
        self.assertEqual(sequences, list(range(1, 41)))
        self.assertEqual(len(set(sequences)), 40)

    def test_emitter_identity_is_immutable_and_unregistered_handles_are_rejected(self):
        with self.assertRaises(FrozenInstanceError):
            self.record_emitter._source = "execution_control"
        forged = EventEmitter(self.stream, "execution_record", object())
        rejected = self.stream.commit(
            PreparedEventBatch(forged, (EventSpecification("record_created", {"message": "forged"}),))
        )
        self.assertFalse(rejected.committed)
        self.assertEqual(rejected.rejection_reason, "invalid_emitter")
        self.assertEqual(self.stream.events, ())

    def test_invalid_emitter_source_cannot_be_registered(self):
        with self.assertRaises(ValueError):
            self.stream.register_emitter("unregistered_component")

    def test_closed_stream_cannot_register_new_emitters(self):
        self.stream.close()
        with self.assertRaises(RuntimeError):
            self.stream.register_emitter("execution_record")

    def test_duplicate_contract_types_are_rejected(self):
        with self.assertRaises(ValueError):
            EventStream(
                run_id="run-duplicate",
                contracts=(
                    EventContract("same", 1, frozenset({"worker"})),
                    EventContract("same", 2, frozenset({"worker"})),
                ),
            )


    def test_commit_accepts_multiple_event_batches_with_global_sequences(self):
        record_batch = PreparedEventBatch(
            self.record_emitter,
            (
                EventSpecification("record_created", {"message": "one"}),
                EventSpecification("record_created", {"message": "two"}),
            ),
        )
        control_batch = PreparedEventBatch(
            self.control_emitter,
            (EventSpecification("cancel_requested", {"request_id": "r-1"}),),
        )
        result = self.stream.commit(record_batch, control_batch)
        self.assertIsInstance(result, CommitResult)
        self.assertTrue(result.committed)
        self.assertEqual([event.sequence for event in result.events], [1, 2, 3])
        self.assertEqual([event.sequence for event in self.stream.events], [1, 2, 3])
        self.assertEqual([event.source for event in result.events],
                         ["execution_record", "execution_record", "execution_control"])

    def test_invalid_event_in_batch_rejects_every_event_without_sequence_consumption(self):
        batch = PreparedEventBatch(
            self.record_emitter,
            (
                EventSpecification("record_created", {"message": "valid"}),
                EventSpecification("record_created", {"message": ""}),
            ),
        )
        rejected = self.stream.commit(batch)
        accepted = self.record_emitter.record("record_created", {"message": "after"})
        self.assertFalse(rejected.committed)
        self.assertEqual(rejected.rejection_reason, "invalid_event_data")
        self.assertEqual(rejected.events, ())
        self.assertEqual(accepted.event.sequence, 1)
        self.assertEqual(len(self.stream.events), 1)

    def test_empty_commit_and_empty_event_batch_are_rejected(self):
        no_items = self.stream.commit()
        empty_batch = PreparedEventBatch(self.record_emitter, ())
        rejected = self.stream.commit(empty_batch)
        accepted = self.record_emitter.record("record_created", {"message": "after"})
        self.assertFalse(no_items.committed)
        self.assertEqual(no_items.rejection_reason, "empty_batch")
        self.assertFalse(rejected.committed)
        self.assertEqual(rejected.rejection_reason, "empty_batch")
        self.assertEqual(accepted.event.sequence, 1)

    def test_invalid_commit_item_is_rejected(self):
        rejected = self.stream.commit(object())
        self.assertFalse(rejected.committed)
        self.assertEqual(rejected.rejection_reason, "invalid_commit_item")
        self.assertEqual(self.stream.events, ())

    def test_commit_after_close_is_rejected(self):
        self.stream.close()
        rejected = self.stream.commit(
            PreparedEventBatch(
                self.record_emitter,
                (EventSpecification("record_created", {"message": "late"}),),
            )
        )
        self.assertFalse(rejected.committed)
        self.assertEqual(rejected.rejection_reason, "stream_closed")
        self.assertEqual(self.stream.events, ())


    def test_event_specification_freezes_payload_when_prepared(self):
        original = {"nested": {"value": "before"}}
        specification = EventSpecification("cancel_requested", original)
        original["nested"]["value"] = "after"
        with self.assertRaises(TypeError):
            specification.data["nested"]["value"] = "changed"
        result = self.stream.commit(
            PreparedEventBatch(self.control_emitter, (specification,))
        )
        self.assertTrue(result.committed)
        self.assertEqual(result.events[0].data["nested"]["value"], "before")

    def test_state_cell_reads_initial_state_and_uses_stream_lock(self):
        initial_state = {"status": "pending"}
        cell = self.stream.register_state_cell(
            owner="execution_record",
            emitter=self.record_emitter,
            initial_state=initial_state,
        )
        self.assertIsInstance(cell, StateCell)
        self.assertIs(cell.read(), initial_state)
        self.assertIs(cell._lock, self.stream._lock)
        self.assertFalse(hasattr(cell, "__dict__"))

    def test_state_cell_registration_is_unique_per_owner(self):
        self.stream.register_state_cell(
            owner="execution_record",
            emitter=self.record_emitter,
            initial_state=object(),
        )
        with self.assertRaises(ValueError):
            self.stream.register_state_cell(
                owner="execution_record",
                emitter=self.record_emitter,
                initial_state=object(),
            )

    def test_state_cell_registration_rejects_invalid_owner_and_emitter(self):
        with self.assertRaises(ValueError):
            self.stream.register_state_cell(
                owner="coordinator",
                emitter=self.record_emitter,
                initial_state=object(),
            )
        with self.assertRaises(ValueError):
            self.stream.register_state_cell(
                owner="execution_record",
                emitter=self.control_emitter,
                initial_state=object(),
            )
        forged = EventEmitter(self.stream, "execution_record", self.stream._capability)
        with self.assertRaises(ValueError):
            self.stream.register_state_cell(
                owner="execution_record",
                emitter=forged,
                initial_state=object(),
            )

    def test_state_cell_registration_rejects_closed_stream(self):
        self.stream.close()
        with self.assertRaises(RuntimeError):
            self.stream.register_state_cell(
                owner="execution_record",
                emitter=self.record_emitter,
                initial_state=object(),
            )

    def test_state_cell_cannot_be_constructed_or_subclassed_publicly(self):
        with self.assertRaises(TypeError):
            StateCell(object(), Lock())
        with self.assertRaises(TypeError):
            type("DerivedStateCell", (StateCell,), {})

    def test_state_cells_are_isolated_between_streams(self):
        other_stream = EventStream(
            run_id="run-2",
            contracts=(EventContract("record_created", 1, frozenset({"execution_record"})),),
        )
        other_emitter = other_stream.register_emitter("execution_record")
        first = self.stream.register_state_cell(
            owner="execution_record",
            emitter=self.record_emitter,
            initial_state=object(),
        )
        second = other_stream.register_state_cell(
            owner="execution_record",
            emitter=other_emitter,
            initial_state=object(),
        )
        self.assertIsNot(first._lock, second._lock)

    def test_prepared_transition_is_frozen_and_normalizes_events(self):
        state = {"status": "pending"}
        cell = self.stream.register_state_cell(
            owner="execution_record",
            emitter=self.record_emitter,
            initial_state=state,
        )
        specification = EventSpecification("record_created", {"message": "created"})
        transition = PreparedTransition(
            state_cell=cell,
            expected_state=state,
            new_state={"status": "running"},
            emitter=self.record_emitter,
            events=[specification],
        )
        self.assertEqual(transition.events, (specification,))
        with self.assertRaises(FrozenInstanceError):
            transition.new_state = state

    def test_prepared_transition_rejects_invalid_structure(self):
        with self.assertRaises(TypeError):
            PreparedTransition(
                state_cell=object(),
                expected_state=object(),
                new_state=object(),
                emitter=self.record_emitter,
                events=(),
            )
        cell = self.stream.register_state_cell(
            owner="execution_record",
            emitter=self.record_emitter,
            initial_state=object(),
        )
        with self.assertRaises(TypeError):
            PreparedTransition(
                state_cell=cell,
                expected_state=object(),
                new_state=object(),
                emitter=self.record_emitter,
                events=(object(),),
            )

    def test_preparation_result_enforces_exclusive_outcomes(self):
        cell = self.stream.register_state_cell(
            owner="execution_record",
            emitter=self.record_emitter,
            initial_state=object(),
        )
        transition = PreparedTransition(
            state_cell=cell,
            expected_state=cell.read(),
            new_state=object(),
            emitter=self.record_emitter,
            events=(),
        )
        prepared = PreparationResult(transition=transition)
        rejected = PreparationResult(rejection_reason="invalid_domain_state")
        self.assertIs(prepared.transition, transition)
        self.assertEqual(rejected.rejection_reason, "invalid_domain_state")
        with self.assertRaises(ValueError):
            PreparationResult()
        with self.assertRaises(ValueError):
            PreparationResult(transition=transition, rejection_reason="conflict")
        with self.assertRaises(ValueError):
            PreparationResult(rejection_reason="  ")

    def test_emitter_registration_uses_identity_not_dataclass_equality(self):
        forged = EventEmitter(self.stream, "execution_record", self.stream._capability)
        self.assertIsNot(forged, self.record_emitter)
        self.assertFalse(self.stream._is_registered_emitter(forged))
        self.assertTrue(self.stream._is_registered_emitter(self.record_emitter))


if __name__ == "__main__":
    unittest.main()
