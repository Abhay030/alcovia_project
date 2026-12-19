"""FAQ matching: lexical ranking with light stemming and synonym groups.

Policy decisions live in store.py (stale duplicate questions are removed) and
auth.py (audience filtering). This module only ranks the FAQs it is given.
"""

from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"[a-z0-9]+")

_STOPWORDS = frozenset(
    {
        "a", "an", "the", "is", "are", "am", "was", "were", "be", "been", "being",
        "do", "does", "did", "of", "to", "in", "on", "at", "for", "with", "and",
        "or", "if", "can", "could", "should", "would", "will", "shall", "may",
        "might", "i", "we", "you", "he", "she", "they", "it", "this", "that",
        "these", "those", "my", "our", "your", "his", "her", "their", "its", "me",
        "us", "them", "what", "which", "who", "whom", "when", "where", "why",
        "how", "get", "got", "there", "here", "about", "from", "by", "as", "into",
        "than", "then", "so", "not", "no", "yes", "please", "tell", "explain",
        "want", "need", "know", "much", "many", "any", "some", "more", "most",
        "next", "per", "policy", "policies", "rule", "rules", "limit", "limits",
        "another", "day", "days", "work", "works", "working", "worked", "while",
        "s", "t", "d", "ll", "re", "ve", "m",
    }
)

# Words ending in "ing" that are not gerunds; stripping would corrupt them.
_ING_EXCEPTIONS = frozenset(
    {
        "sibling", "siblings", "thing", "things", "bring", "brings", "during",
        "spring", "string", "ceiling", "king", "ring", "wing", "sing", "morning",
        "evening", "nothing", "something", "anything", "everything",
    }
)


def _stem(word: str) -> str:
    """Small, predictable stemmer good enough for FAQ wording."""
    w = word.lower()
    if w in ("programme", "programmes", "program", "programs"):
        return "program"
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    # Plural first, so "siblings" and "sibling" reach the same stem.
    if len(w) > 4 and w.endswith("es"):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    if len(w) > 5 and w.endswith("ing") and w not in _ING_EXCEPTIONS:
        w = w[:-3]
    elif len(w) > 4 and w.endswith("ed"):
        w = w[:-2]
    if len(w) > 5 and w.endswith("tion"):
        w = w[:-3]  # escalation -> escalat, protection -> protect
    if len(w) > 4 and w.endswith("e"):
        w = w[:-1]
    return w


# Synonym groups are expanded on both query and document side (symmetric).
_SYNONYM_GROUPS = [
    {
        "reschedule", "rescheduled", "reschedules", "rescheduling", "move", "moves",
        "moved", "moving", "postpone", "postponed", "postpones", "postponing",
        "shift", "shifted", "shifting", "change", "changed", "changes", "changing",
        "book", "booked", "booking", "rebook", "rebooked", "rebooking",
        "schedule", "schedules", "scheduled", "scheduling", "appointment",
        "appointments", "slot", "slots",
    },
    {
        "long", "longer", "length", "duration", "durations", "minute", "minutes",
        "timing", "timings",
    },
    {
        "fee", "fees", "cost", "costs", "price", "prices", "pricing", "payment",
        "payments", "pay", "paid", "paying", "charge", "charges", "charged",
        "instalment", "instalments", "installment", "installments", "emi", "emis",
        "quarterly",
    },
    {"refund", "refunds", "refunded", "refunding", "money", "back", "reimburse",
     "reimbursed", "reimbursement", "reimbursements"},
    {"roadmap", "roadmaps", "goal", "goals", "milestone", "milestones", "plan", "plans"},
    {
        "winter", "holiday", "holidays", "vacation", "vacations", "break", "breaks",
        "breaking",
    },
    {
        "pause", "paused", "pauses", "pausing", "stop", "stopped", "stopping",
        "halt", "halted", "suspend", "suspended", "suspension",
    },
    {
        "privacy", "private", "protect", "protected", "protection", "secure",
        "security", "safe", "confidential", "see", "view", "views", "access",
        "accessed",
    },
    {"contact", "reach", "reached", "reaching", "message", "messages", "messaging"},
    {"download", "downloads", "install", "installing", "installed", "installation", "app", "apps"},
]

_EXPANSIONS: dict[str, frozenset[str]] = {}
for _group in _SYNONYM_GROUPS:
    _stems = frozenset(_stem(word) for word in _group)
    for _stemmed in _stems:
        _EXPANSIONS[_stemmed] = _stems


def _tokens(text: str) -> list[str]:
    words = _TOKEN_RE.findall(str(text).lower().replace("’", "'"))
    out = []
    for word in words:
        if word in _STOPWORDS or len(word) < 2:
            continue
        out.append(_stem(word))
    return out


def _alternatives(token: str) -> frozenset[str]:
    return _EXPANSIONS.get(token, frozenset((token,)))


def _contains_sequence(haystack: list[str], needle: list[str]) -> bool:
    if not needle or len(needle) > len(haystack):
        return False
    width = len(needle)
    return any(haystack[i : i + width] == needle for i in range(len(haystack) - width + 1))


def _score(query_tokens: list[str], faq) -> float | None:
    question_tokens = _tokens(faq.question)
    answer_tokens = _tokens(faq.answer)
    question_set = set(question_tokens)
    answer_set = set(answer_tokens) | question_set

    score = 0.0
    matched = 0
    matched_in_question = 0
    for token in query_tokens:
        alternatives = _alternatives(token)
        if alternatives & question_set:
            matched += 1
            matched_in_question += 1
            score += 3.0
        elif alternatives & answer_set:
            matched += 1
            score += 1.0

    coverage = matched / len(query_tokens)
    # At least one query word must occur in the FAQ's question, and the query
    # must be mostly covered; a stray shared word in a long answer is not enough.
    if matched_in_question == 0 or coverage < 0.6:
        return None

    # Reward a contiguous phrase run and an exact (stopword-stripped) question match.
    if len(query_tokens) >= 2 and _contains_sequence(question_tokens, query_tokens):
        score += 2.0
    if query_tokens == question_tokens:
        score += 0.5
    return score


def search_faqs(query: str, faqs: list, limit: int = 5) -> list:
    """Return up to `limit` relevant FAQs, most relevant first.

    `faqs` must already be filtered for the caller's audience.
    """
    query_tokens = _tokens(query)
    if not query_tokens:
        return []
    scored = []
    for faq in faqs:
        score = _score(query_tokens, faq)
        if score is not None:
            scored.append((score, faq))
    # Most relevant first; ties go to the most recently updated, then faq_id.
    scored.sort(key=lambda pair: pair[1].faq_id)
    scored.sort(key=lambda pair: pair[1].updated_at, reverse=True)
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [faq for _, faq in scored[:limit]]
