"""Tests for the application composition root."""

from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from coordinator.application import (
    CoordinatorApplicationConfig,
    build_coordinator,
)


class CoordinatorApplicationConfigTests(unittest.TestCase):
    def test_normalizes_urls_and_accepts_defaults(self):
        config = CoordinatorApplicationConfig(
            content_agent_url=" http://localhost:8765/ ",
            powerpoint_agent_url="http://localhost:8766/",
            verification_agent_url="http://localhost:8767",
        )

        self.assertEqual(config.content_agent_url, "http://localhost:8765")
        self.assertEqual(config.powerpoint_agent_url, "http://localhost:8766")
        self.assertEqual(config.verification_agent_url, "http://localhost:8767")
        self.assertEqual(config.implementation_priority, 100)
        self.assertEqual(config.follow_up_duration_seconds, 5.0)
        self.assertEqual(config.max_workers, 4)

    def test_rejects_empty_agent_url(self):
        with self.assertRaises(ValueError):
            CoordinatorApplicationConfig(
                content_agent_url=" ",
                powerpoint_agent_url="http://localhost:8766",
                verification_agent_url="http://localhost:8767",
            )

    def test_rejects_invalid_runtime_settings(self):
        arguments = {
            "content_agent_url": "http://localhost:8765",
            "powerpoint_agent_url": "http://localhost:8766",
            "verification_agent_url": "http://localhost:8767",
        }

        with self.subTest("zero workers"):
            with self.assertRaises(ValueError):
                CoordinatorApplicationConfig(**arguments, max_workers=0)

        with self.subTest("boolean workers"):
            with self.assertRaises(ValueError):
                CoordinatorApplicationConfig(**arguments, max_workers=True)

        with self.subTest("non-positive follow-up"):
            with self.assertRaises(ValueError):
                CoordinatorApplicationConfig(
                    **arguments,
                    follow_up_duration_seconds=0,
                )

        with self.subTest("non-integer priority"):
            with self.assertRaises(TypeError):
                CoordinatorApplicationConfig(
                    **arguments,
                    implementation_priority=1.5,
                )


class BuildCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.config = CoordinatorApplicationConfig(
            content_agent_url="http://localhost:8765",
            powerpoint_agent_url="http://localhost:8766",
            verification_agent_url="http://localhost:8767",
            implementation_priority=23,
            follow_up_duration_seconds=8.0,
            max_workers=6,
        )

    def test_composes_dependencies_and_shares_http_adapter(self):
        adapter = object()
        policy_provider = object()
        consent_provider = Mock()
        consent_provider.request_consent = Mock()
        checkers = {"condition": object()}
        verification_provider = object()
        authorization_evaluator = object()
        condition_evaluator = object()
        verification_evaluator = object()
        implementation = object()
        registry = object()
        coordinator = object()

        with (
            patch(
                "coordinator.application.HttpAgentAdapter",
                return_value=adapter,
            ) as adapter_factory,
            patch(
                "coordinator.application.LocalPolicyProvider",
                return_value=policy_provider,
            ),
            patch(
                "coordinator.application.ConsoleConsentProvider",
                side_effect=AssertionError("Unexpected console provider creation"),
            ),
            patch(
                "coordinator.application.WindowsConditionCheckers",
            ) as checker_factory,
            patch(
                "coordinator.application.HttpVerificationProvider",
                return_value=verification_provider,
            ) as verification_provider_factory,
            patch(
                "coordinator.application.AuthorizationEvaluator",
                return_value=authorization_evaluator,
            ) as authorization_factory,
            patch(
                "coordinator.application.ConditionEvaluator",
                return_value=condition_evaluator,
            ) as condition_factory,
            patch(
                "coordinator.application.VerificationEvaluator",
                return_value=verification_evaluator,
            ) as verification_factory,
            patch(
                "coordinator.application.build_fixed_http_agent_workflow_definition",
                return_value=implementation,
            ) as implementation_factory,
            patch(
                "coordinator.application.Registry",
                return_value=registry,
            ) as registry_factory,
            patch(
                "coordinator.application.Coordinator",
                return_value=coordinator,
            ) as coordinator_factory,
        ):
            checker_factory.return_value.build.return_value = checkers

            result = build_coordinator(
                self.config,
                consent_provider=consent_provider,
            )

        self.assertIs(result, coordinator)
        adapter_factory.assert_called_once_with()

        verification_provider_factory.assert_called_once_with(
            self.config.verification_agent_url,
            adapter=adapter,
        )
        authorization_factory.assert_called_once_with(
            policy_provider,
            consent_provider,
        )
        condition_factory.assert_called_once_with(checkers)
        verification_factory.assert_called_once_with(verification_provider)

        implementation_factory.assert_called_once_with(
            priority=23,
            adapter=adapter,
        )
        registry_factory.assert_called_once_with((implementation,))

        coordinator_factory.assert_called_once_with(
            authorization_evaluator=authorization_evaluator,
            condition_evaluator=condition_evaluator,
            verification_evaluator=verification_evaluator,
            registry=registry,
            follow_up_duration_seconds=8.0,
            max_workers=6,
        )

    def test_rejects_wrong_configuration_type(self):
        with self.assertRaises(TypeError):
            build_coordinator(object())

    def test_composition_does_not_call_http_endpoints(self):
        with (
            patch(
                "coordinator.adapters.http.HttpAgentAdapter.get_json",
                side_effect=AssertionError("Unexpected HTTP GET"),
            ) as get_json,
            patch(
                "coordinator.adapters.http.HttpAgentAdapter.post_json",
                side_effect=AssertionError("Unexpected HTTP POST"),
            ) as post_json,
        ):
            coordinator = build_coordinator(self.config)
            try:
                get_json.assert_not_called()
                post_json.assert_not_called()
            finally:
                coordinator.shutdown()

    def test_rejects_invalid_consent_provider(self):
        with self.assertRaises(TypeError):
            build_coordinator(
                self.config,
                consent_provider=object(),
            )

    def test_none_uses_default_consent_provider(self):
        with patch(
            "coordinator.application.ConsoleConsentProvider"
        ) as provider_factory:
            provider = provider_factory.return_value

            with (
                patch(
                    "coordinator.application.AuthorizationEvaluator"
                ) as authorization_factory,
                patch(
                    "coordinator.application.Coordinator"
                ) as coordinator_factory,
            ):
                result = build_coordinator(
                    self.config,
                    consent_provider=None,
                )

        self.assertIs(result, coordinator_factory.return_value)
        authorization_factory.assert_called_once()
        self.assertIs(
            authorization_factory.call_args.args[1],
            provider,
        )

if __name__ == "__main__":
    unittest.main()
