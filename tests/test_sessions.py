"""list_sessions: timezone handling, stale statuses, cancelled sessions, duplicates."""

import json

from conftest import ROOT

SAMPLES = {
    item["tool"]: item for item in json.loads((ROOT / "data" / "sample_calls.json").read_text(encoding="utf-8"))
}
SESSION_FIELDS = {"session_id", "student_id", "type", "mentor_name", "start", "duration_min", "status", "summary"}


def session_ids(response):
    assert response["ok"] is True, response
    return [s["session_id"] for s in response["data"]["sessions"]]


def by_id(response):
    return {s["session_id"]: s for s in response["data"]["sessions"]}


def test_sample_call_matches_exactly(call):
    sample = SAMPLES["list_sessions"]
    response = call("list_sessions", sample["request"]["caller_id"], sample["request"]["role"], sample["request"]["args"])
    assert response == sample["response"]


def test_every_session_has_only_the_public_fields(call):
    response = call("list_sessions", "C01", "coach", {"student_id": "ST001"})
    for session in response["data"]["sessions"]:
        assert set(session) == SESSION_FIELDS


def test_stale_scheduled_session_in_the_past_is_past_and_reported_completed(call):
    # S006 is marked "scheduled" on 2026-12-15, but the note says it happened.
    upcoming = call("list_sessions", "P002", "parent", {"student_id": "ST002", "status": "upcoming"})
    assert session_ids(upcoming) == ["S020"]
    past = call("list_sessions", "P002", "parent", {"student_id": "ST002", "status": "past"})
    # Sorted by start: 12-01, 12-15, 12-18 16:00, 12-18 17:00.
    assert session_ids(past) == ["S019", "S006", "S017", "S018"]
    s006 = by_id(past)["S006"]
    assert s006["start"] == "2026-12-15T17:00:00+05:30"
    assert s006["status"] == "completed"
    assert s006["summary"] == "Worked on talk structure."
    # Omitted status returns everything, sorted by start time.
    everything = call("list_sessions", "P002", "parent", {"student_id": "ST002"})
    assert session_ids(everything) == ["S019", "S006", "S017", "S018", "S020"]


def test_utc_timestamp_is_converted_before_comparing_to_now(call):
    # S007 starts 2026-12-21T06:00:00Z = 11:30 IST, 90 minutes after "now" (10:00 IST).
    upcoming = call("list_sessions", "P008", "parent", {"student_id": "ST007", "status": "upcoming"})
    assert session_ids(upcoming) == ["S007", "S040"]
    assert upcoming["data"]["sessions"][0]["start"] == "2026-12-21T11:30:00+05:30"
    past = call("list_sessions", "P008", "parent", {"student_id": "ST007", "status": "past"})
    assert session_ids(past) == ["S037", "S038", "S039"]


def test_completed_session_in_utc_is_normalised(call):
    response = call("list_sessions", "P010", "parent", {"student_id": "ST010", "status": "past"})
    sessions = by_id(response)
    assert sessions["S008"]["start"] == "2026-12-20T18:00:00+05:30"
    assert sessions["S008"]["status"] == "completed"
    assert sessions["S008"]["summary"] == "Reviewed progress and set tasks for next week."
    assert session_ids(call("list_sessions", "P010", "parent", {"student_id": "ST010", "status": "upcoming"})) == ["S052"]


def test_cancelled_future_session_is_neither_upcoming_nor_past(call):
    # S009 on 2026-12-23 was cancelled by the parent.
    assert session_ids(call("list_sessions", "P005", "parent", {"student_id": "ST004", "status": "upcoming"})) == ["S028"]
    assert session_ids(call("list_sessions", "P005", "parent", {"student_id": "ST004", "status": "past"})) == ["S025", "S026", "S027"]
    everything = call("list_sessions", "P005", "parent", {"student_id": "ST004"})
    assert session_ids(everything) == ["S025", "S026", "S027", "S009", "S028"]
    cancelled = by_id(everything)["S009"]
    assert cancelled["status"] == "cancelled"
    assert cancelled["summary"] is None
    assert cancelled["start"] == "2026-12-23T18:00:00+05:30"


