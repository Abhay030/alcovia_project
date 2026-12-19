"""get_roadmap: exact shape, missing roadmaps, and access order."""

import json

from conftest import ROOT

SAMPLES = {
    item["tool"]: item for item in json.loads((ROOT / "data" / "sample_calls.json").read_text(encoding="utf-8"))
}


def test_sample_call_matches_exactly(call):
    sample = SAMPLES["get_roadmap"]
    response = call("get_roadmap", sample["request"]["caller_id"], sample["request"]["role"], sample["request"]["args"])
    assert response == sample["response"]


def test_parent_and_coach_can_read_linked_roadmap(call):
    for caller_id, role in (("P014", "parent"), ("C02", "coach"), ("ST014", "teen")):
        response = call("get_roadmap", caller_id, role, {"student_id": "ST014"})
        assert response["ok"] is True, (caller_id, response)
        assert response["data"]["student_id"] == "ST014"
        assert [g["goal_id"] for g in response["data"]["goals"]] == ["ST014-G1", "ST014-G2"]


def test_output_has_only_the_documented_fields(call):
    data = call("get_roadmap", "P001", "parent", {"student_id": "ST001"})["data"]
    assert set(data) == {"student_id", "updated_at", "goals"}
    assert set(data["goals"][0]) == {"goal_id", "title", "milestones"}
    assert set(data["goals"][0]["milestones"][0]) == {"milestone_id", "title", "status", "due_date"}


def test_student_without_a_roadmap_is_not_found_not_an_empty_roadmap(call):
    # ST015 joined on 2026-12-14 and has no row in roadmaps.json.
    response = call("get_roadmap", "P015", "parent", {"student_id": "ST015"})
    assert response["ok"] is False
    assert response["error"]["code"] == "not_found"
    assert call("get_roadmap", "C03", "coach", {"student_id": "ST015"})["error"]["code"] == "not_found"
    assert call("get_roadmap", "ST015", "teen", {"student_id": "ST015"})["error"]["code"] == "not_found"


def test_unauthorised_caller_gets_forbidden_even_when_no_roadmap_exists(call):
    # Do not reveal that ST015 exists or lacks a roadmap to C01.
    response = call("get_roadmap", "C01", "coach", {"student_id": "ST015"})
    assert response["error"]["code"] == "forbidden"


def test_paused_student_roadmap_is_still_available_to_family(call):
    response = call("get_roadmap", "P013", "parent", {"student_id": "ST013"})
    assert response["ok"] is True
    assert len(response["data"]["goals"]) == 2


def test_missing_and_unknown_student_ids(call):
    missing = call("get_roadmap", "P001", "parent", {})
    assert missing["error"]["code"] == "invalid_request"
    unknown = call("get_roadmap", "P001", "parent", {"student_id": "ST999"})
    assert unknown["error"]["code"] == "not_found"
    blank = call("get_roadmap", "P001", "parent", {"student_id": "   "})
    assert blank["error"]["code"] == "invalid_request"
