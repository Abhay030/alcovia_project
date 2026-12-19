"""escalate_to_coach and log_feedback: routing, ids, validation and action log."""

import json

import pytest

from conftest import ROOT

SAMPLES = {
    item["tool"]: item for item in json.loads((ROOT / "data" / "sample_calls.json").read_text(encoding="utf-8"))
}


def read_log(store):
    if not store.log_path.exists():
        return []
    return [json.loads(line) for line in store.log_path.read_text(encoding="utf-8").splitlines() if line.strip()]


def escalate(call, caller_id, role, student_id, reason="mentor_change", summary="Please call the family."):
    return call(
        "escalate_to_coach",
        caller_id,
        role,
        {"student_id": student_id, "reason": reason, "summary": summary},
    )


def feedback(call, caller_id, role, student_id, text="The workshop was too fast."):
    return call("log_feedback", caller_id, role, {"student_id": student_id, "text": text})


# ---------------------------------------------------------------------------
# Sample calls and id sequences
# ---------------------------------------------------------------------------

def test_escalate_sample_matches_exactly_and_is_logged(store, call):
    sample = SAMPLES["escalate_to_coach"]
    response = call(
        "escalate_to_coach", sample["request"]["caller_id"], sample["request"]["role"], sample["request"]["args"]
    )
    assert response == sample["response"]
    log = read_log(store)
    assert len(log) == 1
    assert log[0]["tool"] == "escalate_to_coach"
    assert log[0]["caller_id"] == "P009" and log[0]["role"] == "parent"
    assert log[0]["args"] == sample["request"]["args"]
    assert log[0]["result"] == sample["response"]["data"]


def test_log_feedback_sample_matches_exactly_and_is_logged(store, call):
    sample = SAMPLES["log_feedback"]
    response = call("log_feedback", sample["request"]["caller_id"], sample["request"]["role"], sample["request"]["args"])
    assert response == sample["response"]
    log = read_log(store)
    assert len(log) == 1
    assert log[0]["tool"] == "log_feedback"
    assert log[0]["result"] == sample["response"]["data"]


def test_task_and_feedback_ids_are_unique_and_independent(store, call):
    t1 = escalate(call, "P009", "parent", "ST009")
    t2 = escalate(call, "P010", "parent", "ST010")
    f1 = feedback(call, "ST010", "teen", "ST010")
    f2 = feedback(call, "P009", "parent", "ST009")
    t3 = escalate(call, "C02", "coach", "ST009")
    assert t1["data"]["task"]["task_id"] == "T-0001"
    assert t2["data"]["task"]["task_id"] == "T-0002"
    assert t3["data"]["task"]["task_id"] == "T-0003"
    assert f1["data"]["feedback"]["feedback_id"] == "FB-0001"
    assert f2["data"]["feedback"]["feedback_id"] == "FB-0002"
    ids = [
        t1["data"]["task"]["task_id"],
        t2["data"]["task"]["task_id"],
        t3["data"]["task"]["task_id"],
        f1["data"]["feedback"]["feedback_id"],
        f2["data"]["feedback"]["feedback_id"],
    ]
    assert len(ids) == len(set(ids))
    assert t2["data"]["task"]["coach_id"] == "C03"
    assert len(read_log(store)) == 5


def test_escalation_routes_to_each_childs_own_coach(call):
    # P004 has two children with different coaches: ST005 -> C01, ST006 -> C02.
    first = escalate(call, "P004", "parent", "ST005")
    second = escalate(call, "P004", "parent", "ST006")
    assert first["data"]["task"] == {
        "task_id": "T-0001",
        "student_id": "ST005",
        "coach_id": "C01",
        "reason": "mentor_change",
    }
    assert second["data"]["task"] == {
        "task_id": "T-0002",
        "student_id": "ST006",
        "coach_id": "C02",
        "reason": "mentor_change",
    }


@pytest.mark.parametrize(
    "caller_id,role,student_id,expected_coach",
    [
        ("ST009", "teen", "ST009", "C02"),
        ("P011", "parent", "ST011", "C02"),
        ("C03", "coach", "ST010", "C03"),
        ("P015", "parent", "ST015", "C03"),
    ],
)
def test_linked_callers_can_escalate_for_students_including_new_ones(
    call, caller_id, role, student_id, expected_coach
):
    response = escalate(call, caller_id, role, student_id)
    assert response["ok"] is True, response
    assert response["data"]["task"]["coach_id"] == expected_coach
    assert response["data"]["task"]["student_id"] == student_id


@pytest.mark.parametrize(
    "caller_id,role,student_id",
    [
        ("P010", "parent", "ST010"),
        ("ST010", "teen", "ST010"),
        ("C03", "coach", "ST010"),
        ("P004", "parent", "ST006"),
    ],
)
def test_linked_callers_can_log_feedback(call, caller_id, role, student_id):
    response = feedback(call, caller_id, role, student_id)
    assert response["ok"] is True, response
    assert response["data"]["feedback"]["student_id"] == student_id


def test_paused_student_can_still_be_escalated_and_given_feedback(call):
    assert escalate(call, "P013", "parent", "ST013")["ok"] is True
    assert feedback(call, "P013", "parent", "ST013")["ok"] is True


