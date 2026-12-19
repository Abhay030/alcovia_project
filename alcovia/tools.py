"""Tool handlers and request dispatch.

Each handler receives (store, caller, args) and returns the `data` object of a
successful response. Refusals raise ToolError. Access checks always go through
auth.require_student_access / auth.resolve_caller.
"""

from __future__ import annotations

from datetime import timedelta

from .auth import can_see_faq, normalize_id, require_student_access, resolve_caller
from .errors import ToolError, ok
from .faq import search_faqs as rank_faqs
from .policy import (
    MAX_FEEDBACK_CHARS,
    MAX_REASON_CHARS,
    MAX_SUMMARY_CHARS,
    RESCHEDULE_NOTICE_HOURS,
    RESCHEDULES_PER_MONTH,
)
from .timeutil import in_winter_break, parse_date_arg, parse_user_datetime


# ---------------------------------------------------------------------------
# Read tools
# ---------------------------------------------------------------------------

def list_students(store, caller, args) -> dict:
    dataset = store.dataset
    name = args.get("name")
    if name is not None and not isinstance(name, str):
        raise ToolError("invalid_request", "name must be a string when provided.")
    query_tokens = (name or "").lower().split()

    students = []
    for sid in caller.student_ids:
        student = dataset.students[sid]
        if query_tokens:
            haystack = student.name.lower().split()
            # Every word of the query must appear in the student's name; order does not matter.
            if not all(any(q in word for word in haystack) for q in query_tokens):
                continue
        students.append(
            {
                "student_id": student.student_id,
                "name": student.name,
                "grade": student.grade,
                "coach_id": student.coach_id,
                "status": student.status,
            }
        )
    return {"students": students}


def get_roadmap(store, caller, args) -> dict:
    dataset = store.dataset
    student = require_student_access(dataset, caller, args.get("student_id"))
    roadmap = dataset.roadmaps.get(student.student_id)
    if roadmap is None:
        raise ToolError("not_found", "No roadmap has been created for this student yet.")
    goals = []
    for goal in roadmap.get("goals", []):
        goals.append(
            {
                "goal_id": goal["goal_id"],
                "title": goal["title"],
                "milestones": [
                    {
                        "milestone_id": m["milestone_id"],
                        "title": m["title"],
                        "status": m["status"],
                        "due_date": m["due_date"],
                    }
                    for m in goal.get("milestones", [])
                ],
            }
        )
    return {
        "student_id": student.student_id,
        "updated_at": roadmap["updated_at"],
        "goals": goals,
    }


def list_sessions(store, caller, args) -> dict:
    dataset = store.dataset
    now = dataset.now
    student = require_student_access(dataset, caller, args.get("student_id"))

    status = args.get("status")
    if status is not None and not isinstance(status, str):
        raise ToolError("invalid_request", "status must be 'upcoming', 'past', or omitted.")
    status = (status or "").strip().lower() or None
    if status not in (None, "upcoming", "past"):
        raise ToolError("invalid_request", "status must be 'upcoming', 'past', or omitted.")

    selected = []
    for session in dataset.session_list():
        if session.student_id != student.student_id:
            continue
        bucket = session.bucket(now)
        if status == "upcoming" and bucket != "upcoming":
            continue
        if status == "past" and bucket != "past":
            continue
        selected.append(session)
    selected.sort(key=lambda s: (s.start, s.session_id))
    return {"sessions": [s.public_dict(now) for s in selected]}


def _date_bound(args, key: str):
    raw = args.get(key)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if not isinstance(raw, str):
        raise ToolError("invalid_request", f"{key} must be a date in YYYY-MM-DD format.")
    try:
        return parse_date_arg(raw)
    except ValueError:
        raise ToolError("invalid_request", f"{key} must be a valid date in YYYY-MM-DD format.")


