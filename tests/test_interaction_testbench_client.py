"""Unit tests for the standalone interaction testbench HTTP client."""

import unittest

from interaction_testbench.client import InteractionApiClient


class InteractionApiClientTests(unittest.TestCase):
    def test_base_url_is_normalized(self) -> None:
        client = InteractionApiClient(
            "http://127.0.0.1:8780/",
            "test-token",
        )
        self.assertEqual(client.base_url, "http://127.0.0.1:8780")

    def test_path_segments_are_url_encoded(self) -> None:
        self.assertEqual(
            InteractionApiClient.segment("folder/name with spaces"),
            "folder%2Fname%20with%20spaces",
        )

    def test_base_url_requires_http_scheme_and_host(self) -> None:
        for value in ("127.0.0.1:8780", "ftp://127.0.0.1", ""):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    InteractionApiClient(value, "test-token")

    def test_base_url_rejects_query_and_fragment(self) -> None:
        for value in (
            "http://127.0.0.1:8780?token=x",
            "http://127.0.0.1:8780#section",
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    InteractionApiClient(value, "test-token")

    def test_token_is_required(self) -> None:
        with self.assertRaises(ValueError):
            InteractionApiClient("http://127.0.0.1:8780", " ")


if __name__ == "__main__":
    unittest.main()