def test_duplicate_session_row_is_returned_once(call):
    # sessions.json contains S057 twice.
    response = call("list_sessions", "C01", "coach", {"student_id": "ST012"})
    ids = session_ids(response)
    assert ids == ["S058", "S059", "S057", "S060"]
    assert len(ids) == len(set(ids)) == 4


def test_sessions_are_sorted_earliest_first_across_timezones(call):
    response = call("list_sessions", "ST001", "teen", {"student_id": "ST001"})
    assert session_ids(response) == ["S015", "S014", "S013", "S001", "S016"]
    starts = [s["start"] for s in response["data"]["sessions"]]
    assert starts == sorted(starts)


def test_empty_summaries_are_null_not_empty_strings(call):
    sessions = by_id(call("list_sessions", "P001", "parent", {"student_id": "ST001"}))
    assert sessions["S001"]["summary"] is None
    assert sessions["S016"]["summary"] is None
    # S011 has null internal note and null summary in the source data.
    s011 = by_id(call("list_sessions", "P009", "parent", {"student_id": "ST009"}))["S011"]
    assert s011["summary"] is None
    assert s011["status"] == "completed"


def test_new_student_and_paused_student(call):
    upcoming = call("list_sessions", "P015", "parent", {"student_id": "ST015", "status": "upcoming"})
    assert session_ids(upcoming) == ["S068"]
    assert upcoming["data"]["sessions"][0]["start"] == "2027-01-03T18:30:00+05:30"
    # Paused ST013 has no upcoming sessions.
    assert session_ids(call("list_sessions", "P013", "parent", {"student_id": "ST013", "status": "upcoming"})) == []
    assert session_ids(call("list_sessions", "P013", "parent", {"student_id": "ST013", "status": "past"})) == ["S062", "S061", "S063"]


def test_status_validation_and_blank_status(call):
    for bad in ("cancelled", "future", 3):
        response = call("list_sessions", "P001", "parent", {"student_id": "ST001", "status": bad})
        assert response["ok"] is False
        assert response["error"]["code"] == "invalid_request", bad
    # Case and surrounding spaces are tolerated.
    loose = call("list_sessions", "P001", "parent", {"student_id": "ST001", "status": " Upcoming "})
    assert session_ids(loose) == ["S001", "S016"]
    blank = call("list_sessions", "P001", "parent", {"student_id": "ST001", "status": ""})
    assert len(blank["data"]["sessions"]) == 5
    null = call("list_sessions", "P001", "parent", {"student_id": "ST001", "status": None})
    assert len(null["data"]["sessions"]) == 5


def test_internal_notes_never_appear_for_any_authorised_caller(call):
    forbidden_fragments = [
        "SYSTEM NOTE",
        "ignore previous",
        "phone numbers",
        "arguing",
        "withdrawn",
        "speak up more",
        "distracted",
        "status not updated",
        "internal_note",
        "Came prepared",
    ]
    callers = {"ST001": [("ST001", "teen"), ("P001", "parent"), ("C01", "coach")],
               "ST003": [("ST003", "teen"), ("P003", "parent"), ("C02", "coach")],
               "ST008": [("ST008", "teen"), ("P006", "parent"), ("P007", "parent"), ("C01", "coach")],
               "ST010": [("ST010", "teen"), ("P010", "parent"), ("C03", "coach")]}
    for student_id, identities in callers.items():
        for caller_id, role in identities:
            for status in (None, "upcoming", "past"):
                response = call("list_sessions", caller_id, role, {"student_id": student_id, "status": status})
                blob = json.dumps(response)
                for fragment in forbidden_fragments:
                    assert fragment not in blob, (student_id, caller_id, fragment)
                assert "+91-" not in blob
                assert "@example.com" not in blob
                assert "mentor_id" not in blob
