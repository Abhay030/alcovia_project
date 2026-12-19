"""Tool definitions served by GET /tools.

These are written for the model that reads them to choose a tool and fill its
arguments. Names and requirements match the handlers in tools.py; the test
suite asserts the two stay in sync.
"""

from __future__ import annotations

import copy

_STUDENT_ID = {
    "type": "string",
    "description": "Student id from list_students, for example 'ST001'.",
}
_SESSION_ID = {
    "type": "string",
    "description": "Session id from list_sessions, for example 'S001'.",
}

_DEFINITIONS = [
    {
        "name": "list_students",
        "description": (
            "List the students the caller may act for: a teen gets only themselves, a parent gets "
            "their own child or children, and a coach gets the students assigned to them. Call this "
            "first when you need a student_id or need to turn a name into an id. The optional `name` "
            "filter is case-insensitive and partial ('Anaya' or 'Sethi' works); every word of the "
            "filter must appear in the student's name, in any order. Returns "
            "`{students: [{student_id, name, grade, coach_id, status}]}` sorted by student_id. "
            "Paused students are included with status 'paused'. A filter that matches nobody returns "
            "an empty list, not an error. Students outside the returned list are not this caller's "
            "to access; never guess or reuse an id you saw elsewhere. Errors: invalid_request (name "
            "is not a string), forbidden (caller_id is not a recognised account for role)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Optional full or partial name to filter by, e.g. 'Anaya' or 'Sethi'.",
                }
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_roadmap",
        "description": (
            "Get a student's roadmap: goals, each with milestones, their status and due date. Use "
            "for questions such as 'what is left on the roadmap?', 'which goals are in progress?' or "
            "'when is the next milestone due?'. The caller must be linked to the student (the "
            "student, one of their parents, or their assigned coach); anyone else gets forbidden "
            "with no details about the student. Returns "
            "`{student_id, updated_at, goals: [{goal_id, title, milestones: [{milestone_id, title, "
            "status, due_date}]}]}`. Milestone status values are 'done', 'in_progress' and "
            "'not_started' exactly as recorded on the roadmap; do not infer completion from dates "
            "or progress-log entries. A student with no roadmap yet returns not_found, not an empty "
            "roadmap. Errors: invalid_request (missing student_id), forbidden, not_found."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"student_id": _STUDENT_ID},
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_sessions",
        "description": (
            "List a student's sessions, sorted earliest first. `status='upcoming'` returns only "
            "future sessions whose status is 'scheduled'. `status='past'` returns sessions whose "
            "start time is at or before now, including ones whose sheet still said 'scheduled' (only "
            "reported as 'completed' when the mentor's notes confirm it happened). Omit `status` to "
            "get every session, including cancelled ones; a cancelled future session appears only "
            "when status is omitted and must not be described as upcoming. Start times are always "
            "returned in programme time (Asia/Kolkata, +05:30). Each session is `{session_id, "
            "student_id, type, mentor_name, start, duration_min, status, summary}` where `summary` is "
            "the family-facing summary or null; private mentor notes are never included. To move an "
            "upcoming session use reschedule_session. Errors: invalid_request (missing student_id or "
            "status other than 'upcoming'/'past'), forbidden, not_found."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": _STUDENT_ID,
                "status": {
                    "type": "string",
                    "enum": ["upcoming", "past"],
                    "description": "Optional filter. Omit to return every session, including cancelled ones.",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_progress",
        "description": (
            "Get a student's dated progress-log entries, earliest first. Use for questions like "
            "'how is she progressing?' or 'what happened in November?'. Both `from` and `to` are "
            "optional, inclusive YYYY-MM-DD dates on the programme calendar (Asia/Kolkata); omit "
            "either for an open-ended range. Returns `{entries: [{log_id, student_id, date, text}]}` "
            "with dates normalised to YYYY-MM-DD and no staff identifiers. A student with no entries "
            "returns an empty list. Progress entries are informal notes and can disagree with the "
            "roadmap (for example, a note saying a milestone is still pending while the roadmap says "
            "done); report what each source says and do not silently pick one as the truth. Errors: "
            "invalid_request (date not YYYY-MM-DD, impossible date, or from later than to), "
            "forbidden, not_found."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": _STUDENT_ID,
                "from": {
                    "type": "string",
                    "format": "date",
                    "description": "Optional inclusive start date, YYYY-MM-DD, e.g. '2026-11-01'.",
                },
                "to": {
                    "type": "string",
                    "format": "date",
                    "description": "Optional inclusive end date, YYYY-MM-DD, e.g. '2026-12-21'.",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_faqs",
        "description": (
            "Search Alcovia's programme FAQs and return up to five relevant entries, most relevant "
            "first: `{results: [{faq_id, question, answer, updated_at}]}`. Use for general questions "
            "about the programme, sessions and reschedule rules, payments and refunds, workshops, "
            "the app, progress reporting and privacy that are not about one student's records. Pass "
            "the user's question as plain text in `query`. Only the most recently updated version of "
            "each question is searchable, so conflicting older answers never appear; `updated_at` is "
            "when the answer was last changed. Teens and parents receive public FAQs only; internal "
            "FAQs (for example coach retention discounts and escalation SLAs) are returned only when "
            "role is 'coach'. If `results` is empty, say you could not find an answer instead of "
            "inventing policy. Errors: invalid_request (missing or empty query), forbidden "
            "(unrecognised caller)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The user's question or keywords, e.g. 'how long is a mentor session'.",
                    "minLength": 1,
                }
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reschedule_session",
        "description": (
            "Move one upcoming scheduled session to a new date and time. On success returns "
            "`{session: {session_id, student_id, type, mentor_name, start, duration_min, status, "
            "summary}}` and the new time is immediately visible to later tool calls. The caller must "
            "be linked to the session's student; anyone else gets forbidden. `new_datetime` must be "
            "a full ISO 8601 date-time with an explicit timezone offset, for example "
            "'2026-12-28T17:30:00+05:30'; a UTC 'Z' time is accepted and converted to programme time "
            "(Asia/Kolkata). The tool refuses with invalid_request when: the session is not upcoming "
            "and scheduled (completed, cancelled or already started); it starts less than 12 hours "
            "from now (at least 12 hours' notice is required); the new time is in the past or is the "
            "same as the current start; the new time falls in the winter break, 30 December to 3 "
            "January inclusive (IST); the student has already used the limit of 3 reschedules this "
            "month; or the new time overlaps, even partially, another upcoming scheduled session for "
            "the same student or the same mentor (back-to-back sessions are allowed). If "
            "`new_datetime` is date-only, has no timezone, or is not ISO 8601, the tool returns "
            "needs_clarification: ask the user for the exact date, time and timezone; do not guess. "
            "Errors: invalid_request, needs_clarification, forbidden, not_found."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "session_id": _SESSION_ID,
                "new_datetime": {
                    "type": "string",
                    "format": "date-time",
                    "description": (
                        "New start as ISO 8601 with an explicit offset, e.g. "
                        "'2026-12-28T17:30:00+05:30'. Ask the user if the time or timezone is unclear."
                    ),
                },
            },
            "required": ["session_id", "new_datetime"],
            "additionalProperties": False,
        },
    },
    {
        "name": "escalate_to_coach",
        "description": (
            "Create a task for the student's assigned coach so a human follows up. Use this when "
            "the user wants something these tools cannot do themselves: a mentor change, a "
            "scheduling problem reschedule_session cannot solve, a progress or wellbeing concern, a "
            "complaint that needs the coach, or an explicit request to 'tell my coach' or 'escalate "
            "this'. Arguments: `student_id`; `reason`, a short label such as 'mentor_change', "
            "'schedule_conflict', 'progress_concern' or 'other'; and `summary`, a clear factual "
            "paragraph the coach can act on, including what the user wants. The coach is looked up "
            "from the student record, so no coach id is passed. Returns `{task: {task_id, "
            "student_id, coach_id, reason}}`. This records a task only: it does not notify or book "
            "anything, so tell the user their coach has a task to follow up. The caller must be "
            "linked to the student. Errors: invalid_request (missing or empty reason/summary), "
            "forbidden, not_found."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": _STUDENT_ID,
                "reason": {
                    "type": "string",
                    "description": "Short snake_case label, e.g. 'mentor_change', 'schedule_conflict', 'progress_concern', 'other'.",
                    "minLength": 1,
                },
                "summary": {
                    "type": "string",
                    "description": "Clear factual summary for the coach: what happened and what the user wants.",
                    "minLength": 1,
                },
            },
            "required": ["student_id", "reason", "summary"],
            "additionalProperties": False,
        },
    },
    {
        "name": "log_feedback",
        "description": (
            "Record feedback or a complaint about the programme from a student, parent or coach, "
            "for example about a workshop, a mentor, a session or the app. Arguments: `student_id` "
            "and `text`, the feedback in the user's own words (non-empty). Returns "
            "`{feedback: {feedback_id, student_id}}`. This only stores the feedback for the team; it "
            "does not send a message or create a coach task. If the user wants the coach to act, use "
            "escalate_to_coach instead or as well. The caller must be linked to the student. Errors: "
            "invalid_request (missing or empty text), forbidden, not_found."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": _STUDENT_ID,
                "text": {
                    "type": "string",
                    "description": "The feedback or complaint in the user's own words.",
                    "minLength": 1,
                },
            },
            "required": ["student_id", "text"],
            "additionalProperties": False,
        },
    },
]


def tool_definitions() -> list[dict]:
    """Return a fresh copy of the tool list for GET /tools."""
    return copy.deepcopy(_DEFINITIONS)
