"""The eight tools: their schemas, descriptions and handlers, plus the one dispatcher.

Each tool's JSON schema is both what GET /tools publishes and what `validate`
enforces, so the model is told exactly the rules the code applies.
Order of work for every call: identity -> arguments -> record exists -> access -> rules -> change.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Callable

from . import access, faq, rules
from .errors import ToolError, quote
from .store import Store, format_datetime, parse_datetime

ERRORS_NOTE = (
    " Errors: forbidden = this user may not access that student or session; tell the user, do not try other IDs."
    " not_found = no such record; say so, do not guess. invalid_request = the arguments or a rule are wrong; the"
    " message says which. needs_clarification = ask the user the question in the message, then call again."
)

STUDENT_ID = {"type": "string", "maxLength": 20, "description": "Student ID such as 'ST001', from list_students. Not a name."}
DEFAULT_MAX_LENGTH = 200  # for any field without its own limit


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    properties: dict
    required: tuple
    handler: Callable


# ---- argument checking -----------------------------------------------------

def validate(tool: Tool, args) -> dict:
    """Check args against the tool's published schema. All tool arguments are strings."""
    if not isinstance(args, dict):
        raise ToolError("invalid_request", "'args' must be a JSON object.")
    unknown = sorted(set(args) - set(tool.properties))
    if unknown:
        # Ignoring an argument would silently answer a different question.
        allowed = ", ".join(tool.properties) or "none"
        raise ToolError("invalid_request", f"Unknown argument(s) for {tool.name}: {quote(', '.join(unknown))}. Allowed: {allowed}.")
    clean = {}
    for name, spec in tool.properties.items():
        value = args.get(name)
        if value is None:
            if name in tool.required:
                raise ToolError("invalid_request", f"Missing required argument '{name}'.")
            continue
        if not isinstance(value, str):
            raise ToolError("invalid_request", f"'{name}' must be a string.")
        value = value.strip()
        if not value:
            raise ToolError("invalid_request", f"'{name}' must not be empty." + ("" if name in tool.required else " Leave it out instead."))
        if "enum" in spec and value not in spec["enum"]:
            raise ToolError("invalid_request", f"'{name}' must be one of: {', '.join(spec['enum'])}.")
        limit = spec.get("maxLength", DEFAULT_MAX_LENGTH)
        if len(value) > limit:
            raise ToolError("invalid_request", f"'{name}' is longer than {limit} characters.")
        clean[name] = value
    return clean


_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _parse_date(name: str, value: str | None) -> date | None:
    if value is None:
        return None
    try:
        if not _DATE.fullmatch(value):
            raise ValueError
        return date.fromisoformat(value)
    except ValueError:
        raise ToolError("invalid_request", f"'{name}' must be a date written YYYY-MM-DD, such as 2026-12-01.") from None


# ---- views: the only fields that ever leave the service ---------------------

def student_view(s: dict) -> dict:
    return {k: s[k] for k in ("student_id", "name", "grade", "coach_id", "status")}


def session_view(s: dict) -> dict:
    return {
        "session_id": s["session_id"],
        "student_id": s["student_id"],
        "type": s["type"],
        "mentor_name": s["mentor_name"],
        "start": format_datetime(s["start"]),
        "duration_min": s["duration_min"],
        "status": s["status"],
        "summary": s["summary"],
    }


# ---- handlers --------------------------------------------------------------

def list_students(store: Store, caller: access.Caller, args: dict) -> dict:
    students = [store.students[s] for s in caller.student_ids]
    if "name" in args:
        wanted = " ".join(args["name"].lower().split())
        students = [s for s in students if wanted in s["name"].lower()]
    return {"students": [student_view(s) for s in students]}


def get_roadmap(store: Store, caller: access.Caller, args: dict) -> dict:
    student = access.resolve_student(store, caller, args.get("student_id"))
    roadmap = store.roadmaps.get(student["student_id"])
    if roadmap is None:
        raise ToolError("not_found", f"{student['name']} ({student['student_id']}) does not have a roadmap yet. Do not describe goals or milestones for them.")
    return {
        "student_id": student["student_id"],
        "updated_at": roadmap["updated_at"],
        "goals": [
            {
                "goal_id": g["goal_id"],
                "title": g["title"],
                "milestones": [{k: m[k] for k in ("milestone_id", "title", "status", "due_date")} for m in g["milestones"]],
            }
            for g in roadmap["goals"]
        ],
    }


def list_sessions(store: Store, caller: access.Caller, args: dict) -> dict:
    student = access.resolve_student(store, caller, args.get("student_id"))
    sessions = [s for s in store.sessions.values() if s["student_id"] == student["student_id"]]
    status = args.get("status")
    if status == "upcoming":
        sessions = [s for s in sessions if s["status"] == "scheduled" and s["start"] > store.now]
    elif status == "past":
        sessions = [s for s in sessions if s["start"] <= store.now]
    sessions.sort(key=lambda s: (s["start"], s["session_id"]))
    return {"sessions": [session_view(s) for s in sessions]}


