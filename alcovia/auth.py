"""Identity resolution and every access rule, in one place."""

from __future__ import annotations

from dataclasses import dataclass

from .errors import ToolError

ROLES = ("teen", "parent", "coach")


@dataclass(frozen=True)
class Caller:
    id: str
    role: str
    name: str
    student_ids: tuple[str, ...]


def normalize_id(value) -> str:
    return value.strip().upper() if isinstance(value, str) else ""


def resolve_caller(dataset, caller_id, role) -> Caller:
    """Turn (caller_id, role) into a Caller with the students it may act for.

    Missing or malformed identity fields are invalid_request; a well-formed
    identity that does not exist for the claimed role is forbidden.
    """
    if not isinstance(caller_id, str) or not caller_id.strip():
        raise ToolError("invalid_request", "caller_id is required and must be a non-empty string.")
    if not isinstance(role, str) or role.strip().lower() not in ROLES:
        raise ToolError("invalid_request", "role must be one of: teen, parent, coach.")

    role = role.strip().lower()
    cid = normalize_id(caller_id)

    if role == "teen":
        student = dataset.students.get(cid)
        if student is None:
            raise ToolError("forbidden", "This caller is not a recognised student account.")
        return Caller(cid, role, student.name, (student.student_id,))

    if role == "parent":
        parent = dataset.parents.get(cid)
        if parent is None:
            raise ToolError("forbidden", "This caller is not a recognised parent account.")
        linked = tuple(
            sorted(
                s.student_id
                for s in dataset.students.values()
                if parent.parent_id in s.parent_ids
            )
        )
        return Caller(cid, role, parent.name, linked)

    coach = dataset.coaches.get(cid)
    if coach is None:
        raise ToolError("forbidden", "This caller is not a recognised coach account.")
    assigned = tuple(
        sorted(s.student_id for s in dataset.students.values() if s.coach_id == coach.coach_id)
    )
    return Caller(cid, role, coach.name, assigned)


def require_student_access(dataset, caller: Caller, raw_student_id):
    """Return the Student only if the caller is linked to them."""
    if not isinstance(raw_student_id, str) or not raw_student_id.strip():
        raise ToolError(
            "invalid_request",
            "student_id is required. Call list_students to find the student's id.",
        )
    sid = normalize_id(raw_student_id)
    student = dataset.students.get(sid)
    if student is None:
        raise ToolError(
            "not_found",
            "No student exists with that id. Call list_students to see students you can act for.",
        )
    if sid not in caller.student_ids:
        raise ToolError("forbidden", "You are not allowed to access this student.")
    return student


def can_see_faq(caller: Caller, faq) -> bool:
    """Public FAQs are visible to everyone; internal FAQs only to coaches."""
    if faq.audience == "all":
        return True
    if faq.audience == "internal":
        return caller.role == "coach"
    return False
