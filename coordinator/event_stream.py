"""Per-run, immutable and globally sequenced execution event stream."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite
from threading import Lock
from types import MappingProxyType
from typing import Any


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _validate_non_empty(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")


def _validate_timestamp(value: datetime) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Event timestamp must be a timezone-aware datetime.")


def _freeze(value: Any) -> Any:
    """Copy supported data into recursively immutable containers."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not isfinite(value):
            raise ValueError("Non-finite numbers are not supported in event data.")
        return value
    if isinstance(value, Mapping):
        frozen: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("Event-data mapping keys must be strings.")
            frozen[key] = _freeze(item)
        return MappingProxyType(frozen)
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    raise TypeError(f"Unsupported event-data value: {type(value).__name__}.")


@dataclass(frozen=True)
class EventContract:
    """Validation and source-authorization rules for one event type."""

    event_type: str
    version: int
    allowed_sources: frozenset[str]
    validator: Callable[[Mapping[str, Any]], bool | None] | None = None

    def __post_init__(self) -> None:
        _validate_non_empty(self.event_type, "event_type")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise ValueError("Contract version must be a positive integer.")
        if isinstance(self.allowed_sources, str):
            raise TypeError("allowed_sources must be a collection of source identifiers.")
        sources = frozenset(self.allowed_sources)
        if not sources:
            raise ValueError("An event contract must authorize at least one source.")
        for source in sources:
            _validate_non_empty(source, "allowed source")
        object.__setattr__(self, "allowed_sources", sources)
        if self.validator is not None and not callable(self.validator):
            raise TypeError("validator must be callable.")


@dataclass(frozen=True)
class ExecutionEvent:
    """One immutable event in a run's globally ordered history."""

    run_id: str
    sequence: int
    event_type: str
    source: str
    timestamp: datetime
    contract_version: int
    data: Mapping[str, Any]

    def __post_init__(self) -> None:
        _validate_non_empty(self.run_id, "run_id")
        _validate_non_empty(self.event_type, "event_type")
        _validate_non_empty(self.source, "source")
        if isinstance(self.sequence, bool) or not isinstance(self.sequence, int) or self.sequence < 1:
            raise ValueError("Event sequence must be a positive integer.")
        if (
            isinstance(self.contract_version, bool)
            or not isinstance(self.contract_version, int)
            or self.contract_version < 1
        ):
            raise ValueError("Contract version must be a positive integer.")
        _validate_timestamp(self.timestamp)
        if not isinstance(self.data, Mapping):
            raise TypeError("Event data must be a mapping.")
        object.__setattr__(self, "data", _freeze(self.data))


@dataclass(frozen=True)
class EventSpecification:
    """Caller-supplied immutable event content without stream-assigned metadata."""

    event_type: str
    data: Mapping[str, Any]

    def __post_init__(self) -> None:
        if isinstance(self.data, Mapping):
            object.__setattr__(self, "data", _freeze(self.data))


@dataclass(frozen=True, eq=False)
class EventEmitter:
    """Immutable capability handle bound to one registered source identity."""

    _stream: EventStream
    _source: str
    _capability: object

    @property
    def source(self) -> str:
        return self._source

    def record(self, event_type: str, data: Mapping[str, Any]) -> EventAppendResult:
        """Compatibility façade; canonical history is written only by commit()."""
        try:
            batch = PreparedEventBatch(self, (EventSpecification(event_type, data),))
        except (TypeError, ValueError):
            return EventAppendResult(accepted=False, reason="invalid_event_data")
        result = self._stream.commit(batch)
        event = result.events[0] if result.committed else None
        return EventAppendResult(
            accepted=result.committed,
            event=event,
            reason=result.rejection_reason,
        )