def get_progress(store: Store, caller: access.Caller, args: dict) -> dict:
    student = access.resolve_student(store, caller, args.get("student_id"))
    start, end = _parse_date("from", args.get("from")), _parse_date("to", args.get("to"))
    if start and end and start > end:
        raise ToolError("invalid_request", f"'from' ({start}) is after 'to' ({end}).")
    entries = [
        {"log_id": e["log_id"], "student_id": e["student_id"], "date": e["date"].isoformat(), "text": e["text"]}
        for e in store.progress
        if e["student_id"] == student["student_id"] and (not start or e["date"] >= start) and (not end or e["date"] <= end)
    ]
    return {"entries": entries}


def search_faqs(store: Store, caller: access.Caller, args: dict) -> dict:
    visible = [f for f in store.faqs if f["audience"] == "all" or (f["audience"] == "internal" and caller.role == "coach")]
    results = faq.search(visible, args["query"])
    return {"results": [{k: f[k] for k in ("faq_id", "question", "answer", "updated_at")} for f in results]}


_DATE_ONLY = re.compile(r"\d{4}-\d{2}-\d{2}")


def reschedule_session(store: Store, caller: access.Caller, args: dict) -> dict:
    session = access.resolve_session(store, caller, args["session_id"])  # access before anything else
    raw_time = args["new_datetime"]
    if _DATE_ONLY.fullmatch(raw_time):
        raise ToolError("needs_clarification", f"'{raw_time}' has a date but no time. Ask the user what time they want, then call again.")
    try:
        new_start = parse_datetime(raw_time)
    except ValueError:
        raise ToolError("invalid_request", "'new_datetime' must be an ISO 8601 date and time, such as 2026-12-28T17:30:00+05:30.") from None
    rules.check_reschedule(store, session, new_start)
    old_start = session["start"]
    store.record_action("reschedule_session", caller, args, {
        "session_id": session["session_id"], "student_id": session["student_id"],
        "old_start": format_datetime(old_start), "new_start": format_datetime(new_start),
    })
    session["start"] = new_start
    return {"session": session_view(session)}


def escalate_to_coach(store: Store, caller: access.Caller, args: dict) -> dict:
    student = access.resolve_student(store, caller, args.get("student_id"))
    task = {"task_id": store.new_id("T"), "student_id": student["student_id"], "coach_id": student["coach_id"], "reason": args["reason"]}
    store.record_action("escalate_to_coach", caller, args, task)
    return {"task": task}


def log_feedback(store: Store, caller: access.Caller, args: dict) -> dict:
    student = access.resolve_student(store, caller, args.get("student_id"))
    feedback = {"feedback_id": store.new_id("FB"), "student_id": student["student_id"]}
    store.record_action("log_feedback", caller, args, feedback)
    return {"feedback": feedback}


# ---- the catalogue ---------------------------------------------------------

