"""Shared fixtures: in-process tool calls and a real HTTP server on a free port."""

from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alcovia.server import AlcoviaServer  # noqa: E402
from alcovia.store import Store  # noqa: E402
from alcovia.tools import execute  # noqa: E402


@pytest.fixture
def store(tmp_path):
    """A fresh store per test; its action log lives in tmp so the repo stays clean."""
    return Store(data_dir=ROOT / "data", log_path=tmp_path / "actions_log.jsonl")


@pytest.fixture
def call(store):
    """call(tool, caller_id, role, args) -> response envelope, in-process."""

    def _call(tool, caller_id, role, args=None):
        return execute(store, tool, {"caller_id": caller_id, "role": role, "args": args or {}})

    return _call


class HttpClient:
    def __init__(self, base: str):
        self.base = base

    def request(self, method: str, path: str, body=None, raw=None):
        if raw is not None:
            data = raw if isinstance(raw, bytes) else raw.encode("utf-8")
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
        else:
            data = None
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def get(self, path: str):
        return self.request("GET", path)

    def post(self, path: str, body):
        return self.request("POST", path, body=body)


@pytest.fixture
def http(store):
    """Real HTTP server bound to 127.0.0.1 on an ephemeral port, sharing `store`."""
    server = AlcoviaServer(("127.0.0.1", 0), store)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield HttpClient(f"http://127.0.0.1:{server.server_address[1]}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
