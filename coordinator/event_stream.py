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


@dataclass(frozen=True, slots=True)
class EventEmitter:
    """Immutable capability handle bound to one registered source identity."""

    _stream: EventStream
    _source: str
    _capability: object

    @property
    def source(self) -> str:
        return self._source

    def record(self, event_type: str, data: Mapping[str, Any]) -> EventAppendResult:
        return self._stream._append(self, event_type, data)


@dataclass(frozen=True)
class EventAppendResult:
    """Result of an event registration attempt."""

    accepted: bool
    event: ExecutionEvent | None = None
    reason: str | None = None


class EventEmitter:
    """Capability handle that binds event registration to one source identity."""

    __slots__ = ("_stream", "_source", "_capability")

    def __init__(self, stream: EventStream, source: str, capability: object) -> None:
        self._stream = stream
        self._source = source
        self._capability = capability

    @property
    def source(self) -> str:
        return self._source

    def record(self, event_type: str, data: Mapping[str, Any]) -> EventAppendResult:
        return self._stream._append(self, event_type, data)


class EventStream:
    """Thread-safe in-memory event stream for one execution.

    The Coordinator owns the stream and distributes EventEmitter handles to
    authorized components. The stream serializes registration and assigns the
    only authoritative sequence for the run. It does not persist events.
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
        self._events: list[ExecutionEvent] = []
        self._closed = False
        self._lock = Lock()
        self._capability = object()
        self._emitters: set[EventEmitter] = set()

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
            return tuple(self._events)

    def register_emitter(self, source: str) -> EventEmitter:
        """Create a source-bound handle; intended to be called by Coordinator."""
        _validate_non_empty(source, "source")
        with self._lock:
            if self._closed:
                raise RuntimeError("Cannot register an emitter on a closed event stream.")
            if not any(source in contract.allowed_sources for contract in self._contracts.values()):
                raise ValueError(f"Source is not authorized by any event contract: {source}.")
            emitter = EventEmitter(self, source, self._capability)
            self._emitters.add(emitter)
            return emitter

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
        """Stop accepting registrations while retaining the read-only history."""
        with self._lock:
            self._closed = True

    def _append(
        self,
        emitter: EventEmitter,
        event_type: str,
        data: Mapping[str, Any],
    ) -> EventAppendResult:
        with self._lock:
            if self._closed:
                return EventAppendResult(accepted=False, reason="stream_closed")
            if (
                not isinstance(emitter, EventEmitter)
                or emitter._stream is not self
                or emitter._capability is not self._capability
                or emitter not in self._emitters
            ):
                return EventAppendResult(accepted=False, reason="invalid_emitter")
            contract = self._contracts.get(event_type)
            if contract is None:
                return EventAppendResult(accepted=False, reason="unknown_event_type")
            if emitter._source not in contract.allowed_sources:
                return EventAppendResult(accepted=False, reason="emitter_not_authorized")
            if not isinstance(data, Mapping):
                return EventAppendResult(accepted=False, reason="invalid_event_data")

            try:
                frozen_data = _freeze(data)
                if contract.validator is not None:
                    validation = contract.validator(frozen_data)
                    if validation is False:
                        raise ValueError("Contract validation returned false.")
            except (TypeError, ValueError):
                return EventAppendResult(accepted=False, reason="invalid_event_data")

            # Prepare every fallible value before mutating the stream.
            timestamp = self._clock()
            _validate_timestamp(timestamp)
            event = ExecutionEvent(
                run_id=self._run_id,
                sequence=len(self._events) + 1,
                event_type=event_type,
                source=emitter._source,
                timestamp=timestamp,
                contract_version=contract.version,
                data=frozen_data,
            )
            self._events.append(event)
            return EventAppendResult(accepted=True, event=event)
