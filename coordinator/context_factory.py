"""Factory for per-execution contexts."""

from __future__ import annotations

from coordinator.application import CoordinatorApplicationConfig
from coordinator.execution_context import (
    ExecutionContext,
    build_execution_context,
)
from coordinator.runtime_context import (
    RuntimeContext,
    build_runtime_context,
)


class ContextFactory:
    """Build execution and runtime contexts from application configuration."""

    def __init__(self, config: CoordinatorApplicationConfig) -> None:
        if not isinstance(config, CoordinatorApplicationConfig):
            raise TypeError("config must be a CoordinatorApplicationConfig.")

        self._config = config

    def build_execution_context(self) -> ExecutionContext:
        """Build a new execution context with an empty environment."""
        return build_execution_context(environment={})

    def build_runtime_context(self) -> RuntimeContext:
        """Build a new runtime context with an empty environment."""
        return build_runtime_context(
            {},
            {
                "fixed_http_agent_workflow": {
                    "content_agent_url": self._config.content_agent_url,
                    "powerpoint_agent_url": self._config.powerpoint_agent_url,
                }
            },
        )
