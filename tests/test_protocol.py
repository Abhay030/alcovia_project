"""HTTP protocol, GET /tools contract, and end-to-end sample-call replay."""

import json

from conftest import ROOT
from alcovia.tools import HANDLERS

SAMPLES = json.loads((ROOT / "data" / "sample_calls.json").read_text(encoding="utf-8"))
TOOL_NAMES = [
    "list_students",
    "get_roadmap",
    "list_sessions",
    "get_progress",
    "search_faqs",
    "reschedule_session",
    "escalate_to_coach",
    "log_feedback",
]
REQUIRED_ARGS = {
    "list_students": [],
    "get_roadmap": ["student_id"],
    "list_sessions": ["student_id"],
    "get_progress": ["student_id"],
    "search_faqs": ["query"],
    "reschedule_session": ["session_id", "new_datetime"],
    "escalate_to_coach": ["student_id", "reason", "summary"],
    "log_feedback": ["student_id", "text"],
}


def get_tools(http):
    status, body = http.get("/tools")
    assert status == 200
    return body["tools"]


# ---------------------------------------------------------------------------
# GET /tools
# ---------------------------------------------------------------------------

def test_get_tools_lists_eight_tools_in_order(http):
    tools = get_tools(http)
    assert [t["name"] for t in tools] == TOOL_NAMES
    assert set(HANDLERS) == set(TOOL_NAMES)


def test_each_tool_has_name_description_and_json_schema(http):
    for tool in get_tools(http):
        assert set(tool) == {"name", "description", "input_schema"}, tool["name"]
        assert isinstance(tool["description"], str) and len(tool["description"]) > 150, tool["name"]
        schema = tool["input_schema"]
        assert schema["type"] == "object"
        assert isinstance(schema["properties"], dict)
        assert isinstance(schema["required"], list)
        assert schema["additionalProperties"] is False
        for prop in schema["properties"].values():
            assert prop["type"] in ("string",)
            assert prop["description"]


def test_schemas_declare_the_required_arguments(http):
    tools = {t["name"]: t for t in get_tools(http)}
    for name, required in REQUIRED_ARGS.items():
        schema = tools[name]["input_schema"]
        assert schema["required"] == required, name
        assert set(required) <= set(schema["properties"]), name


def test_optional_arguments_and_enums_are_documented(http):
    tools = {t["name"]: t for t in get_tools(http)}
    assert set(tools["list_students"]["input_schema"]["properties"]) == {"name"}
    assert "name" not in tools["list_students"]["input_schema"]["required"]
    sessions_schema = tools["list_sessions"]["input_schema"]["properties"]
    assert sessions_schema["status"]["enum"] == ["upcoming", "past"]
    assert "status" not in tools["list_sessions"]["input_schema"]["required"]
    progress_schema = tools["get_progress"]["input_schema"]
    assert set(progress_schema["properties"]) == {"student_id", "from", "to"}
    assert progress_schema["required"] == ["student_id"]


def test_descriptions_carry_the_rules_a_model_needs(http):
    descriptions = {t["name"]: t["description"] for t in get_tools(http)}
    roadmap = descriptions["get_roadmap"]
    assert "not_found" in roadmap and "do not infer completion" in roadmap.lower()
    sessions = descriptions["list_sessions"]
    assert "cancelled" in sessions and "summary" in sessions and "+05:30" in sessions
    progress = descriptions["get_progress"]
    assert "inclusive" in progress and "disagree" in progress
    faqs = descriptions["search_faqs"]
    assert "internal" in faqs and "coach" in faqs and "updated" in faqs
    reschedule = descriptions["reschedule_session"]
    for fragment in ("12 hours", "3 reschedules", "30 December", "3 January", "overlap", "needs_clarification"):
        assert fragment in reschedule, fragment
    escalate = descriptions["escalate_to_coach"]
    assert "coach" in escalate and "does not notify" in escalate
    feedback = descriptions["log_feedback"]
    assert "escalate_to_coach" in feedback
    listing = descriptions["list_students"]
    assert "paused" in listing and "empty list" in listing


def test_get_tools_is_stable_and_does_not_consume_body(store, http):
    first = get_tools(http)
    second = get_tools(http)
    assert first == second
    assert store.log_path.exists() is False


# ---------------------------------------------------------------------------
# POST /tools/<name> envelope and error handling
# ---------------------------------------------------------------------------

def test_unknown_tool_is_not_found_envelope(http):
    status, body = http.post("/tools/delete_student", {"caller_id": "P001", "role": "parent", "args": {}})
    assert status == 200
    assert body["ok"] is False
    assert body["error"]["code"] == "not_found"


def test_malformed_and_missing_bodies_are_invalid_requests(http):
    for raw in (b"", b"{not json", b"[]", b'"hello"', b"null", b"42"):
        status, body = http.request("POST", "/tools/list_students", raw=raw)
        assert status == 200, raw
        assert body["ok"] is False, raw
        assert body["error"]["code"] == "invalid_request", raw