def get_progress(store, caller, args) -> dict:
    dataset = store.dataset
    student = require_student_access(dataset, caller, args.get("student_id"))
    date_from = _date_bound(args, "from")
    date_to = _date_bound(args, "to")
    if date_from and date_to and date_from > date_to:
        raise ToolError("invalid_request", "'from' must not be later than 'to'.")

    entries = []
    for entry in dataset.progress:  # already sorted by (date, log_id)
        if entry.student_id != student.student_id:
            continue
        if date_from and entry.date < date_from:
            continue
        if date_to and entry.date > date_to:
            continue
        entries.append(
            {
                "log_id": entry.log_id,
                "student_id": entry.student_id,
                "date": entry.date.isoformat(),
                "text": entry.text,
            }
        )
    return {"entries": entries}


def search_faqs(store, caller, args) -> dict:
    query = args.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ToolError("invalid_request", "query is required and must be non-empty text.")
    visible = [faq for faq in store.dataset.faqs if can_see_faq(caller, faq)]
    results = rank_faqs(query, visible)
    return {
        "results": [
            {
                "faq_id": faq.faq_id,
                "question": faq.question,
                "answer": faq.answer,
                "updated_at": faq.updated_at,
            }
            for faq in results
        ]
    }



# ---------------------------------------------------------------------------
# Action tools
# ---------------------------------------------------------------------------

def _required_text(args, key: str, max_chars: int) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ToolError("invalid_request", f"{key} is required and must be non-empty text.")
    value = value.strip()
    if len(value) > max_chars:
        raise ToolError("invalid_request", f"{key} is too long (maximum {max_chars} characters).")
    return value


def _overlaps(first_start, first_minutes: int, second_start, second_minutes: int) -> bool:
    """Half-open interval overlap: back-to-back sessions do not conflict."""
    first_end = first_start + timedelta(minutes=first_minutes)
    second_end = second_start + timedelta(minutes=second_minutes)
    return first_start < second_end and second_start < first_end


def reschedule_session(store, caller, args) -> dict:
    dataset = store.dataset
    now = dataset.now

    raw_session_id = args.get("session_id")
    if not isinstance(raw_session_id, str) or not raw_session_id.strip():
        raise ToolError(
            "invalid_request",
            "session_id is required. Call list_sessions to find the session's id.",
        )
    session = dataset.sessions.get(normalize_id(raw_session_id))
    if session is None:
        raise ToolError("not_found", "No session exists with that id.")
    if session.student_id not in caller.student_ids:
        raise ToolError("forbidden", "You are not allowed to change this session.")

    raw_datetime = args.get("new_datetime")
    if raw_datetime is None or (isinstance(raw_datetime, str) and not raw_datetime.strip()):
        raise ToolError(
            "invalid_request",
            "new_datetime is required, as ISO 8601 with a timezone offset "
            "(for example 2026-12-28T17:30:00+05:30).",
        )
    if not isinstance(raw_datetime, str):
        raise ToolError("invalid_request", "new_datetime must be an ISO 8601 date-time string.")
    try:
        new_start = parse_user_datetime(raw_datetime, dataset.tz)
    except ValueError as reason:
        raise ToolError(
            "needs_clarification",
            f"new_datetime is not an exact time because {reason}. Ask the user for the date, "
            "time and timezone, then call again with ISO 8601 such as 2026-12-28T17:30:00+05:30.",
        )

    effective = session.effective_status(now)
    if effective != "scheduled":
        raise ToolError(
            "invalid_request",
            f"Session {session.session_id} is {effective}, so it cannot be rescheduled. "
            "Only upcoming scheduled sessions can be moved.",
        )
    if session.start <= now:
        raise ToolError(
            "invalid_request",
            f"Session {session.session_id} is in the past, so it cannot be rescheduled.",
        )

    notice = session.start - now
    if notice < timedelta(hours=RESCHEDULE_NOTICE_HOURS):
        raise ToolError(
            "invalid_request",
            f"Sessions need at least {RESCHEDULE_NOTICE_HOURS} hours' notice to reschedule. "
            f"{session.session_id} starts at {session.start_text()}, which is too soon.",
        )

    if new_start <= now:
        raise ToolError("invalid_request", "The new time must be in the future.")
    if new_start == session.start:
        raise ToolError(
            "invalid_request",
            "The session is already scheduled at that time. Choose a different time.",
        )
    if in_winter_break(new_start.date()):
        raise ToolError(
            "invalid_request",
            "No sessions are held from 30 December to 3 January (winter break). "
            "Choose a time outside those dates.",
        )

    used = store.reschedules_in_month(session.student_id)
    if used >= RESCHEDULES_PER_MONTH:
        raise ToolError(
            "invalid_request",
            f"This student has already used the limit of {RESCHEDULES_PER_MONTH} "
            "reschedules for this month.",
        )

    for other in dataset.session_list():
        if other.session_id == session.session_id:
            continue
        if other.effective_status(now) != "scheduled" or other.start <= now:
            continue
        if not _overlaps(new_start, session.duration_min, other.start, other.duration_min):
            continue
        if other.student_id == session.student_id:
            raise ToolError(
                "invalid_request",
                "That time overlaps another upcoming session for this student. Choose a different time.",
            )
        if other.mentor_id and other.mentor_id == session.mentor_id:
            raise ToolError(
                "invalid_request",
                "That time overlaps another session already booked with this mentor. "
                "Choose a different time.",
            )

    old_start_text = session.start_text()
    session.start = new_start
    store.reschedule_history.append(
        {
            "at": now,
            "student_id": session.student_id,
            "session_id": session.session_id,
            "old_start": old_start_text,
            "new_start": session.start_text(),
            "by": caller.id,
        }
    )
    data = {"session": session.public_dict(now)}
    store.append_action("reschedule_session", caller, args, data)
    return data


