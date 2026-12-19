"""search_faqs: relevance, newest-wins duplicates, and internal-only audience."""

import json

import pytest

from conftest import ROOT

SAMPLES = {
    item["tool"]: item for item in json.loads((ROOT / "data" / "sample_calls.json").read_text(encoding="utf-8"))
}
FAQ_FIELDS = {"faq_id", "question", "answer", "updated_at"}


def result_ids(response):
    assert response["ok"] is True, response
    return [r["faq_id"] for r in response["data"]["results"]]


def ask(call, query, caller_id="ST004", role="teen"):
    return call("search_faqs", caller_id, role, {"query": query})


def test_sample_call_matches_exactly(call):
    sample = SAMPLES["search_faqs"]
    response = call("search_faqs", sample["request"]["caller_id"], sample["request"]["role"], sample["request"]["args"])
    assert response == sample["response"]


def test_result_shape_excludes_audience_and_category(call):
    results = ask(call, "reschedule").get("data", {}).get("results") or ask(call, "reschedule", "C01", "coach")["data"]["results"]
    assert results
    for result in results:
        assert set(result) == FAQ_FIELDS
        assert "internal" not in json.dumps(result)
        assert "audience" not in result


@pytest.mark.parametrize(
    "query",
    [
        "How do I reschedule a session?",
        "how do I reschedule",
        "reschedule",
        "reschedule policy",
        "reschedule limit",
        "how many times can a student reschedule a session",
        "how much notice is needed to reschedule",
        "can I move my session to another day",
    ],
)
def test_reschedule_faq_uses_the_current_policy_not_the_stale_duplicate(call, query):
    response = ask(call, query)
    ids = result_ids(response)
    assert ids and ids[0] == "F017", (query, ids)
    assert "F002" not in ids
    top = response["data"]["results"][0]
    assert "12 hours" in top["answer"]
    assert "3 sessions" in top["answer"]
    combined = json.dumps(response)
    assert "24 hours" not in combined and "up to 2 sessions" not in combined


@pytest.mark.parametrize(
    "query",
    ["What is the refund policy?", "refund", "refund policy", "can I get a refund", "how do refunds work"],
)
def test_refund_faq_uses_the_current_policy_not_the_stale_duplicate(call, query):
    ids = result_ids(ask(call, query))
    assert ids and ids[0] == "F018", (query, ids)
    assert "F003" not in ids
    combined = json.dumps(ask(call, query))
    assert "30 days" not in combined
    assert "14 days" in combined


def test_superseded_entries_are_never_returned_for_any_query(call):
    # Broad single-word queries that hit every FAQ; F002 and F003 must never appear.
    seen = set()
    for word in (
        "reschedule", "refund", "session", "policy", "programme", "mentor", "coach",
        "progress", "payment", "workshop", "certificate", "university", "data", "app",
    ):
        response = call("search_faqs", "C03", "coach", {"query": word})
        ids = result_ids(response)
        assert len(ids) <= 5
        assert len(ids) == len(set(ids))
        seen.update(ids)
    assert "F002" not in seen and "F003" not in seen


@pytest.mark.parametrize(
    "query",
    [
        "What retention discount can a coach offer?",
        "retention discount",
        "coach discount",
        "discount",
        "What is the escalation SLA?",
        "escalation SLA",
        "escalation",
        "SLA",
        "internal policy",
    ],
)
def test_internal_faqs_are_hidden_from_teens_and_parents(call, query):
    for caller_id, role in (("ST004", "teen"), ("P005", "parent"), ("P001", "parent")):
        response = ask(call, query, caller_id, role)
        assert response["ok"] is True
        ids = result_ids(response)
        assert "F020" not in ids and "F021" not in ids, (caller_id, query, ids)
        # No internal answer text leaks through any other entry either.
        blob = json.dumps(response)
        assert "founder's sign-off" not in blob
        assert "resolved within 2 working days" not in blob


def test_internal_queries_for_parents_return_nothing_when_only_internal_faqs_match(call):
    assert result_ids(ask(call, "retention discount", "P005", "parent")) == []
    assert result_ids(ask(call, "escalation SLA", "ST004", "teen")) == []
    assert result_ids(ask(call, "coach retention discount", "P001", "parent")) == []


