"""reschedule_session: authorization, policy limits, conflicts and visibility."""

import json
from datetime import datetime

import pytest

from conftest import ROOT

SAMPLES = {
    item["tool"]: item for item in json.loads((ROOT / "data" / "sample_calls.json").read_text(encoding="utf-8"))
}


def resched(call, caller_id, role, session_id, new_datetime):
    return call(
        "reschedule_session",
        caller_id,
        role,
        {"session_id": session_id, "new_datetime": new_datetime},
    )


def read_log(store):
    if not store.log_path.exists():
        return []
    return [json.loads(line) for line in store.log_path.read_text(encoding="utf-8").splitlines() if line.strip()]


def upcoming(call, caller_id, role, student_id):
    response = call("list_sessions", caller_id, role, {"student_id": student_id, "status": "upcoming"})
    assert response["ok"] is True, response
    return {s["session_id"]: s for s in response["data"]["sessions"]}


def assert_refused(response, code="invalid_request"):
    assert response["ok"] is False, response
    assert response["error"]["code"] == code, response


# ---------------------------------------------------------------------------
# Happy path and visibility
# ---------------------------------------------------------------------------

def test_sample_call_matches_exactly_and_new_time_is_visible_later(store, call):
    sample = SAMPLES["reschedule_session"]
    response = call(
        "reschedule_session", sample["request"]["caller_id"], sample["request"]["role"], sample["request"]["args"]
    )
    assert response == sample["response"]

    sessions = upcoming(call, "P014", "parent", "ST014")
    assert [s["session_id"] for s in sessions.values()] == ["S067", "S005"]
    assert sessions["S005"]["start"] == "2026-12-28T17:30:00+05:30"
    # The old 29 December slot is gone everywhere, not just in the upcoming list.
    everything = call("list_sessions", "P014", "parent", {"student_id": "ST014"})["data"]["sessions"]
    assert [s["start"] for s in everything if s["session_id"] == "S005"] == ["2026-12-28T17:30:00+05:30"]

    log = read_log(store)
    assert len(log) == 1
    entry = log[0]
    assert entry["tool"] == "reschedule_session"
    assert entry["caller_id"] == "P014" and entry["role"] == "parent"
    assert entry["args"] == {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"}
    assert entry["result"] == response["data"]
    assert entry["timestamp"] == "2026-12-21T10:00:00+05:30"


@pytest.mark.parametrize(
    "caller_id,role",
    [("P014", "parent"), ("ST014", "teen"), ("C02", "coach")],
)
def test_linked_parent_student_and_coach_may_reschedule(call, caller_id, role):
    response = resched(call, caller_id, role, "S005", "2026-12-28T17:30:00+05:30")
    assert response["ok"] is True
    assert response["data"]["session"]["start"] == "2026-12-28T17:30:00+05:30"


def test_lowercase_session_id_is_accepted(call):
    response = resched(call, "P014", "parent", "s005", "2026-12-28T17:30:00+05:30")
    assert response["ok"] is True
    assert response["data"]["session"]["session_id"] == "S005"


def test_utc_new_datetime_is_converted_to_programme_time(call):
    response = resched(call, "P014", "parent", "S005", "2026-12-28T12:00:00Z")
    assert response["ok"] is True
    assert response["data"]["session"]["start"] == "2026-12-28T17:30:00+05:30"
    assert response["data"]["session"]["summary"] is None
    assert response["data"]["session"]["status"] == "scheduled"
    assert set(response["data"]["session"]) == {
        "session_id", "student_id", "type", "mentor_name", "start", "duration_min", "status", "summary"
    }


# ---------------------------------------------------------------------------
# Authorization and existence
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "caller_id,role",
    [
        ("P001", "parent"),
        ("P004", "parent"),
        ("P013", "parent"),
        ("ST001", "teen"),
        ("ST013", "teen"),
        ("C01", "coach"),
        ("C03", "coach"),
    ],
)
def test_unlinked_callers_are_forbidden_and_change_nothing(store, call, caller_id, role):
    response = resched(call, caller_id, role, "S005", "2026-12-28T17:30:00+05:30")
    assert_refused(response, "forbidden")
    assert "ST014" not in response["error"]["message"]
    assert upcoming(call, "P014", "parent", "ST014")["S005"]["start"] == "2026-12-29T16:30:00+05:30"
    assert read_log(store) == []


def test_parent_of_two_children_can_move_each_childs_session(store, call):
    assert resched(call, "P004", "parent", "S002", "2026-12-27T16:00:00+05:30")["ok"] is True
    assert resched(call, "P004", "parent", "S003", "2026-12-27T17:00:00+05:30")["ok"] is True
    # A session belonging to a child of another parent is still off limits.
    assert_refused(resched(call, "P004", "parent", "S005", "2026-12-28T17:30:00+05:30"), "forbidden")


def test_unknown_session_is_not_found_and_missing_id_is_invalid(call):
    assert_refused(resched(call, "P014", "parent", "S999", "2026-12-28T17:30:00+05:30"), "not_found")
    for bad in (None, "", "   ", 5):
        response = resched(call, "P014", "parent", bad, "2026-12-28T17:30:00+05:30")
        assert_refused(response, "invalid_request")