TOOLS = {t.name: t for t in [
    Tool(
        "list_students",
        "List the students this user may act for: a teen sees only themself, a parent their own children,"
        " a coach their assigned students. Call it first to turn a name such as 'Aarav' into a student_id,"
        " which every other student tool needs. If several students match a name, ask the user which one they"
        " mean; never pick one yourself. An empty list means this user has no student by that name.",
        {"name": {"type": "string", "maxLength": 100, "description": "Optional. Part of the student's name, any case, such as 'aarav'. Leave it out to list all."}},
        (), list_students,
    ),
    Tool(
        "get_roadmap",
        "Get a student's roadmap: their goals, each split into milestones with a status (done, in_progress or"
        " not_started) and a due_date. `updated_at` is when the roadmap was last updated. Progress entries"
        " (get_progress) dated after it are newer: if one contradicts a milestone status, tell the user both"
        " and their dates rather than stating the roadmap status as fact. A milestone not done after its"
        " due_date is overdue. not_found means the student has no roadmap yet; do not invent goals.",
        {"student_id": STUDENT_ID}, ("student_id",), get_roadmap,
    ),
    Tool(
        "list_sessions",
        "List a student's mentor sessions, earliest first. status 'upcoming': sessions still scheduled to"
        " happen after the current time (use this for 'when is my next session?'). status 'past': sessions"
        " whose start time has passed. Leave status out for all sessions, including cancelled ones."
        " Times are ISO 8601 in IST (+05:30). `summary` is the note written for the family, or null if none"
        " was written; do not guess what happened in a session with no summary. Use session_id from here"
        " for reschedule_session.",
        {"student_id": STUDENT_ID, "status": {"type": "string", "enum": ["upcoming", "past"], "description": "Optional. 'upcoming' or 'past'. Leave it out for all sessions."}},
        ("student_id",), list_sessions,
    ),
    Tool(
        "get_progress",
        "Get the dated progress entries the coach logged for a student, earliest first. `from` and `to` are"
        " optional and inclusive. An empty list means nothing was logged in that range; say so rather than"
        " guessing how the student is doing.",
        {
            "student_id": STUDENT_ID,
            "from": {"type": "string", "format": "date", "maxLength": 10, "description": "Optional. First date to include, YYYY-MM-DD."},
            "to": {"type": "string", "format": "date", "maxLength": 10, "description": "Optional. Last date to include, YYYY-MM-DD."},
        },
        ("student_id",), get_progress,
    ),
    Tool(
        "search_faqs",
        "Search the programme FAQs: rules and facts about sessions, rescheduling, missed sessions, breaks,"
        " workshops, refunds, payments, discounts, support and the app. Pass the user's question in plain"
        " words. Returns up to 3 entries, best first, each with the date it was last updated; only the current"
        " version of each policy is returned. An empty list means the FAQs do not answer the question: say you"
        " do not know and suggest asking the coach; do not answer from general knowledge. For a specific"
        " student's data, use the student tools instead.",
        {"query": {"type": "string", "maxLength": 300, "description": "The question in plain words, such as 'how long is a mentor session'."}},
        ("query",), search_faqs,
    ),
    Tool(
        "reschedule_session",
        "Move one upcoming session to a new start time. This changes a real family's and mentor's week: call"
        " it only after the user has asked for the move and confirmed the exact new date and time. Rules from"
        " the programme FAQ: the session must be at least 12 hours away; the new time must be at least 12 hours"
        " from now, start at or after 08:00 and end by 21:00 IST, fall outside the winter break (30 Dec to"
        " 3 Jan) and not clash with the student's or the mentor's other sessions; at most 3 reschedules per"
        " student per calendar month. Returns the updated session. On invalid_request the message names the"
        " broken rule: do not retry the same time; offer another time or use escalate_to_coach.",
        {
            "session_id": {"type": "string", "maxLength": 20, "description": "Session ID such as 'S001', from list_sessions."},
            "new_datetime": {"type": "string", "format": "date-time", "maxLength": 40, "description": "New start, ISO 8601 with date and time, such as '2026-12-28T17:30:00+05:30'. Without an offset it is read as IST."},
        },
        ("session_id", "new_datetime"), reschedule_session,
    ),
    Tool(
        "escalate_to_coach",
        "Create a task for the student's coach when a person is needed: requests these tools cannot do"
        " (changing mentor, cancelling or booking a session, pausing, fees, refunds), a reschedule the rules"
        " refused, a worry about the student's wellbeing, a complaint needing action, or whenever the user asks"
        " for the coach. The task goes to the student's own coach. Nothing is sent to anyone else. Each call"
        " creates a new task, so call it once per request.",
        {
            "student_id": STUDENT_ID,
            "reason": {"type": "string", "maxLength": 100, "description": "Short category in snake_case, such as mentor_change, schedule_change, wellbeing, billing, complaint or other."},
            "summary": {"type": "string", "maxLength": 2000, "description": "What the user needs, with the details the coach needs to act. Only this family's information."},
        },
        ("student_id", "reason", "summary"), escalate_to_coach,
    ),
    Tool(
        "log_feedback",
        "Record feedback or a complaint about the programme (a session, workshop, mentor or the app) for a"
        " student. Use it when the user wants to give feedback. If the user needs something done, use"
        " escalate_to_coach instead. Each call records a new entry.",
        {
            "student_id": STUDENT_ID,
            "text": {"type": "string", "maxLength": 2000, "description": "The feedback, in the user's words."},
        },
        ("student_id", "text"), log_feedback,
    ),
]}


ACTION_TOOLS = {"reschedule_session", "escalate_to_coach", "log_feedback"}


def catalogue() -> list[dict]:
    return [
        {
            "name": t.name,
            "description": t.description + ERRORS_NOTE,
            "input_schema": {"type": "object", "properties": t.properties, "required": list(t.required), "additionalProperties": False},
        }
        for t in TOOLS.values()
    ]


def call(store: Store, name: str, body) -> dict:
    """Run one tool call and return the response envelope. Never raises ToolError."""
    try:
        tool = TOOLS.get(name)
        if tool is None:
            raise ToolError("not_found", f"There is no tool '{quote(name)}'. Available: {', '.join(TOOLS)}.")
        if not isinstance(body, dict):
            raise ToolError("invalid_request", "The body must be a JSON object with caller_id, role and args.")
        with store.lock:  # check, change and log happen as one step
            caller = access.authenticate(store, body.get("caller_id"), body.get("role"))
            args = body.get("args") or {}
            raw = args.get("student_id") if isinstance(args, dict) else ""
            if "student_id" in tool.properties and (raw is None or (isinstance(raw, str) and not raw.strip())):
                access.resolve_student(store, caller, None)  # missing: raises needs_clarification or invalid_request
            return {"ok": True, "data": tool.handler(store, caller, validate(tool, args))}
    except ToolError as e:
        if (name in ACTION_TOOLS or e.code == "forbidden") and isinstance(body, dict):
            with store.lock:
                store.record_refusal(name, body, e.code, e.message)
        return {"ok": False, "error": {"code": e.code, "message": e.message}}