@dataclass(frozen=True, slots=True)
class PreparedTransition:
    """Complete proposed replacement for one registered StateCell."""

    state_cell: StateCell
    expected_state: Any
    new_state: Any
    emitter: EventEmitter
    events: tuple[EventSpecification, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.state_cell, StateCell):
            raise TypeError("state_cell must be a StateCell.")
        if not isinstance(self.emitter, EventEmitter):
            raise TypeError("emitter must be an EventEmitter.")
        try:
            events = tuple(self.events)
        except TypeError as exc:
            raise TypeError("events must be an iterable of EventSpecification values.") from exc
        if any(not isinstance(event, EventSpecification) for event in events):
            raise TypeError("events must contain only EventSpecification values.")
        object.__setattr__(self, "events", events)


@dataclass(frozen=True, slots=True)
class PreparationResult:
    """Immutable result of a component-level transition preparation."""

    transition: PreparedTransition | None = None
    rejection_reason: str | None = None

    def __post_init__(self) -> None:
        if self.transition is not None:
            if not isinstance(self.transition, PreparedTransition) or self.rejection_reason is not None:
                raise ValueError("A prepared result requires one transition and no rejection reason.")
            return
        if not isinstance(self.rejection_reason, str) or not self.rejection_reason.strip():
            raise ValueError("A rejected preparation requires a non-empty rejection reason.")


_STATE_CELL_TOKEN = object()


class StateCell:
    """Identity-based holder for one immutable state reference and its shared lock."""

    __slots__ = ("_state", "_lock")

    def __init_subclass__(cls, **kwargs: Any) -> None:
        raise TypeError("StateCell cannot be subclassed.")

    def __new__(cls, *args: Any, **kwargs: Any) -> StateCell:
        if cls is not StateCell:
            raise TypeError("StateCell cannot be subclassed.")
        return super().__new__(cls)

    def __init__(self, state: Any, lock: Lock, *, _token: object | None = None) -> None:
        if _token is not _STATE_CELL_TOKEN:
            raise TypeError("StateCell instances must be created by EventStream registration.")
        self._state = state
        self._lock = lock

    def read(self) -> Any:
        """Return the current immutable state reference under the shared run lock."""
        with self._lock:
            return self._state


@dataclass(frozen=True, slots=True)
class _StateCellRegistration:
    cell: StateCell
    owner: str
    emitter: EventEmitter
    run_id: str
    state_type: type


@dataclass(frozen=True, slots=True)
class PreparedEventBatch:
    """Non-empty ordered event specifications authorized by one emitter."""

    emitter: EventEmitter
    events: tuple[EventSpecification, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.emitter, EventEmitter):
            raise TypeError("emitter must be an EventEmitter.")
        try:
            events = tuple(self.events)
        except TypeError as exc:
            raise TypeError("events must be an iterable of EventSpecification values.") from exc
        if not events:
            raise ValueError("PreparedEventBatch requires at least one event specification.")
        if any(not isinstance(event, EventSpecification) for event in events):
            raise TypeError("events must contain only EventSpecification values.")
        object.__setattr__(self, "events", events)


@dataclass(frozen=True, slots=True)
class CommitResult:
    """Immutable result of an all-or-nothing event commit."""

    committed: bool
    events: tuple[ExecutionEvent, ...] = ()
    rejection_reason: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.committed, bool):
            raise TypeError("committed must be a bool.")
        try:
            events = tuple(self.events)
        except TypeError as exc:
            raise TypeError("events must be an iterable of ExecutionEvent values.") from exc
        if any(not isinstance(event, ExecutionEvent) for event in events):
            raise TypeError("events must contain only ExecutionEvent values.")
        if self.committed:
            if self.rejection_reason is not None:
                raise ValueError("A committed result cannot have a rejection reason.")
        elif events or not isinstance(self.rejection_reason, str) or not self.rejection_reason.strip():
            raise ValueError("A rejected result requires no events and a non-empty rejection reason.")
        object.__setattr__(self, "events", events)


@dataclass(frozen=True)
class EventAppendResult:
    """Backward-compatible result returned by EventEmitter.record()."""

    accepted: bool
    event: ExecutionEvent | None = None
    reason: str | None = None