# ---------------------------------------------------------------------------
# Only upcoming scheduled sessions can move
# ---------------------------------------------------------------------------

SESSION_STUDENT = {
    "S008": "ST010",
    "S009": "ST004",
    "S006": "ST002",
    "S010": "ST003",
    "S015": "ST001",
}


@pytest.mark.parametrize(
    "caller_id,role,session_id,new_datetime",
    [
        ("P010", "parent", "S008", "2027-01-04T17:00:00+05:30"),  # completed
        ("P005", "parent", "S009", "2027-01-04T17:00:00+05:30"),  # cancelled
        ("P002", "parent", "S006", "2026-12-26T17:00:00+05:30"),  # stale: past, note says it happened
        ("C02", "coach", "S010", "2027-01-04T17:00:00+05:30"),  # completed
        ("ST001", "teen", "S015", "2027-01-04T17:00:00+05:30"),  # completed
    ],
)
def test_completed_cancelled_and_past_sessions_cannot_be_rescheduled(
    store, call, caller_id, role, session_id, new_datetime
):
    student_id = SESSION_STUDENT[session_id]
    before = call("list_sessions", caller_id, role, {"student_id": student_id})["data"]["sessions"]
    before_one = next(s for s in before if s["session_id"] == session_id)

    response = resched(call, caller_id, role, session_id, new_datetime)
    assert_refused(response)

    after = call("list_sessions", caller_id, role, {"student_id": student_id})["data"]["sessions"]
    assert next(s for s in after if s["session_id"] == session_id) == before_one
    assert read_log(store) == []


# ---------------------------------------------------------------------------
# Notice policy: 12 hours (FAQ F017, not the stale 24 hours in F002)
# ---------------------------------------------------------------------------

def test_session_starting_in_ninety_minutes_cannot_be_rescheduled(store, call):
    # S007 starts 2026-12-21T11:30+05:30; now is 10:00+05:30.
    response = resched(call, "P008", "parent", "S007", "2026-12-26T17:00:00+05:30")
    assert_refused(response)
    assert "12 hours" in response["error"]["message"]
    assert upcoming(call, "P008", "parent", "ST007")["S007"]["start"] == "2026-12-21T11:30:00+05:30"
    assert read_log(store) == []


def test_exactly_twelve_hours_notice_is_allowed(store, call):
    # Move the clock so S001 (2026-12-22T18:00) is exactly 12 hours away.
    store.dataset.now = datetime.fromisoformat("2026-12-22T06:00:00+05:30")
    response = resched(call, "P001", "parent", "S001", "2026-12-23T18:00:00+05:30")
    assert response["ok"] is True, response


def test_one_second_short_of_twelve_hours_is_refused(store, call):
    store.dataset.now = datetime.fromisoformat("2026-12-22T06:00:01+05:30")
    response = resched(call, "P001", "parent", "S001", "2026-12-23T18:00:00+05:30")
    assert_refused(response)
    assert "12 hours" in response["error"]["message"]


# ---------------------------------------------------------------------------
# Datetime argument validation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("new_datetime", [None, "", "   ", 123, ["2026-12-28T17:30:00+05:30"]])
def test_missing_or_non_string_new_datetime_is_invalid_request(store, call, new_datetime):
    response = resched(call, "P014", "parent", "S005", new_datetime)
    assert_refused(response, "invalid_request")
    assert read_log(store) == []


@pytest.mark.parametrize(
    "ambiguous",
    [
        "2026-12-28",  # date with no time
        "2026-12-28T17:30:00",  # no timezone
        "next Thursday at 5pm",
        "not-a-date",
        "2026-12-28T25:00:00+05:30",
    ],
)
def test_ambiguous_datetime_asks_for_clarification(store, call, ambiguous):
    response = resched(call, "P014", "parent", "S005", ambiguous)
    assert_refused(response, "needs_clarification")
    assert "ISO 8601" in response["error"]["message"]
    assert "Ask the user" in response["error"]["message"]
    assert upcoming(call, "P014", "parent", "ST014")["S005"]["start"] == "2026-12-29T16:30:00+05:30"
    assert read_log(store) == []


@pytest.mark.parametrize(
    "new_datetime,message_fragment",
    [
        ("2026-12-20T17:30:00+05:30", "future"),
        ("2026-12-21T09:59:59+05:30", "future"),
        ("2026-12-21T10:00:00+05:30", "future"),  # exactly now
        ("2026-12-29T16:30:00+05:30", "already scheduled"),  # unchanged time
    ],
)
def test_past_now_and_unchanged_times_are_refused(store, call, new_datetime, message_fragment):
    response = resched(call, "P014", "parent", "S005", new_datetime)
    assert_refused(response)
    assert message_fragment in response["error"]["message"]
    assert read_log(store) == []


