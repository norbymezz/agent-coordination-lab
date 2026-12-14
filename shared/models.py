"""Shared message contracts exchanged between processes.

Keep this module limited to data structures. Agent-specific behavior
belongs inside each agent.
"""

from typing import TypedDict


class SlideContent(TypedDict):
    title: str
    summary: str
    key_points: list[str]


class AgentResult(TypedDict):
    status: str
    message: str
