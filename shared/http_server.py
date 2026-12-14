"""Small HTTP server helper for local agent-to-agent JSON communication."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable


JsonHandler = Callable[[dict[str, Any]], dict[str, Any]]


def run_json_server(
    host: str,
    port: int,
    routes: dict[str, JsonHandler],
    agent_name: str,
) -> None:
    """Serve health checks and JSON POST routes on a local HTTP endpoint."""

    class RequestHandler(BaseHTTPRequestHandler):
        def _send(self, status: int, payload: dict[str, Any]) -> None:
            encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self) -> None:  # noqa: N802 - required by BaseHTTPRequestHandler
            if self.path != "/health":
                self._send(404, {"status": "error", "message": "Unknown endpoint."})
                return
            self._send(200, {"status": "ok", "agent": agent_name})

        def do_POST(self) -> None:  # noqa: N802 - required by BaseHTTPRequestHandler
            handler = routes.get(self.path)
            if handler is None:
                self._send(404, {"status": "error", "message": "Unknown endpoint."})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 1_048_576:
                    raise ValueError("Request body must be between 1 byte and 1 MiB.")
                raw = self.rfile.read(length)
                payload = json.loads(raw.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("Request body must be a JSON object.")
                result = handler(payload)
                self._send(200, {"status": "success", "result": result})
            except (UnicodeError, json.JSONDecodeError, ValueError, OSError) as exc:
                self._send(400, {"status": "error", "message": str(exc)})
            except Exception as exc:
                self._send(500, {"status": "error", "message": f"{agent_name} failed: {exc}"})

        def log_message(self, format: str, *args: Any) -> None:
            print(f"[{agent_name}] {self.address_string()} - {format % args}")

    server = ThreadingHTTPServer((host, port), RequestHandler)
    print(f"{agent_name} listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(f"\n{agent_name} stopping.")
    finally:
        server.server_close()
