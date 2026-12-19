"""In-memory dataset with normalisation, dedupe and reset support.

The JSON files in data/ are never modified. Mutable state (session times,
reschedule history, action ids, the action log) lives in Store and is cleared
by reset().
"""

from __future__ import annotations

import copy
import json
import re
import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .timeutil import format_instant, parse_instant, parse_log_date, parse_meta_now


def clean_display_name(raw: str) -> str:
    """Trim, collapse whitespace and title-case a name (' aarav khanna' -> 'Aarav Khanna')."""
    return " ".join(str(raw).split()).title()


@dataclass
class Student:
    student_id: str
    name: str
    grade: int
    coach_id: str
    parent_ids: tuple[str, ...]
    status: str
    joined_on: str
    phone: str  # never returned by any tool


@dataclass
class Parent:
    parent_id: str
    name: str
    student_ids: tuple[str, ...]
    phone: str
    email: str


@dataclass
class Coach:
    coach_id: str
    name: str
    email: str
    student_ids: tuple[str, ...]


@dataclass
class Session:
    session_id: str
    student_id: str
    mentor_id: str
    mentor_name: str
    type: str
    start: datetime
    duration_min: int
    raw_status: str
    internal_note: str  # private: never returned by any tool
    summary: str | None  # family-facing summary, None when blank
    tz: object = field(repr=False, default=None)

    def start_text(self) -> str:
        return format_instant(self.start, self.tz)

    def effective_status(self, now: datetime) -> str:
        """Resolve a stale 'scheduled' row that the notes confirm already happened."""
        if self.raw_status == "scheduled" and self.start <= now:
            note = self.internal_note.lower()
            if self.summary or "happened" in note:
                return "completed"
        return self.raw_status

    def bucket(self, now: datetime) -> str | None:
        """'upcoming', 'past', or None (e.g. a cancelled future session)."""
        status = self.effective_status(now)
        if status == "scheduled" and self.start > now:
            return "upcoming"
        if self.start <= now:
            return "past"
        return None

    def public_dict(self, now: datetime) -> dict:
        return {
            "session_id": self.session_id,
            "student_id": self.student_id,
            "type": self.type,
            "mentor_name": self.mentor_name,
            "start": self.start_text(),
            "duration_min": self.duration_min,
            "status": self.effective_status(now),
            "summary": self.summary,
        }


@dataclass
class ProgressEntry:
    log_id: str
    student_id: str
    date: date
    text: str


@dataclass
class Faq:
    faq_id: str
    question: str
    answer: str
    category: str
    updated_at: str
    audience: str


@dataclass
class Dataset:
    now: datetime
    tz: object
    now_text: str
    students: dict[str, Student]
    parents: dict[str, Parent]
    coaches: dict[str, Coach]
    sessions: dict[str, Session]
    roadmaps: dict[str, dict]
    progress: list[ProgressEntry]
    faqs: list[Faq]  # active, superseded duplicates removed
    faqs_superseded: list[Faq]

    def session_list(self) -> list[Session]:
        return list(self.sessions.values())


