"""POST /reset: restores data, clears the action log, quotas and id counters."""

import json

from conftest import ROOT

SAMPLES = {
    item["tool"]: item for item in json.loads((ROOT / "data" / "sample_calls.json").read_text(encoding="utf-8"))
}


def read_log(store):
    if not store.log_path.exists():
        return []
    return [json.loads(line) for line in store.log_path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_reset_restores_a_rescheduled_session_and_clears_the_log(store, call):
    sample = SAMPLES["reschedule_session"]
    assert call("reschedule_session", "P014", "parent", sample["request"]["args"])["ok"] is True
    assert call(
        "escalate_to_coach", "P009", "parent", {"student_id": "ST009", "reason": "x", "summary": "y"}
    )["ok"] is True
    assert len(read_log(store)) == 2

    store.reset()

    assert store.log_path.exists() and store.log_path.read_text(encoding="utf-8") == ""
    sessions = call("list_sessions", "P014", "parent", {"student_id": "ST014", "status": "upcoming"})
    s005 = next(s for s in sessions["data"]["sessions"] if s["session_id"] == "S005")
    assert s005["start"] == "2026-12-29T16:30:00+05:30"
    # Ids start again from 1 after a reset.
    task = call("escalate_to_coach", "P009", "parent", {"student_id": "ST009", "reason": "x", "summary": "y"})
    feedback = call("log_feedback", "ST010", "teen", {"student_id": "ST010", "text": "hello"})
    assert task["data"]["task"]["task_id"] == "T-0001"
    assert feedback["data"]["feedback"]["feedback_id"] == "FB-0001"
    assert len(read_log(store)) == 2


def test_reset_clears_the_monthly_reschedule_quota(store, call):
    for new_time in (
        "2026-12-22T19:00:00+05:30",
        "2026-12-22T19:30:00+05:30",
        "2026-12-22T20:00:00+05:30",
    ):
        response = call("reschedule_session", "P001", "parent", {"session_id": "S001", "new_datetime": new_time})
        assert response["ok"] is True
    exhausted = call(
        "reschedule_session", "P001", "parent", {"session_id": "S001", "new_datetime": "2026-12-22T20:30:00+05:30"}
    )
    assert exhausted["ok"] is False

    store.reset()

    sessions = call("list_sessions", "P001", "parent", {"student_id": "ST001", "status": "upcoming"})
    s001 = next(s for s in sessions["data"]["sessions"] if s["session_id"] == "S001")
    assert s001["start"] == "2026-12-22T18:00:00+05:30"
    allowed_again = call(
        "reschedule_session", "P001", "parent", {"session_id": "S001", "new_datetime": "2026-12-22T20:30:00+05:30"}
    )
    assert allowed_again["ok"] is True, allowed_again
    assert len(read_log(store)) == 1


def test_reset_is_available_over_http_and_affects_later_calls(http, store):
    status, body = http.post(
        "/tools/reschedule_session",
        {"caller_id": "P014", "role": "parent", "args": SAMPLES["reschedule_session"]["request"]["args"]},
    )
    assert status == 200 and body["ok"] is True

    status, body = http.post("/reset", {})
    assert status == 200
    assert body == {"ok": True, "data": {"reset": True}}
    assert store.log_path.read_text(encoding="utf-8") == ""

    status, body = http.post(
        "/tools/list_sessions",
        {"caller_id": "P014", "role": "parent", "args": {"student_id": "ST014", "status": "upcoming"}},
    )
    assert status == 200
    s005 = next(s for s in body["data"]["sessions"] if s["session_id"] == "S005")
    assert s005["start"] == "2026-12-29T16:30:00+05:30"


def test_reset_without_a_body_is_accepted(http):
    status, body = http.request("POST", "/reset", raw=b"")
    assert status == 200 and body["ok"] is True
    status, body = http.request("POST", "/reset", raw=b"")
    assert status == 200 and body["ok"] is True
