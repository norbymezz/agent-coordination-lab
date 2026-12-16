
"""Tests for in-memory session management."""

import unittest
from datetime import datetime, timezone

from coordinator.interaction.session_manager import (
    SessionManager,
    SessionNotFoundError,
)


class SessionManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.manager = SessionManager()

    def test_create_session_generates_unique_session(self) -> None:
        first = self.manager.create_session()
        second = self.manager.create_session()

        self.assertTrue(first.session_id)
        self.assertNotEqual(first.session_id, second.session_id)
        self.assertEqual(first.request_ids, [])
        self.assertIsNone(first.current_request_id)

    def test_get_session_returns_created_session(self) -> None:
        created = self.manager.create_session()

        retrieved = self.manager.get_session(created.session_id)

        self.assertIs(retrieved, created)

    def test_get_session_rejects_unknown_id(self) -> None:
        with self.assertRaises(SessionNotFoundError):
            self.manager.get_session("unknown-session")

    def test_get_session_rejects_invalid_id(self) -> None:
        for session_id in ("", "   ", None):
            with self.subTest(session_id=session_id):
                with self.assertRaises(ValueError):
                    self.manager.get_session(session_id)

    def test_touch_session_updates_last_activity(self) -> None:
        session = self.manager.create_session()
        previous_activity = session.last_activity_at

        updated = self.manager.touch_session(session.session_id)

        self.assertIs(updated, session)
        self.assertGreaterEqual(
            updated.last_activity_at,
            previous_activity,
        )
        self.assertIsNotNone(updated.last_activity_at.tzinfo)

    def test_register_request_adds_request_to_session(self) -> None:
        session = self.manager.create_session()

        updated = self.manager.register_request(
            session.session_id,
            "request-1",
        )

        self.assertEqual(updated.request_ids, ["request-1"])
        self.assertIsNone(updated.current_request_id)

    def test_register_request_rejects_duplicate(self) -> None:
        session = self.manager.create_session()
        self.manager.register_request(session.session_id, "request-1")

        with self.assertRaises(ValueError):
            self.manager.register_request(
                session.session_id,
                "request-1",
            )

    def test_register_request_rejects_invalid_id(self) -> None:
        session = self.manager.create_session()

        for request_id in ("", "   ", None):
            with self.subTest(request_id=request_id):
                with self.assertRaises(ValueError):
                    self.manager.register_request(
                        session.session_id,
                        request_id,
                    )

    def test_set_current_request_requires_registered_request(self) -> None:
        session = self.manager.create_session()

        with self.assertRaises(ValueError):
            self.manager.set_current_request(
                session.session_id,
                "request-1",
            )

    def test_set_current_request_accepts_registered_request(self) -> None:
        session = self.manager.create_session()
        self.manager.register_request(session.session_id, "request-1")

        updated = self.manager.set_current_request(
            session.session_id,
            "request-1",
        )

        self.assertEqual(updated.current_request_id, "request-1")

    def test_set_current_request_can_clear_current_request(self) -> None:
        session = self.manager.create_session()
        self.manager.register_request(session.session_id, "request-1")
        self.manager.set_current_request(
            session.session_id,
            "request-1",
        )

        updated = self.manager.set_current_request(
            session.session_id,
            None,
        )

        self.assertIsNone(updated.current_request_id)

    def test_set_current_request_rejects_invalid_id(self) -> None:
        session = self.manager.create_session()

        for request_id in ("", "   "):
            with self.subTest(request_id=request_id):
                with self.assertRaises(ValueError):
                    self.manager.set_current_request(
                        session.session_id,
                        request_id,
                    )


if __name__ == "__main__":
    unittest.main()