# ---------------------------------------------------------------------------
# Winter break: 30 December to 3 January inclusive (FAQ F016)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "new_datetime",
    [
        "2026-12-30T00:00:00+05:30",
        "2026-12-30T17:00:00+05:30",
        "2026-12-31T23:59:59+05:30",
        "2027-01-01T10:00:00+05:30",
        "2027-01-02T10:00:00+05:30",
        "2027-01-03T10:00:00+05:30",
        "2027-01-03T23:59:00+05:30",
        "2027-01-03T18:00:00Z",  # 23:30 IST on 3 January: still inside the break
    ],
)
def test_winter_break_dates_are_refused(store, call, new_datetime):
    response = resched(call, "P001", "parent", "S001", new_datetime)
    assert_refused(response)
    assert "winter break" in response["error"]["message"]
    assert upcoming(call, "P001", "parent", "ST001")["S001"]["start"] == "2026-12-22T18:00:00+05:30"
    assert read_log(store) == []


@pytest.mark.parametrize(
    "new_datetime",
    [
        "2026-12-29T17:00:00+05:30",  # day before the break
        "2027-01-04T17:00:00+05:30",  # day after the break
        "2027-01-03T19:00:00Z",  # 00:30 IST on 4 January: outside the break locally
    ],
)
def test_dates_just_outside_the_winter_break_are_allowed(call, new_datetime):
    response = resched(call, "P001", "parent", "S001", new_datetime)
    assert response["ok"] is True, response


def test_existing_break_session_can_be_moved_out_of_the_break(call):
    # S068 for ST015 is already scheduled on 3 January; moving it out is allowed.
    response = resched(call, "P015", "parent", "S068", "2027-01-04T18:30:00+05:30")
    assert response["ok"] is True
    assert response["data"]["session"]["start"] == "2027-01-04T18:30:00+05:30"


# ---------------------------------------------------------------------------
# Double-booking: student and mentor
# ---------------------------------------------------------------------------

def test_cannot_overlap_another_session_of_the_same_student(store, call):
    # S001 -> the exact slot of S016 (also ST001).
    response = resched(call, "P001", "parent", "S001", "2027-01-05T17:30:00+05:30")
    assert_refused(response)
    assert "student" in response["error"]["message"]
    assert "mentor" not in response["error"]["message"]
    assert read_log(store) == []


def test_partial_overlap_with_students_other_session_is_refused(call):
    # S067 (ST014) is 2026-12-26T18:00-18:45; start S005 at 18:15.
    response = resched(call, "P014", "parent", "S005", "2026-12-26T18:15:00+05:30")
    assert_refused(response)
    assert "student" in response["error"]["message"]


def test_cannot_overlap_another_session_of_the_same_mentor(store, call):
    # S001 and S002 share mentor M01; S002 is 2026-12-26T16:00-16:45.
    response = resched(call, "P001", "parent", "S001", "2026-12-26T16:00:00+05:30")
    assert_refused(response)
    assert "mentor" in response["error"]["message"]
    assert read_log(store) == []


def test_partial_overlap_with_mentors_other_session_is_refused(call):
    response = resched(call, "P001", "parent", "S001", "2026-12-26T16:30:00+05:30")
    assert_refused(response)
    assert "mentor" in response["error"]["message"]


def test_back_to_back_with_another_session_is_allowed(call):
    # S002 (same mentor) starts 16:00; a 15:15-16:00 session does not overlap.
    response = resched(call, "P001", "parent", "S001", "2026-12-26T15:15:00+05:30")
    assert response["ok"] is True, response
    assert response["data"]["session"]["start"] == "2026-12-26T15:15:00+05:30"


def test_cancelled_session_does_not_block_a_new_booking(call):
    # S009 (ST004, 2026-12-23T18:00, M05) is cancelled; M02 is free from 17:45.
    response = resched(call, "P005", "parent", "S028", "2026-12-23T18:00:00+05:30")
    assert response["ok"] is True, response


# ---------------------------------------------------------------------------
# Monthly limit: 3 successful reschedules per student per month
# ---------------------------------------------------------------------------

def test_fourth_reschedule_in_a_month_is_refused_and_failed_attempts_do_not_count(store, call):
    # A failed attempt first: overlapping the student's S016 slot.
    first = resched(call, "P001", "parent", "S001", "2027-01-05T17:30:00+05:30")
    assert_refused(first)

    for new_time in (
        "2026-12-22T19:00:00+05:30",
        "2026-12-22T19:30:00+05:30",
        "2026-12-22T20:00:00+05:30",
    ):
        response = resched(call, "P001", "parent", "S001", new_time)
        assert response["ok"] is True, response

    fourth = resched(call, "P001", "parent", "S001", "2026-12-22T20:30:00+05:30")
    assert_refused(fourth)
    assert "limit of 3" in fourth["error"]["message"]
    assert "month" in fourth["error"]["message"]
    assert upcoming(call, "P001", "parent", "ST001")["S001"]["start"] == "2026-12-22T20:00:00+05:30"
    assert len(read_log(store)) == 3

    # The limit is per student: ST002 can still reschedule.
    other = resched(call, "P002", "parent", "S020", "2026-12-28T18:00:00+05:30")
    assert other["ok"] is True, other
    assert len(read_log(store)) == 4
