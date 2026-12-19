"""Start the service as a real process with its documented command and call it."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import urllib.request

import pytest

from conftest import ROOT


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _post(base: str, path: str, body: dict) -> dict:
    request = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def _get(base: str, path: str) -> dict:
    with urllib.request.urlopen(base + path, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def test_python_app_py_starts_the_service_and_serves_tools(tmp_path):
    port = _free_port()
    env = os.environ.copy()
    env["PORT"] = str(port)
    env["ACTIONS_LOG_PATH"] = str(tmp_path / "actions_log.jsonl")
    process = subprocess.Popen(
        [sys.executable, "app.py"],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        line = process.stdout.readline().strip()
        if not line:
            pytest.fail(f"server exited before listening: {process.stderr.read()}")
        assert line == f"Alcovia tools listening on http://127.0.0.1:{port}", line
        base = f"http://127.0.0.1:{port}"

        tools = _get(base, "/tools")["tools"]
        assert len(tools) == 8
        assert "reschedule_session" in [tool["name"] for tool in tools]

        response = _post(
            base,
            "/tools/list_sessions",
            {"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001", "status": "upcoming"}},
        )
        assert response["ok"] is True
        assert [s["session_id"] for s in response["data"]["sessions"]] == ["S001", "S016"]

        escalated = _post(
            base,
            "/tools/escalate_to_coach",
            {"caller_id": "P009", "role": "parent", "args": {"student_id": "ST009", "reason": "mentor_change", "summary": "Call us."}},
        )
        assert escalated["data"]["task"]["task_id"] == "T-0001"
        log_file = tmp_path / "actions_log.jsonl"
        assert log_file.exists()
        assert len(log_file.read_text(encoding="utf-8").splitlines()) == 1

        reset = _post(base, "/reset", {})
        assert reset["ok"] is True
        assert log_file.read_text(encoding="utf-8") == ""
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        process.stdout.close()
        process.stderr.close()