@dataclass(frozen=True, slots=True)
class EventStreamSnapshot:
    """Coherent immutable view of a run's state and canonical event history."""

    run_id: str
    closed: bool
    states: Mapping[str, object]
    events: tuple[ExecutionEvent, ...]

    def __post_init__(self) -> None:
        _validate_non_empty(self.run_id, "run_id")

        if not isinstance(self.closed, bool):
            raise TypeError("closed must be a bool.")
        if not isinstance(self.states, Mapping):
            raise TypeError("states must be a mapping.")

        states = dict(self.states)
        for owner in states:
            _validate_non_empty(owner, "state owner")

        try:
            events = tuple(self.events)
        except TypeError as exc:
            raise TypeError(
                "events must be an iterable of ExecutionEvent values."
            ) from exc
        if any(not isinstance(event, ExecutionEvent) for event in events):
            raise TypeError("events must contain only ExecutionEvent values.")

        object.__setattr__(self, "states", MappingProxyType(states))
        object.__setattr__(self, "events", events)


class EventStream:
    """Thread-safe in-memory event stream and per-run commit boundary.

    The Coordinator owns the stream and distributes EventEmitter handles to
    authorized components. The stream assigns the only authoritative sequence
    for the run. It does not persist events.
    """

    def __init__(
        self,
        *,
        run_id: str,
        contracts: Iterable[EventContract],
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        _validate_non_empty(run_id, "run_id")
        if clock is not None and not callable(clock):
            raise TypeError("clock must be callable.")
        contract_map: dict[str, EventContract] = {}
        for contract in contracts:
            if not isinstance(contract, EventContract):
                raise TypeError("contracts must contain EventContract instances.")
            if contract.event_type in contract_map:
                raise ValueError(f"Duplicate event contract: {contract.event_type}.")
            contract_map[contract.event_type] = contract
        if not contract_map:
            raise ValueError("At least one event contract is required.")

        self._run_id = run_id
        self._contracts = MappingProxyType(contract_map)
        self._clock = clock or _utc_now
        self._events: tuple[ExecutionEvent, ...] = ()
        self._closed = False
        self._lock = Lock()
        self._capability = object()
        self._emitters: dict[int, EventEmitter] = {}
        self._state_cells: dict[int, _StateCellRegistration] = {}
        self._state_cell_owners: dict[str, StateCell] = {}

    @property
    def run_id(self) -> str:
        return self._run_id

    @property
    def is_closed(self) -> bool:
        with self._lock:
            return self._closed

    @property
    def events(self) -> tuple[ExecutionEvent, ...]:
        with self._lock:
            return self._events

    def snapshot(self) -> EventStreamSnapshot:
        """Return a coherent snapshot of state cells and canonical history."""
        with self._lock:
            return EventStreamSnapshot(
                run_id=self._run_id,
                closed=self._closed,
                states={
                    owner: cell._state
                    for owner, cell in self._state_cell_owners.items()
                },
                events=self._events,
            )

    def register_emitter(self, source: str) -> EventEmitter:
        """Create a source-bound handle; intended to be called by Coordinator."""
        _validate_non_empty(source, "source")
        with self._lock:
            if self._closed:
                raise RuntimeError("Cannot register an emitter on a closed event stream.")
            if not any(source in contract.allowed_sources for contract in self._contracts.values()):
                raise ValueError(f"Source is not authorized by any event contract: {source}.")
            emitter = EventEmitter(self, source, self._capability)
            self._emitters[id(emitter)] = emitter
            return emitter

    def _is_registered_emitter(self, emitter: Any) -> bool:
        return (
            isinstance(emitter, EventEmitter)
            and self._emitters.get(id(emitter)) is emitter
            and emitter._stream is self
            and emitter._capability is self._capability
        )

    def register_state_cell(
        self,
        *,
        owner: str,
        emitter: EventEmitter,
        initial_state: Any,
    ) -> StateCell:
        """Register the single state cell owned by an execution component."""
        if owner not in ("execution_record", "execution_control"):
            raise ValueError("owner must be 'execution_record' or 'execution_control'.")
        with self._lock:
            if self._closed:
                raise RuntimeError("Cannot register a state cell on a closed event stream.")
            if owner in self._state_cell_owners:
                raise ValueError(f"A StateCell is already registered for owner: {owner}.")
            if not self._is_registered_emitter(emitter):
                raise ValueError("emitter must be registered with this EventStream.")
            if emitter._source != owner:
                raise ValueError("emitter source must match the StateCell owner.")

            cell = StateCell(initial_state, self._lock, _token=_STATE_CELL_TOKEN)
            registration = _StateCellRegistration(
                cell=cell,
                owner=owner,
                emitter=emitter,
                run_id=self._run_id,
                state_type=type(initial_state),
            )
            self._state_cells[id(cell)] = registration
            self._state_cell_owners[owner] = cell
            return cell

    def events_by_type(self, event_type: str) -> tuple[ExecutionEvent, ...]:
        with self._lock:
            return tuple(event for event in self._events if event.event_type == event_type)

    def events_by_source(self, source: str) -> tuple[ExecutionEvent, ...]:
        with self._lock:
            return tuple(event for event in self._events if event.source == source)

    def events_from(self, sequence: int) -> tuple[ExecutionEvent, ...]:
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            raise ValueError("sequence must be a positive integer.")
        with self._lock:
            return tuple(event for event in self._events if event.sequence >= sequence)

    def close(self) -> None:
        """Stop accepting commits while retaining the read-only history."""
        with self._lock:
            self._closed = True

    def commit(self, *items: Any) -> CommitResult:
        """Validate and atomically publish state transitions and event batches."""
        return self._commit(items, close_after=False)

    def commit_and_close(self, *items: Any) -> CommitResult:
        """Atomically publish the final transaction and reject all later commits."""
        return self._commit(items, close_after=True)

    def _commit(self, items: tuple[Any, ...], *, close_after: bool) -> CommitResult:
        """Validate and publish transitions; optionally close under the same lock."""
        with self._lock:
            if self._closed:
                return CommitResult(False, rejection_reason="stream_closed")
            if not items:
                return CommitResult(False, rejection_reason="empty_batch")

            # Phase 1: validate outer item structure and event collection shape.
            # Keep normalized tuples local; no transaction-managed state changes.
            normalized: list[tuple[str, Any, tuple[Any, ...]]] = []
            for item in items:
                if isinstance(item, PreparedTransition):
                    try:
                        cell = item.state_cell
                        expected_state = item.expected_state
                        new_state = item.new_state
                        emitter = item.emitter
                        events = tuple(item.events)
                    except (AttributeError, TypeError):
                        return CommitResult(False, rejection_reason="invalid_prepared_transition")
                    if not isinstance(events, tuple):
                        return CommitResult(False, rejection_reason="invalid_prepared_transition")
                    if any(not isinstance(specification, EventSpecification) for specification in events):
                        return CommitResult(False, rejection_reason="invalid_event_specification")
                    normalized.append(("transition", item, events))
                elif isinstance(item, PreparedEventBatch):
                    try:
                        emitter = item.emitter
                        events = tuple(item.events)
                    except (AttributeError, TypeError):
                        return CommitResult(False, rejection_reason="invalid_prepared_event_batch")
                    if not events:
                        return CommitResult(False, rejection_reason="empty_batch")
                    if any(not isinstance(specification, EventSpecification) for specification in events):
                        return CommitResult(False, rejection_reason="invalid_event_specification")
                    normalized.append(("event_batch", item, events))
                else:
                    return CommitResult(False, rejection_reason="invalid_commit_item")

            # Phase 2: one transition per StateCell identity.
            seen_cells: set[int] = set()
            for kind, item, _ in normalized:
                if kind != "transition":
                    continue
                cell = item.state_cell
                if isinstance(cell, StateCell):
                    identity = id(cell)
                    if identity in seen_cells:
                        return CommitResult(False, rejection_reason="duplicate_state_cell")
                    seen_cells.add(identity)

            # Phase 3: validate cell registration and emitter capabilities.
            registrations: dict[int, _StateCellRegistration] = {}
            for kind, item, _ in normalized:
                if kind == "transition":
                    cell = item.state_cell
                    emitter = item.emitter
                    if not isinstance(cell, StateCell):
                        return CommitResult(False, rejection_reason="invalid_state_cell")
                    registration = self._state_cells.get(id(cell))
                    if registration is None or registration.cell is not cell:
                        return CommitResult(False, rejection_reason="state_cell_not_registered")
                    if registration.run_id != self._run_id or cell._lock is not self._lock:
                        return CommitResult(False, rejection_reason="state_cell_run_mismatch")
                    if (
                        not self._is_registered_emitter(emitter)
                        or registration.emitter is not emitter
                        or emitter._source != registration.owner
                    ):
                        return CommitResult(False, rejection_reason="state_cell_emitter_mismatch")
                    registrations[id(cell)] = registration
                else:
                    emitter = item.emitter
                    if not self._is_registered_emitter(emitter):
                        return CommitResult(False, rejection_reason="invalid_emitter")

            # Phase 4: validate optimistic state references and exact state types.
            for kind, item, _ in normalized:
                if kind != "transition":
                    continue
                cell = item.state_cell
                registration = registrations[id(cell)]
                if cell._state is not item.expected_state:
                    return CommitResult(False, rejection_reason="stale_state")
                if type(item.new_state) is not registration.state_type:
                    return CommitResult(False, rejection_reason="invalid_state_type")

            # Phase 5: validate event contracts/data in deterministic caller order.
            prepared_events: list[tuple[EventEmitter, EventContract, str, Mapping[str, Any]]] = []
            for kind, item, specifications in normalized:
                emitter = item.emitter
                for specification in specifications:
                    event_type = specification.event_type
                    if not isinstance(event_type, str) or not event_type.strip():
                        return CommitResult(False, rejection_reason="invalid_event_type")
                    contract = self._contracts.get(event_type)
                    if contract is None:
                        return CommitResult(False, rejection_reason="unknown_event_type")
                    if emitter._source not in contract.allowed_sources:
                        return CommitResult(False, rejection_reason="emitter_not_authorized")
                    data = specification.data
                    if not isinstance(data, Mapping):
                        return CommitResult(False, rejection_reason="invalid_event_data")
                    try:
                        frozen_data = _freeze(data)
                        if contract.validator is not None:
                            validation = contract.validator(frozen_data)
                            if validation is False:
                                return CommitResult(False, rejection_reason="invalid_event_data")
                    except (TypeError, ValueError):
                        return CommitResult(False, rejection_reason="invalid_event_data")
                    prepared_events.append((emitter, contract, event_type, frozen_data))

            # Phase 6: construct every canonical event, replacement history, and
            # success result before publication. Sequence numbers are provisional.
            created: list[ExecutionEvent] = []
            first_sequence = len(self._events) + 1
            for offset, (emitter, contract, event_type, frozen_data) in enumerate(prepared_events):
                timestamp = self._clock()
                _validate_timestamp(timestamp)
                created.append(
                    ExecutionEvent(
                        run_id=self._run_id,
                        sequence=first_sequence + offset,
                        event_type=event_type,
                        source=emitter._source,
                        timestamp=timestamp,
                        contract_version=contract.version,
                        data=frozen_data,
                    )
                )

            committed_events = tuple(created)
            replacement_history = self._events + committed_events
            result = CommitResult(True, events=committed_events)

            # Retain old state references through lock release so finalizers
            # cannot run during the publication sequence.
            previous_states = tuple(
                item.state_cell._state
                for kind, item, _ in normalized
                if kind == "transition"
            )

            # Publication phase: plain reference assignments only.
            for kind, item, _ in normalized:
                if kind == "transition":
                    item.state_cell._state = item.new_state
            self._events = replacement_history
            if close_after:
                self._closed = True

        # Keep previous state objects alive until after the shared lock releases.
        del previous_states
        return result