# ---------------------------------------------------------------------------
# Authorization
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "caller_id,role,student_id",
    [
        ("P001", "parent", "ST002"),
        ("P009", "parent", "ST008"),
        ("P013", "parent", "ST014"),
        ("ST009", "teen", "ST008"),
        ("C01", "coach", "ST009"),
        ("C02", "coach", "ST015"),
        ("C03", "coach", "ST014"),
    ],
)
def test_unlinked_callers_cannot_escalate_or_log_feedback(store, call, caller_id, role, student_id):
    assert escalate(call, caller_id, role, student_id)["error"]["code"] == "forbidden"
    assert feedback(call, caller_id, role, student_id)["error"]["code"] == "forbidden"
    assert read_log(store) == []


def test_refused_actions_do_not_consume_ids_or_write_the_log(store, call):
    assert escalate(call, "P001", "parent", "ST002")["ok"] is False
    assert feedback(call, "ST001", "teen", "ST002")["ok"] is False
    first_task = escalate(call, "P001", "parent", "ST001")
    first_feedback = feedback(call, "P001", "parent", "ST001")
    assert first_task["data"]["task"]["task_id"] == "T-0001"
    assert first_feedback["data"]["feedback"]["feedback_id"] == "FB-0001"
    assert [entry["tool"] for entry in read_log(store)] == ["escalate_to_coach", "log_feedback"]


# ---------------------------------------------------------------------------
# Argument validation
# ---------------------------------------------------------------------------

def test_invalid_escalation_arguments(store, call):
    assert call("escalate_to_coach", "P009", "parent", {})["error"]["code"] == "invalid_request"
    unknown = call("escalate_to_coach", "P009", "parent", {"student_id": "ST999", "reason": "x", "summary": "y"})
    assert unknown["error"]["code"] == "not_found"
    for args in (
        {"student_id": "ST009", "summary": "y"},
        {"student_id": "ST009", "reason": "mentor_change"},
        {"student_id": "ST009", "reason": "", "summary": "y"},
        {"student_id": "ST009", "reason": "   ", "summary": "y"},
        {"student_id": "ST009", "reason": "x", "summary": ""},
        {"student_id": "ST009", "reason": "x", "summary": "  "},
        {"student_id": "ST009", "reason": 5, "summary": "y"},
        {"student_id": "ST009", "reason": "x", "summary": ["y"]},
        {"student_id": "ST009", "reason": "x" * 201, "summary": "y"},
        {"student_id": "ST009", "reason": "x", "summary": "y" * 4001},
    ):
        response = call("escalate_to_coach", "P009", "parent", args)
        assert response["ok"] is False, args
        assert response["error"]["code"] == "invalid_request", args
    assert read_log(store) == []


def test_invalid_feedback_arguments(store, call):
    assert call("log_feedback", "ST010", "teen", {})["error"]["code"] == "invalid_request"
    unknown = call("log_feedback", "ST010", "teen", {"student_id": "ST999", "text": "hi"})
    assert unknown["error"]["code"] == "not_found"
    for text in ("", "   ", None, 7, ["hi"], "x" * 4001):
        response = call("log_feedback", "ST010", "teen", {"student_id": "ST010", "text": text})
        assert response["ok"] is False, text
        assert response["error"]["code"] == "invalid_request", text
    assert read_log(store) == []


def test_reason_is_trimmed_and_original_arguments_are_logged(store, call):
    summary = "Parent asked to change mentor: timings clash with football - prefers 6 PM."
    response = escalate(call, "P009", "parent", "ST009", reason="  mentor_change  ", summary=f"  {summary}  ")
    assert response["ok"] is True
    assert response["data"]["task"]["reason"] == "mentor_change"
    entry = read_log(store)[0]
    assert entry["args"]["reason"] == "  mentor_change  "
    assert entry["args"]["summary"] == f"  {summary}  "


# ---------------------------------------------------------------------------
# Action log format
# ---------------------------------------------------------------------------

def test_log_records_each_success_once_with_expected_fields(store, call):
    call(
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
    )
    call(
        "escalate_to_coach",
        "P009",
        "parent",
        {"student_id": "ST009", "reason": "mentor_change", "summary": "Please call."},
    )
    # A failed call must not appear in the log.
    call("escalate_to_coach", "P001", "parent", {"student_id": "ST002", "reason": "x", "summary": "y"})
    call("log_feedback", "ST010", "teen", {"student_id": "ST010", "text": "Too fast."})

    raw = store.log_path.read_text(encoding="utf-8")
    assert raw.endswith("\n")
    lines = [json.loads(line) for line in raw.splitlines() if line.strip()]
    assert [line["tool"] for line in lines] == ["reschedule_session", "escalate_to_coach", "log_feedback"]
    for line in lines:
        assert set(line) == {"timestamp", "tool", "caller_id", "role", "args", "result"}
        assert line["timestamp"] == "2026-12-21T10:00:00+05:30"
    assert lines[0]["caller_id"] == "P014" and lines[0]["role"] == "parent"
    assert lines[2]["caller_id"] == "ST010" and lines[2]["role"] == "teen"
    assert "phone" not in raw and "+91-" not in raw
