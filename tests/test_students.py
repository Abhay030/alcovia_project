"""list_students: who can act for whom, name matching, and output shape."""

import json

from conftest import ROOT

SAMPLES = {
    item["tool"]: item for item in json.loads((ROOT / "data" / "sample_calls.json").read_text(encoding="utf-8"))
}
STUDENT_FIELDS = {"student_id", "name", "grade", "coach_id", "status"}


def ids(response):
    return [s["student_id"] for s in response["data"]["students"]]


def test_sample_call_matches_exactly(call):
    sample = SAMPLES["list_students"]
    response = call("list_students", **{k: sample["request"][k] for k in ("caller_id", "role")}, args=sample["request"]["args"])
    assert response == sample["response"]


def test_parent_with_two_children_sees_both(call):
    response = call("list_students", "P004", "parent")
    assert response["ok"] is True
    assert ids(response) == ["ST005", "ST006"]
    assert response["data"]["students"][0] == {
        "student_id": "ST005",
        "name": "Kabir Sethi",
        "grade": 7,
        "coach_id": "C01",
        "status": "active",
    }
    assert response["data"]["students"][1]["coach_id"] == "C02"


def test_two_parents_of_same_student_each_see_only_their_child(call):
    for parent_id in ("P006", "P007"):
        response = call("list_students", parent_id, "parent")
        assert ids(response) == ["ST008"], parent_id


def test_coaches_see_their_assigned_students_including_paused(call):
    expected = {
        "C01": ["ST001", "ST002", "ST005", "ST008", "ST012"],
        "C02": ["ST003", "ST006", "ST009", "ST011", "ST014"],
        "C03": ["ST004", "ST007", "ST010", "ST013", "ST015"],
    }
    for coach_id, student_ids in expected.items():
        response = call("list_students", coach_id, "coach")
        assert ids(response) == student_ids
        assert set(response["data"]["students"][0]) == STUDENT_FIELDS
    c03 = call("list_students", "C03", "coach")["data"]["students"]
    paused = next(s for s in c03 if s["student_id"] == "ST013")
    assert paused["status"] == "paused"


def test_teen_sees_only_self(call):
    response = call("list_students", "ST001", "teen")
    assert ids(response) == ["ST001"]


def test_paused_student_still_linked_to_parent(call):
    response = call("list_students", "P013", "parent")
    assert ids(response) == ["ST013"]
    assert response["data"]["students"][0]["status"] == "paused"


def test_output_never_contains_contact_details(call):
    body = json.dumps(call("list_students", "C01", "coach"))
    assert "+91-" not in body
    assert "@example.com" not in body
    assert "phone" not in body


def test_name_filter_is_case_insensitive_and_whitespace_tolerant(call):
    assert ids(call("list_students", "P004", "parent", {"name": "sethi"})) == ["ST005", "ST006"]
    assert ids(call("list_students", "P004", "parent", {"name": "  ANAYA  "})) == ["ST006"]
    assert ids(call("list_students", "P001", "parent", {"name": "verma"})) == ["ST001"]
    assert ids(call("list_students", "P001", "parent", {"name": "Ishaan Verma"})) == ["ST001"]
    # Word order does not matter.
    assert ids(call("list_students", "P001", "parent", {"name": "Verma Ishaan"})) == ["ST001"]


def test_messy_student_name_is_cleaned_and_searchable(call):
    # ST011 is stored as " aarav khanna" (leading space, lower case).
    response = call("list_students", "P011", "parent", {"name": "Aarav"})
    assert response["ok"] is True
    assert response["data"]["students"] == [
        {
            "student_id": "ST011",
            "name": "Aarav Khanna",
            "grade": 11,
            "coach_id": "C02",
            "status": "active",
        }
    ]


def test_name_filter_never_reaches_students_outside_the_callers_scope(call):
    # Aarav Mehta (ST003) and Aarav Khanna (ST011) exist, but neither belongs to P004.
    response = call("list_students", "P004", "parent", {"name": "Aarav"})
    assert response == {"ok": True, "data": {"students": []}}
    # C02 coaches both ST003 (Aarav Mehta) and ST011 (Aarav Khanna); C03 coaches neither.
    assert ids(call("list_students", "C02", "coach", {"name": "Aarav"})) == ["ST003", "ST011"]
    assert ids(call("list_students", "C03", "coach", {"name": "Aarav"})) == []


def test_no_match_returns_empty_list_not_an_error(call):
    assert call("list_students", "P001", "parent", {"name": "Nobody"}) == {"ok": True, "data": {"students": []}}


def test_empty_or_null_name_means_no_filter(call):
    assert ids(call("list_students", "P004", "parent", {"name": "   "})) == ["ST005", "ST006"]
    assert ids(call("list_students", "P004", "parent", {"name": None})) == ["ST005", "ST006"]


def test_non_string_name_is_invalid_request(call):
    response = call("list_students", "P001", "parent", {"name": 123})
    assert response["ok"] is False
    assert response["error"]["code"] == "invalid_request"
