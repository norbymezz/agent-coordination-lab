"""Tests for the run ownership registry."""

from __future__ import annotations

import unittest

from coordinator.interaction.run_ownership import (
    DuplicateRunOwnershipError,
    RunOwnershipRegistry,
)


class RunOwnershipRegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = RunOwnershipRegistry()

    def test_register_and_resolve_owner(self):
        self.registry.register("run-1", "session-1")

        self.assertEqual(
            self.registry.resolve("run-1"),
            "session-1",
        )

    def test_resolve_unknown_run_returns_none(self):
        self.assertIsNone(self.registry.resolve("unknown"))

    def test_rejects_duplicate_registration(self):
        self.registry.register("run-1", "session-1")

        with self.assertRaises(DuplicateRunOwnershipError):
            self.registry.register("run-1", "session-2")

        self.assertEqual(
            self.registry.resolve("run-1"),
            "session-1",
        )

    def test_rejects_duplicate_registration_even_for_same_owner(self):
        self.registry.register("run-1", "session-1")

        with self.assertRaises(DuplicateRunOwnershipError):
            self.registry.register("run-1", "session-1")

    def test_rejects_empty_run_id(self):
        with self.assertRaises(ValueError):
            self.registry.register("", "session-1")

    def test_rejects_empty_owner_session_id(self):
        with self.assertRaises(ValueError):
            self.registry.register("run-1", "")

    def test_rejects_invalid_run_id_on_resolve(self):
        with self.assertRaises(ValueError):
            self.registry.resolve(" ")

    def test_rejects_non_string_identifiers(self):
        with self.assertRaises(ValueError):
            self.registry.register(123, "session-1")

        with self.assertRaises(ValueError):
            self.registry.register("run-1", None)


if __name__ == "__main__":
    unittest.main()
