"""HTTP layer: thin routing around tools.execute and Store.reset."""

from __future__ import annotations

import json
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .errors import ToolError
from .schemas import tool_definitions
from .store import Store
from .tools import execute

MAX_BODY_BYTES = 1_000_000


class AlcoviaServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, store: Store):
        super().__init__(address, AlcoviaHandler)
        self.store = store


class AlcoviaHandler(BaseHTTPRequestHandler):
    server_version = "AlcoviaTools/1.0"

    # Quiet per-request console logging; errors are still printed by the handler.
    def log_message(self, format, *args):
        pass

    # -- helpers ---------------------------------------------------------
    def _route(self) -> str:
        path = urlsplit(self.path).path or "/"
        if len(path) > 1 and path.endswith("/"):
            path = path.rstrip("/")
        return path

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, status: int, code: str, message: str) -> None:
        self._send_json(status, {"ok": False, "error": {"code": code, "message": message}})

    def _read_body(self):
        """Return raw bytes, or None after an error response has been sent."""
        header = self.headers.get("Content-Length")
        try:
            length = int(header) if header is not None else 0
        except ValueError:
            length = -1
        if length < 0:
            self._send_json(200, ToolError("invalid_request", "Invalid Content-Length header.").to_response())
            return None
        if length > MAX_BODY_BYTES:
            self._send_json(200, ToolError("invalid_request", "Request body is too large.").to_response())
            return None
        return self.rfile.read(length) if length else b""

    # -- HTTP methods ----------------------------------------------------
    def do_GET(self):
        path = self._route()
        if path == "/tools":
            self._send_json(200, {"tools": tool_definitions()})
        elif path.startswith("/tools/"):
            self._send_error(405, "invalid_request", "Use POST /tools/<tool_name> to call a tool.")
        else:
            self._send_error(404, "not_found", "Unknown endpoint. Use GET /tools or POST /tools/<tool_name>.")

    def do_POST(self):
        path = self._route()
        if path == "/reset":
            if self._read_body() is None:
                return
            self.server.store.reset()
            self._send_json(200, {"ok": True, "data": {"reset": True}})
            return

        prefix = "/tools/"
        if path.startswith(prefix):
            tool_name = unquote(path[len(prefix):])
            if not tool_name or "/" in tool_name:
                self._send_error(404, "not_found", "Unknown tool. Call GET /tools for the list.")
                return
            raw = self._read_body()
            if raw is None:
                return
            try:
                body = json.loads(raw.decode("utf-8")) if raw else None
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(200, ToolError("invalid_request", "Request body must be valid JSON.").to_response())
                return
            try:
                response = execute(self.server.store, tool_name, body)
            except Exception:  # pragma: no cover - defensive last resort
                traceback.print_exc(file=sys.stderr)
                response = ToolError("invalid_request", "The request could not be processed.").to_response()
            self._send_json(200, response)
            return

        self._read_body()
        self._send_error(404, "not_found", "Unknown endpoint. Use POST /tools/<tool_name>.")

    def _method_not_allowed(self):
        self._send_error(405, "invalid_request", "Method not allowed. Use GET /tools or POST /tools/<tool_name>.")

    do_PUT = _method_not_allowed
    do_PATCH = _method_not_allowed
    do_DELETE = _method_not_allowed


def create_server(host: str, port: int, data_dir: Path, log_path: Path) -> AlcoviaServer:
    store = Store(data_dir=data_dir, log_path=log_path)
    return AlcoviaServer((host, port), store)
