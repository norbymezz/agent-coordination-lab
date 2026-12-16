
"""Lifecycle management for the local interaction HTTP server."""

from __future__ import annotations

import ipaddress
import os
import secrets
import threading
from functools import partial
from http.server import ThreadingHTTPServer
from typing import Callable

from coordinator.application import CoordinatorApplicationConfig
from coordinator.interaction.application import InteractionApplication
from coordinator.http_api.handler import InteractionRequestHandler


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8780


class _LifecycleHTTPServer(ThreadingHTTPServer):
    """HTTP server that signals when its serving loop becomes active."""

    def __init__(self, *args, loop_entered: threading.Event, **kwargs):
        self._loop_entered = loop_entered
        super().__init__(*args, **kwargs)

    def service_actions(self) -> None:
        self._loop_entered.set()
        super().service_actions()


def validate_loopback_host(host: str) -> None:
    """Reject addresses that would expose the service beyond loopback."""

    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ValueError(
            "HTTP host must be a loopback IP address."
        ) from exc

    if not address.is_loopback:
        raise ValueError(
            "HTTP host must be a loopback IP address."
        )


def create_auth_token() -> str:
    """Return the configured token or generate a cryptographically random one."""

    configured = os.environ.get("AGENT_COORDINATION_TOKEN")

    if configured is not None:
        if not configured.strip():
            raise ValueError(
                "AGENT_COORDINATION_TOKEN cannot be empty."
            )
        return configured

    return secrets.token_urlsafe(32)


class InteractionHTTPServer:
    """Own one InteractionApplication and one HTTP server instance."""

    def __init__(
        self,
        config: CoordinatorApplicationConfig,
        *,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        token: str | None = None,
        application_factory: Callable = InteractionApplication,
    ) -> None:
        validate_loopback_host(host)

        if isinstance(port, bool) or not isinstance(port, int):
            raise TypeError("port must be an integer.")

        if not 0 <= port <= 65535:
            raise ValueError("port must be between 0 and 65535.")

        if token is None:
            token = create_auth_token()

        if not isinstance(token, str) or not token.strip():
            raise ValueError("token must be a non-empty string.")

        self.token = token
        self.application = application_factory(config)

        self._close_lock = threading.Lock()
        self._closed = False
        self._close_complete = threading.Event()
        self._serve_started = False
        self._loop_entered = threading.Event()

        handler = partial(InteractionRequestHandler)

        try:
            self._server = _LifecycleHTTPServer(
                (host, port),
                handler,
                loop_entered=self._loop_entered,
            )
        except Exception:
            self.application.shutdown(wait=True)
            raise

        # Wait for active request handlers during server_close().
        self._server.daemon_threads = False
        self._server.block_on_close = True

        self._server.auth_token = self.token
        self._server.application = self.application

    @property
    def address(self) -> tuple[str, int]:
        """Return the actual bound host and port."""
        host, port = self._server.server_address[:2]
        return str(host), int(port)

    def serve_forever(self) -> None:
        """Run the HTTP request loop exactly once."""

        with self._close_lock:
            if self._closed:
                return

            if self._serve_started:
                raise RuntimeError(
                    "HTTP serving has already been started."
                )

            self._serve_started = True

        try:
            self._server.serve_forever(poll_interval=0.01)
        finally:
            # Also releases close() if serving exits unexpectedly.
            self._loop_entered.set()

    def close(self) -> None:
        """Stop HTTP serving and shut down the application exactly once."""

        with self._close_lock:
            if self._closed:
                close_owner = False
                serve_started = False
            else:
                self._closed = True
                close_owner = True
                serve_started = self._serve_started

        if not close_owner:
            self._close_complete.wait()
            return

        try:
            if serve_started:
                # Wait until serve_forever has entered its loop.
                self._loop_entered.wait()
                self._server.shutdown()

        finally:
            try:
                # Also waits for active request-handler threads.
                self._server.server_close()
            finally:
                try:
                    self.application.shutdown(wait=True)
                finally:
                    self._close_complete.set()