def _read_json(path: Path):
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def load_dataset(data_dir: Path) -> Dataset:
    data_dir = Path(data_dir)
    meta = _read_json(data_dir / "meta.json")
    now, tz = parse_meta_now(meta["now"])
    now_text = format_instant(now, tz)

    students: dict[str, Student] = {}
    for raw in _read_json(data_dir / "students.json"):
        sid = str(raw["student_id"]).strip().upper()
        students[sid] = Student(
            student_id=sid,
            name=clean_display_name(raw["name"]),
            grade=int(raw["grade"]),
            coach_id=str(raw["coach_id"]).strip().upper(),
            parent_ids=tuple(str(p).strip().upper() for p in raw.get("parent_ids", [])),
            status=str(raw.get("status", "")).strip(),
            joined_on=str(raw.get("joined_on", "")),
            phone=str(raw.get("phone", "")),
        )

    parents: dict[str, Parent] = {}
    for raw in _read_json(data_dir / "parents.json"):
        pid = str(raw["parent_id"]).strip().upper()
        parents[pid] = Parent(
            parent_id=pid,
            name=clean_display_name(raw["name"]),
            student_ids=tuple(str(s).strip().upper() for s in raw.get("student_ids", [])),
            phone=str(raw.get("phone", "")),
            email=str(raw.get("email", "")),
        )

    coaches: dict[str, Coach] = {}
    for raw in _read_json(data_dir / "coaches.json"):
        cid = str(raw["coach_id"]).strip().upper()
        coaches[cid] = Coach(
            coach_id=cid,
            name=clean_display_name(raw["name"]),
            email=str(raw.get("email", "")),
            student_ids=tuple(str(s).strip().upper() for s in raw.get("student_ids", [])),
        )

    # Sessions: rows can repeat; the first occurrence of a session_id wins.
    sessions: dict[str, Session] = {}
    for raw in _read_json(data_dir / "sessions.json"):
        sid = str(raw["session_id"]).strip().upper()
        if sid in sessions:
            continue
        start = parse_instant(raw["start"], tz)
        summary = raw.get("summary_for_family")
        summary = summary.strip() if isinstance(summary, str) else ""
        note = raw.get("internal_note")
        sessions[sid] = Session(
            session_id=sid,
            student_id=str(raw["student_id"]).strip().upper(),
            mentor_id=str(raw.get("mentor_id", "")).strip().upper(),
            mentor_name=str(raw.get("mentor_name", "")).strip(),
            type=str(raw.get("type", "")).strip(),
            start=start,
            duration_min=int(raw["duration_min"]),
            raw_status=str(raw.get("status", "")).strip().lower(),
            internal_note=note.strip() if isinstance(note, str) else "",
            summary=summary or None,
            tz=tz,
        )

    roadmaps: dict[str, dict] = {}
    for raw in _read_json(data_dir / "roadmaps.json"):
        sid = str(raw["student_id"]).strip().upper()
        roadmaps[sid] = copy.deepcopy(raw)

    progress: list[ProgressEntry] = []
    for raw in _read_json(data_dir / "progress_logs.json"):
        progress.append(
            ProgressEntry(
                log_id=str(raw["log_id"]).strip(),
                student_id=str(raw["student_id"]).strip().upper(),
                date=parse_log_date(raw["date"]),
                text=str(raw["text"]),
            )
        )
    progress.sort(key=lambda entry: (entry.date, entry.log_id))

    # FAQs: identical questions represent one evolving answer. Only the most
    # recently updated version is active; stale conflicting versions are kept
    # aside for transparency but never returned by search.
    raw_faqs = _read_json(data_dir / "faqs.json")
    newest_by_question: dict[str, tuple[int, Faq]] = {}
    for index, raw in enumerate(raw_faqs):
        faq = Faq(
            faq_id=str(raw["faq_id"]).strip(),
            question=str(raw["question"]).strip(),
            answer=str(raw["answer"]).strip(),
            category=str(raw.get("category", "")).strip().lower(),
            updated_at=str(raw["updated_at"]).strip(),
            audience=str(raw.get("audience", "all")).strip().lower(),
        )
        key = re.sub(r"[^a-z0-9]+", " ", faq.question.lower()).strip()
        current = newest_by_question.get(key)
        if current is None or (faq.updated_at, index) > (current[1].updated_at, current[0]):
            newest_by_question[key] = (index, faq)
    active_ids = {faq.faq_id for _, faq in newest_by_question.values()}
    faqs = [
        Faq(
            faq_id=str(raw["faq_id"]).strip(),
            question=str(raw["question"]).strip(),
            answer=str(raw["answer"]).strip(),
            category=str(raw.get("category", "")).strip().lower(),
            updated_at=str(raw["updated_at"]).strip(),
            audience=str(raw.get("audience", "all")).strip().lower(),
        )
        for raw in raw_faqs
        if str(raw["faq_id"]).strip() in active_ids
    ]
    faqs_superseded = [
        Faq(
            faq_id=str(raw["faq_id"]).strip(),
            question=str(raw["question"]).strip(),
            answer=str(raw["answer"]).strip(),
            category=str(raw.get("category", "")).strip().lower(),
            updated_at=str(raw["updated_at"]).strip(),
            audience=str(raw.get("audience", "all")).strip().lower(),
        )
        for raw in raw_faqs
        if str(raw["faq_id"]).strip() not in active_ids
    ]

    return Dataset(
        now=now,
        tz=tz,
        now_text=now_text,
        students=students,
        parents=parents,
        coaches=coaches,
        sessions=sessions,
        roadmaps=roadmaps,
        progress=progress,
        faqs=faqs,
        faqs_superseded=faqs_superseded,
    )


class Store:
    """Owns the loaded dataset and all mutable state for one running service."""

    def __init__(self, data_dir: Path, log_path: Path):
        self.data_dir = Path(data_dir)
        self.log_path = Path(log_path)
        self.lock = threading.RLock()
        self._load()

    # ---- lifecycle -----------------------------------------------------
    def _load(self) -> None:
        self.dataset = load_dataset(self.data_dir)
        # Reschedules performed since load/reset: one entry per successful action.
        self.reschedule_history: list[dict] = []
        self.task_seq = 0
        self.feedback_seq = 0
        self._recover_counters()

    def reset(self) -> None:
        """Restore the original dataset, counters and an empty action log."""
        with self.lock:
            self._load()
            self.task_seq = 0
            self.feedback_seq = 0
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("w", encoding="utf-8"):
                pass

    def _recover_counters(self) -> None:
        """Continue ids from an existing log so ids stay unique across restarts."""
        if not self.log_path.exists():
            return
        try:
            with self.log_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    result = entry.get("result") or {}
                    task_id = (result.get("task") or {}).get("task_id", "")
                    feedback_id = (result.get("feedback") or {}).get("feedback_id", "")
                    self.task_seq = max(self.task_seq, _trailing_int(task_id))
                    self.feedback_seq = max(self.feedback_seq, _trailing_int(feedback_id))
        except OSError:
            pass

    def reschedules_in_month(self, student_id: str) -> int:
        """Successful reschedules for this student in the month of 'now'."""
        now = self.dataset.now
        return sum(
            1
            for entry in self.reschedule_history
            if entry["student_id"] == student_id
            and (entry["at"].year, entry["at"].month) == (now.year, now.month)
        )

    # ---- action log ----------------------------------------------------
    def append_action(self, tool: str, caller, args: dict, result: dict) -> None:
        """Record one successful action. Caller must hold the store lock."""
        entry = {
            "timestamp": self.dataset.now_text,
            "tool": tool,
            "caller_id": caller.id,
            "role": caller.role,
            "args": args,
            "result": result,
        }
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            fh.flush()


def _trailing_int(value: str) -> int:
    match = re.search(r"(\d+)$", value or "")
    return int(match.group(1)) if match else 0