def test_bad_identity_envelopes(http):
    cases = [
        {"role": "parent", "args": {}},
        {"caller_id": "P001", "args": {}},
        {"caller_id": "P001", "role": "admin", "args": {}},
        {"caller_id": "P001", "role": "parent", "args": "not-an-object"},
        {"caller_id": "P001", "role": "parent", "args": [1, 2]},
    ]
    for envelope in cases:
        status, body = http.post("/tools/list_students", envelope)
        assert status == 200, envelope
        assert body["ok"] is False, envelope
        assert body["error"]["code"] == "invalid_request", envelope


def test_unknown_account_is_forbidden_over_http(http):
    status, body = http.post("/tools/list_students", {"caller_id": "P999", "role": "parent", "args": {}})
    assert status == 200
    assert body == {
        "ok": False,
        "error": {"code": "forbidden", "message": "This caller is not a recognised parent account."},
    }


def test_args_may_be_omitted_or_null_for_a_tool_with_no_required_arguments(http):
    for envelope in (
        {"caller_id": "P001", "role": "parent"},
        {"caller_id": "P001", "role": "parent", "args": None},
    ):
        status, body = http.post("/tools/list_students", envelope)
        assert status == 200 and body["ok"] is True, envelope
        assert [s["student_id"] for s in body["data"]["students"]] == ["ST001"]


def test_extra_arguments_are_ignored_not_granted(http):
    status, body = http.post(
        "/tools/list_students",
        {"caller_id": "P001", "role": "parent", "args": {"student_id": "ST002", "role": "coach", "name": "Ishaan"}},
    )
    assert status == 200 and body["ok"] is True
    assert [s["student_id"] for s in body["data"]["students"]] == ["ST001"]


def test_trailing_slash_and_url_encoded_tool_name(http):
    status, body = http.post("/tools/list_students/", {"caller_id": "P001", "role": "parent", "args": {}})
    assert status == 200 and body["ok"] is True
    status, body = http.post("/tools/list%5Fstudents", {"caller_id": "P001", "role": "parent", "args": {}})
    assert status == 200 and body["ok"] is True


def test_wrong_methods_and_unknown_paths(http):
    status, body = http.get("/tools/list_students")
    assert status == 405 and body["ok"] is False
    status, body = http.request("PUT", "/tools/list_students", body={"caller_id": "P001", "role": "parent"})
    assert status == 405 and body["ok"] is False
    status, body = http.get("/")
    assert status == 404 and body["ok"] is False
    status, body = http.post("/tools/", {"caller_id": "P001", "role": "parent"})
    assert status == 404 and body["ok"] is False
    status, body = http.post("/elsewhere", {})
    assert status == 404 and body["ok"] is False


def test_oversized_body_is_rejected(http):
    huge = json.dumps({"caller_id": "P001", "role": "parent", "args": {"name": "x" * 1_100_000}}).encode("utf-8")
    status, body = http.request("POST", "/tools/list_students", raw=huge)
    assert status == 200
    assert body["ok"] is False and body["error"]["code"] == "invalid_request"


def test_response_is_json_with_utf8_content_type(http):
    import urllib.request

    with urllib.request.urlopen(http.base + "/tools", timeout=5) as response:
        assert response.headers["Content-Type"] == "application/json; charset=utf-8"


# ---------------------------------------------------------------------------
# Replay every sample call exactly, over real HTTP, from a clean state
# ---------------------------------------------------------------------------

def test_all_sample_calls_replay_exactly_over_http(store, http):
    status, body = http.post("/reset", {})
    assert status == 200 and body["ok"] is True

    for sample in SAMPLES:
        status, response = http.post(
            f"/tools/{sample['tool']}",
            {
                "caller_id": sample["request"]["caller_id"],
                "role": sample["request"]["role"],
                "args": sample["request"]["args"],
            },
        )
        assert status == 200, sample["tool"]
        assert response == sample["response"], sample["tool"]

    # Three action tools were called in the samples: one log line each.
    lines = [json.loads(line) for line in store.log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert [line["tool"] for line in lines] == ["reschedule_session", "escalate_to_coach", "log_feedback"]


def test_reset_after_sample_replay_returns_to_the_original_dataset(store, http):
    for sample in SAMPLES:
        http.post(
            f"/tools/{sample['tool']}",
            {
                "caller_id": sample["request"]["caller_id"],
                "role": sample["request"]["role"],
                "args": sample["request"]["args"],
            },
        )
    assert http.post("/reset", {})[1]["ok"] is True
    status, body = http.post(
        "/tools/list_sessions",
        {"caller_id": "P014", "role": "parent", "args": {"student_id": "ST014", "status": "upcoming"}},
    )
    assert status == 200
    s005 = next(s for s in body["data"]["sessions"] if s["session_id"] == "S005")
    assert s005["start"] == "2026-12-29T16:30:00+05:30"
    assert store.log_path.read_text(encoding="utf-8") == ""
    # And ids start over.
    status, body = http.post(
        "/tools/escalate_to_coach",
        {"caller_id": "P009", "role": "parent", "args": {"student_id": "ST009", "reason": "r", "summary": "s"}},
    )
    assert body["data"]["task"]["task_id"] == "T-0001"
