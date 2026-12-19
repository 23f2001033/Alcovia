"""Who may act for which student. The only place that decides access; every tool calls it.

A caller can act for a student only if both sides of the link agree:
- teen:   the caller is that student
- parent: the parent lists the student AND the student lists the parent
- coach:  the coach lists the student AND the student's coach_id is the coach
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .errors import ToolError, quote
from .store import Store, normalise_id

STUDENT_ID = re.compile(r"ST\d+", re.ASCII)  # "ST００1" (full-width digits) is not an ID


@dataclass(frozen=True)
class Caller:
    caller_id: str
    role: str
    student_ids: tuple[str, ...]


def authenticate(store: Store, caller_id, role) -> Caller:
    if not isinstance(caller_id, str) or not isinstance(role, str) or not caller_id or not role:
        raise ToolError("invalid_request", "The request needs 'caller_id' and 'role' as non-empty strings.")
    students = store.students
    if role == "teen":
        known = caller_id in students
        ids = {caller_id} if known else set()
    elif role == "parent":
        known = caller_id in store.parents
        ids = {s for s in store.parents.get(caller_id, []) if caller_id in students.get(s, {}).get("parent_ids", [])}
    elif role == "coach":
        known = caller_id in store.coaches
        ids = {s for s in store.coaches.get(caller_id, []) if students.get(s, {}).get("coach_id") == caller_id}
    else:
        raise ToolError("forbidden", f"Unknown role '{quote(role)}'. Only teen, parent and coach accounts can use these tools.")
    if not known:
        raise ToolError("forbidden", f"There is no {role} account '{quote(caller_id)}'. The identity comes from the logged-in app; a tool call cannot change it.")
    return Caller(caller_id, role, tuple(sorted(ids)))


def _describe(store: Store, ids) -> str:
    return ", ".join(f"{s} ({store.students[s]['name']})" for s in ids)


def resolve_student(store: Store, caller: Caller, raw) -> dict:
    """Turn a student_id argument into a student record this caller may act for, or raise."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if len(caller.student_ids) > 1:
            raise ToolError("needs_clarification", f"Which student? This user can act for: {_describe(store, caller.student_ids)}. Ask the user, then pass that student_id.")
        raise ToolError("invalid_request", f"'student_id' is required. This user can act for: {_describe(store, caller.student_ids)}.")
    student_id = normalise_id(raw)
    if not STUDENT_ID.fullmatch(student_id):
        # The model passed a name. Match it only against this caller's own students, and never pick one.
        wanted = " ".join(raw.lower().split())
        matches = [s for s in caller.student_ids if wanted in store.students[s]["name"].lower()]
        if len(matches) > 1:
            raise ToolError("needs_clarification", f"'{quote(raw)}' matches more than one student: {_describe(store, matches)}. Ask the user which one they mean.")
        hint = f" Did you mean {_describe(store, matches)}?" if matches else " Call list_students to find the ID."
        raise ToolError("invalid_request", f"'student_id' must be an ID like 'ST001', not a name.{hint}")
    if student_id not in store.students:
        raise ToolError("not_found", f"There is no student with id {quote(student_id)}.")
    if student_id not in caller.student_ids:
        raise ToolError("forbidden", f"This user cannot access student {student_id}. Do not try other IDs; this user can act for: {_describe(store, caller.student_ids)}.")
    return store.students[student_id]


def resolve_session(store: Store, caller: Caller, raw: str) -> dict:
    session = store.sessions.get(normalise_id(raw))
    if session is None:
        raise ToolError("not_found", f"There is no session with id {quote(normalise_id(raw))}. Use list_sessions to find session IDs.")
    if session["student_id"] not in caller.student_ids:
        raise ToolError("forbidden", f"This user cannot access session {session['session_id']}.")
    return session