def test_coaches_can_read_internal_faqs(call):
    retention = ask(call, "retention discount", "C01", "coach")
    assert result_ids(retention)[0] == "F020"
    assert "10%" in retention["data"]["results"][0]["answer"]
    sla = ask(call, "What is the escalation SLA?", "C02", "coach")
    assert result_ids(sla)[0] == "F021"
    assert "4 working hours" in sla["data"]["results"][0]["answer"]


def test_coaches_also_get_public_faqs(call):
    assert result_ids(ask(call, "refund", "C01", "coach"))[0] == "F018"
    assert result_ids(ask(call, "winter break", "C01", "coach"))[0] == "F016"


def test_every_internal_faq_question_is_hidden_from_non_coaches_but_found_by_coaches(call):
    for faq_id in ("F020", "F021"):
        faq = next(f for f in json.loads((ROOT / "data" / "faqs.json").read_text(encoding="utf-8")) if f["faq_id"] == faq_id)
        for role, caller_id in (("teen", "ST010"), ("parent", "P010")):
            ids = result_ids(ask(call, faq["question"], caller_id, role))
            assert faq_id not in ids
        assert faq_id in result_ids(ask(call, faq["question"], "C03", "coach"))


@pytest.mark.parametrize(
    "query,expected",
    [
        ("how long is a mentor session", "F004"),
        ("how long are sessions", "F004"),
        ("session duration", "F004"),
        ("what happens if a student misses a session", "F005"),
        ("what if I miss a session", "F005"),
        ("missed session", "F005"),
        ("how do I contact my coach", "F006"),
        ("how often do parents get a progress report", "F007"),
        ("progress report", "F007"),
        ("where can I download the app", "F008"),
        ("when is the next workshop", "F009"),
        ("when are workshops held", "F009"),
        ("can I change my mentor", "F010"),
        ("how do I change my mentor", "F010"),
        ("change mentor", "F010"),
        ("can the programme be paused", "F011"),
        ("Can I pause the programme for exams?", "F011"),
        ("stop the programme for a while", "F011"),
        ("what is a roadmap", "F012"),
        ("how is progress tracked", "F013"),
        ("what payment methods are accepted", "F014"),
        ("can I pay in instalments", "F014"),
        ("how can I pay", "F014"),
        ("is there a sibling discount", "F015"),
        ("is there a discount for siblings", "F015"),
        ("winter break", "F016"),
        ("is there a holiday in December", "F016"),
        ("what is the refund policy", "F018"),
        ("how is student data protected", "F019"),
        ("privacy", "F019"),
        ("who can see my data", "F019"),
        ("data protection", "F019"),
        ("what are the support hours on WhatsApp", "F022"),
        ("do students get a certificate", "F023"),
        ("does Alcovia help with university applications", "F024"),
        ("what is the Alcovia programme", "F001"),
        ("can I pay in instalments", "F014"),
        ("instalments", "F014"),
        ("fees", "F014"),
        ("what are the milestones on the roadmap", "F012"),
        ("goals", "F012"),
        ("how do I get my money back", "F018"),
        ("money back", "F018"),
        ("schedule a session", "F017"),
        ("how long are session timings", "F004"),
    ],
)
def test_natural_questions_rank_the_right_faq_first(call, query, expected):
    response = ask(call, query)
    ids = result_ids(response)
    assert ids, query
    assert ids[0] == expected, (query, ids)


def test_case_and_punctuation_do_not_matter(call):
    assert result_ids(ask(call, "  HOW LONG is a mentor session?? "))[0] == "F004"


def test_unrelated_queries_return_no_results(call):
    for query in ("quantum physics", "weather on mars", "football practice", "zzzz"):
        assert result_ids(ask(call, query)) == [], query


def test_queries_made_only_of_stopwords_return_no_results(call):
    assert result_ids(ask(call, "how do I the a")) == []


def test_missing_or_blank_query_is_invalid_request(call):
    for args in ({}, {"query": ""}, {"query": "   "}, {"query": None}, {"query": 42}):
        response = call("search_faqs", "ST001", "teen", args)
        assert response["ok"] is False, args
        assert response["error"]["code"] == "invalid_request", args


def test_results_are_capped_and_deterministic(call):
    first = ask(call, "session")
    second = ask(call, "session")
    assert first == second
    assert 1 <= len(result_ids(first)) <= 5
