"""Start the local application interaction HTTP server."""

from __future__ import annotations

import os

from coordinator.application import CoordinatorApplicationConfig
from coordinator.http_api.server import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    InteractionHTTPServer,
)


def main() -> None:
    filesystem_roots = tuple(
        value.strip()
        for value in os.environ.get("FILESYSTEM_ALLOWED_ROOTS", "").split(os.pathsep)
        if value.strip()
    )
    config = CoordinatorApplicationConfig(
        content_agent_url=os.environ.get(
            "CONTENT_AGENT_URL",
            "http://127.0.0.1:8765",
        ),
        powerpoint_agent_url=os.environ.get(
            "POWERPOINT_AGENT_URL",
            "http://127.0.0.1:8766",
        ),
        verification_agent_url=os.environ.get(
            "VERIFICATION_AGENT_URL",
            "http://127.0.0.1:8767",
        ),
        filesystem_allowed_roots=filesystem_roots,
    )

    host = os.environ.get("INTERACTION_HOST", DEFAULT_HOST)
    port = int(
        os.environ.get("INTERACTION_PORT", str(DEFAULT_PORT))
    )

    server = InteractionHTTPServer(
        config,
        host=host,
        port=port,
    )

    bound_host, bound_port = server.address

    print("Application Interaction HTTP Server")
    print(f"Listening on http://{bound_host}:{bound_port}")
    print(f"Bearer token: {server.token}")
    if filesystem_roots:
        print("Filesystem search roots:")
        for root in filesystem_roots:
            print(f"  - {root}")
    else:
        print("Filesystem search disabled: FILESYSTEM_ALLOWED_ROOTS is empty.")
    print("Press Ctrl+C to stop.")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping HTTP server.")
    finally:
        server.close()


if __name__ == "__main__":
    main()
