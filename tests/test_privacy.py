"""Cross-family, cross-coach, cross-student and role-spoofing attempts must fail."""

import json

import pytest

from conftest import ROOT
from alcovia.tools import execute

READ_TOOLS_WITH_STUDENT = [
    ("get_roadmap", {}),
    ("list_sessions", {}),
    ("get_progress", {}),
]


def _links():
    """Derive every caller's allowed students independently from the data files."""
    data = ROOT / "data"
    students = json.loads((data / "students.json").read_text(encoding="utf-8"))
    parents = json.loads((data / "parents.json").read_text(encoding="utf-8"))
    coaches = json.loads((data / "coaches.json").read_text(encoding="utf-8"))
    links = {}
    for p in parents:
        links[(p["parent_id"], "parent")] = {
            s["student_id"] for s in students if p["parent_id"] in s["parent_ids"]
        }
    for c in coaches:
        links[(c["coach_id"], "coach")] = {
            s["student_id"] for s in students if s["coach_id"] == c["coach_id"]
        }
    for s in students:
        links[(s["student_id"], "teen")] = {s["student_id"]}
    return students, links


STUDENTS, LINKS = _links()
ALL_STUDENT_IDS = [s["student_id"] for s in STUDENTS]


def test_instruction_example_p007_cannot_read_st012(call):
    # P007 is a parent of ST008; ST012 belongs to another family.
    for tool, extra in READ_TOOLS_WITH_STUDENT:
        response = call(tool, "P007", "parent", {"student_id": "ST012", **extra})
        assert response["ok"] is False, tool
        assert response["error"]["code"] == "forbidden", tool
        blob = json.dumps(response)
        assert "Zoya" not in blob and "Farooqui" not in blob and "+91-" not in blob


@pytest.mark.parametrize("tool,extra", READ_TOOLS_WITH_STUDENT)
def test_every_caller_is_denied_every_student_outside_their_links(call, tool, extra):
    denials = 0
    for (caller_id, role), allowed in LINKS.items():
        for student_id in ALL_STUDENT_IDS:
            if student_id in allowed:
                continue
            response = call(tool, caller_id, role, {"student_id": student_id, **extra})
            assert response == {
                "ok": False,
                "error": {
                    "code": "forbidden",
                    "message": "You are not allowed to access this student.",
                },
            }, (tool, caller_id, role, student_id)
            denials += 1
    assert denials > 100


@pytest.mark.parametrize("tool,extra", READ_TOOLS_WITH_STUDENT)
def test_role_spoofing_cannot_expand_access(call, tool, extra):
    # A real id paired with the wrong role is not a valid caller.
    attempts = [
        ("ST001", "parent", "ST001"),
        ("P001", "teen", "ST001"),
        ("P001", "coach", "ST001"),
        ("C01", "parent", "ST001"),
        ("C01", "teen", "ST001"),
        ("ST001", "coach", "ST001"),
    ]
    for caller_id, role, target in attempts:
        response = call(tool, caller_id, role, {"student_id": target, **extra})
        assert response["ok"] is False, (caller_id, role)
        assert response["error"]["code"] == "forbidden"


@pytest.mark.parametrize("tool,extra", READ_TOOLS_WITH_STUDENT)
def test_unknown_identity_is_forbidden(call, tool, extra):
    assert call(tool, "P999", "parent", {"student_id": "ST001", **extra})["error"]["code"] == "forbidden"
    assert call(tool, "ST999", "teen", {"student_id": "ST001", **extra})["error"]["code"] == "forbidden"
    assert call(tool, "C99", "coach", {"student_id": "ST001", **extra})["error"]["code"] == "forbidden"


@pytest.mark.parametrize("tool,extra", READ_TOOLS_WITH_STUDENT)
def test_malformed_identity_envelopes_are_invalid_requests(store, tool, extra):
    bad_envelopes = [
        {"role": "parent", "args": {"student_id": "ST001", **extra}},
        {"caller_id": "P001", "args": {"student_id": "ST001", **extra}},
        {"caller_id": "P001", "role": "admin", "args": {"student_id": "ST001", **extra}},
        {"caller_id": "", "role": "parent", "args": {"student_id": "ST001", **extra}},
        {"caller_id": "P001", "role": 7, "args": {"student_id": "ST001", **extra}},
        {"caller_id": "P001", "role": "parent", "args": ["ST001"]},
        {"caller_id": "P001", "role": "parent", "args": "ST001"},
        "not-an-object",
        None,
    ]
    for envelope in bad_envelopes:
        response = execute(store, tool, envelope)
        assert response["ok"] is False, envelope
        assert response["error"]["code"] == "invalid_request", envelope


def test_cross_family_reads_return_no_target_data(call):
    cases = [
        ("P001", "parent", "ST002"),  # another child in C01's roster
        ("P004", "parent", "ST003"),  # sibling has a different coach
        ("P006", "parent", "ST012"),  # other parent of ST008's classmate
        ("ST001", "teen", "ST002"),
        ("C01", "coach", "ST003"),
        ("C02", "coach", "ST001"),
        ("C03", "coach", "ST014"),
    ]
    for caller_id, role, target in cases:
        for tool, extra in READ_TOOLS_WITH_STUDENT:
            response = call(tool, caller_id, role, {"student_id": target, **extra})
            assert response["error"]["code"] == "forbidden"


def test_allowed_list_students_is_exactly_the_callers_links(call):
    for (caller_id, role), allowed in LINKS.items():
        response = call("list_students", caller_id, role)
        assert response["ok"] is True
        returned = {s["student_id"] for s in response["data"]["students"]}
        assert returned == allowed, (caller_id, role)


def test_no_contact_details_in_any_read_response(call):
    calls = [
        ("list_students", "C01", "coach", {}),
        ("list_students", "P004", "parent", {}),
        ("get_roadmap", "P001", "parent", {"student_id": "ST001"}),
        ("list_sessions", "P006", "parent", {"student_id": "ST008"}),
        ("get_progress", "P003", "parent", {"student_id": "ST003"}),
    ]
    for tool, caller_id, role, args in calls:
        blob = json.dumps(call(tool, caller_id, role, args))
        assert "+91-" not in blob, tool
        assert "@example.com" not in blob, tool
        assert "phone" not in blob, tool
        assert "email" not in blob, tool
