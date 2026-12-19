"""get_progress: mixed date formats, id casing, inclusivity, sorting, bounds."""

import json

from conftest import ROOT

SAMPLES = {
    item["tool"]: item for item in json.loads((ROOT / "data" / "sample_calls.json").read_text(encoding="utf-8"))
}
ENTRY_FIELDS = {"log_id", "student_id", "date", "text"}


def log_ids(response):
    assert response["ok"] is True, response
    return [e["log_id"] for e in response["data"]["entries"]]


def test_sample_call_matches_exactly(call):
    sample = SAMPLES["get_progress"]
    response = call("get_progress", sample["request"]["caller_id"], sample["request"]["role"], sample["request"]["args"])
    assert response == sample["response"]


def test_dates_of_all_logs_are_normalised_to_iso(call):
    # L006, L023 and L042 are stored as DD/MM/YYYY.
    st002 = call("get_progress", "P002", "parent", {"student_id": "ST002"})
    assert log_ids(st002) == ["L008", "L007", "L005", "L006", "L057"]
    dates = {e["log_id"]: e["date"] for e in st002["data"]["entries"]}
    assert dates["L006"] == "2026-12-17"

    st006 = call("get_progress", "P004", "parent", {"student_id": "ST006"})
    assert log_ids(st006) == ["L021", "L024", "L022", "L023"]
    assert {e["log_id"]: e["date"] for e in st006["data"]["entries"]}["L023"] == "2026-12-07"

    st011 = call("get_progress", "P011", "parent", {"student_id": "ST011"})
    assert log_ids(st011) == ["L044", "L042", "L041", "L043"]
    assert {e["log_id"]: e["date"] for e in st011["data"]["entries"]}["L042"] == "2026-11-09"


def test_lowercase_student_id_in_log_is_attached_to_st003(call):
    # L010 is stored with student_id "st003".
    response = call("get_progress", "P003", "parent", {"student_id": "ST003"})
    assert log_ids(response) == ["L010", "L009", "L011", "L012"]
    l010 = response["data"]["entries"][0]
    assert l010["student_id"] == "ST003"
    assert l010["date"] == "2026-11-02"
    # A range starting after 2026-11-02 must exclude it.
    filtered = call("get_progress", "P003", "parent", {"student_id": "ST003", "from": "2026-11-03"})
    assert log_ids(filtered) == ["L009", "L011", "L012"]


def test_bounds_are_inclusive(call):
    base = {"student_id": "ST012"}
    assert log_ids(call("get_progress", "P012", "parent", {**base, "to": "2026-12-10"})) == ["L045", "L046", "L047"]
    assert log_ids(call("get_progress", "P012", "parent", {**base, "from": "2026-12-10"})) == ["L047", "L048"]
    assert log_ids(call("get_progress", "P012", "parent", {**base, "from": "2026-12-05", "to": "2026-12-10"})) == ["L046", "L047"]
    assert log_ids(call("get_progress", "P012", "parent", {**base, "from": "2026-12-11", "to": "2026-12-16"})) == []
    # Date formats in the source do not break bounds after normalisation.
    assert log_ids(call("get_progress", "P002", "parent", {"student_id": "ST002", "from": "2026-12-15", "to": "2026-12-17"})) == ["L006"]
    assert log_ids(call("get_progress", "P002", "parent", {"student_id": "ST002", "from": "2026-12-16", "to": "2026-12-16"})) == []


def test_entries_have_only_public_fields_and_no_logged_by(call):
    response = call("get_progress", "C01", "coach", {"student_id": "ST001"})
    for entry in response["data"]["entries"]:
        assert set(entry) == ENTRY_FIELDS
    assert "logged_by" not in json.dumps(response)


def test_follow_up_log_about_milestone_is_returned_as_written(call):
    # L057 (2026-12-18) says a milestone is pending while the roadmap says done.
    response = call("get_progress", "P002", "parent", {"student_id": "ST002", "from": "2026-12-18"})
    assert log_ids(response) == ["L057"]
    assert "still pending" in response["data"]["entries"][0]["text"]


def test_student_with_no_logs_gets_an_empty_list(call):
    response = call("get_progress", "P015", "parent", {"student_id": "ST015"})
    assert response == {"ok": True, "data": {"entries": []}}


def test_optional_bounds_accept_null_and_blank(call):
    full = call("get_progress", "P012", "parent", {"student_id": "ST012"})
    for bounds in ({"from": None, "to": None}, {"from": "", "to": "  "}):
        assert call("get_progress", "P012", "parent", {"student_id": "ST012", **bounds}) == full


def test_invalid_ranges_and_dates(call):
    for bounds in (
        {"from": "17/12/2026"},
        {"to": "2026-13-01"},
        {"from": "2026-02-30"},
        {"from": 20261201},
        {"from": "2026-12-10", "to": "2026-12-01"},
    ):
        response = call("get_progress", "P012", "parent", {"student_id": "ST012", **bounds})
        assert response["ok"] is False, bounds
        assert response["error"]["code"] == "invalid_request", bounds


def test_order_is_earliest_first(call):
    for caller_id, role, student_id in (("P002", "parent", "ST002"), ("P003", "parent", "ST003"), ("C01", "coach", "ST001")):
        entries = call("get_progress", caller_id, role, {"student_id": student_id})["data"]["entries"]
        dates = [e["date"] for e in entries]
        assert dates == sorted(dates)