def escalate_to_coach(store, caller, args) -> dict:
    student = require_student_access(store.dataset, caller, args.get("student_id"))
    reason = _required_text(args, "reason", MAX_REASON_CHARS)
    _required_text(args, "summary", MAX_SUMMARY_CHARS)

    store.task_seq += 1
    data = {
        "task": {
            "task_id": f"T-{store.task_seq:04d}",
            "student_id": student.student_id,
            "coach_id": student.coach_id,
            "reason": reason,
        }
    }
    store.append_action("escalate_to_coach", caller, args, data)
    return data


def log_feedback(store, caller, args) -> dict:
    student = require_student_access(store.dataset, caller, args.get("student_id"))
    _required_text(args, "text", MAX_FEEDBACK_CHARS)

    store.feedback_seq += 1
    data = {
        "feedback": {
            "feedback_id": f"FB-{store.feedback_seq:04d}",
            "student_id": student.student_id,
        }
    }
    store.append_action("log_feedback", caller, args, data)
    return data


# Registry filled in as tools are added.
HANDLERS = {
    "list_students": list_students,
    "get_roadmap": get_roadmap,
    "list_sessions": list_sessions,
    "get_progress": get_progress,
    "search_faqs": search_faqs,
    "reschedule_session": reschedule_session,
    "escalate_to_coach": escalate_to_coach,
    "log_feedback": log_feedback,
}


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

def execute(store, tool_name: str, body) -> dict:
    """Run one tool call and return the response envelope (never raises ToolError)."""
    try:
        with store.lock:
            handler = HANDLERS.get(tool_name)
            if handler is None:
                raise ToolError("not_found", f"There is no tool named '{tool_name}'. Call GET /tools for the list.")
            if not isinstance(body, dict):
                raise ToolError(
                    "invalid_request",
                    "Request body must be a JSON object with caller_id, role and args.",
                )
            caller = resolve_caller(store.dataset, body.get("caller_id"), body.get("role"))
            args = body.get("args", {})
            if args is None:
                args = {}
            if not isinstance(args, dict):
                raise ToolError("invalid_request", "args must be a JSON object.")
            data = handler(store, caller, args)
            return ok(data)
    except ToolError as error:
        return error.to_response()
