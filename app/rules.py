"""The reschedule policy, in one place.

The numbers come from the programme's own FAQ (newest versions only):
F017 - at least 12 hours' notice, at most 3 reschedules per student a month.
F016 - no sessions from 30 December to 3 January.
The 08:00-21:00 window is our own rule (see README): no policy covers it, and a
3 AM session is far more likely an AM/PM mistake than a real request.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from .errors import ToolError
from .store import Store, format_datetime

MIN_NOTICE = timedelta(hours=12)
MAX_RESCHEDULES_PER_MONTH = 3
DAY_START, DAY_END = time(8, 0), time(21, 0)


def in_winter_break(day: date) -> bool:
    return (day.month == 12 and day.day >= 30) or (day.month == 1 and day.day <= 3)


def _end(session: dict, start: datetime | None = None) -> datetime:
    return (start or session["start"]) + timedelta(minutes=session["duration_min"])


def check_reschedule(store: Store, session: dict, new_start: datetime) -> None:
    """Raise ToolError if moving `session` to `new_start` breaks any rule. Changes nothing."""
    now, sid = store.now, session["session_id"]
    student = store.students[session["student_id"]]

    def refuse(message: str):
        raise ToolError("invalid_request", message)

    # 1. Is the session itself movable?
    if session["status"] == "cancelled":
        refuse(f"Session {sid} was cancelled, so it cannot be moved. To book a new one, use escalate_to_coach.")
    if session["status"] != "scheduled" or session["start"] <= now:
        refuse(f"Session {sid} has already taken place, so it cannot be moved.")
    if student["status"] != "active":
        refuse(f"{student['name']}'s programme is {student['status']}, so sessions cannot be moved. Use escalate_to_coach.")
    if session["start"] - now < MIN_NOTICE:
        refuse(f"Session {sid} starts at {format_datetime(session['start'])}, less than 12 hours from now ({format_datetime(now)}). Sessions can only be moved with at least 12 hours' notice. Use escalate_to_coach if it is urgent.")
    if store.reschedules_this_month(student["student_id"]) >= MAX_RESCHEDULES_PER_MONTH:
        refuse(f"{student['name']} has already rescheduled {MAX_RESCHEDULES_PER_MONTH} sessions this month, the monthly limit. Use escalate_to_coach.")

    # 2. Is the new time acceptable?
    new_end = _end(session, new_start)
    if new_start == session["start"]:
        refuse(f"Session {sid} is already at {format_datetime(new_start)}. Nothing was changed.")
    if new_start - now < MIN_NOTICE:
        refuse(f"The new time must be at least 12 hours from now ({format_datetime(now)}).")
    if in_winter_break(new_start.date()):
        refuse("There are no sessions from 30 December to 3 January (winter break). Choose another date.")
    if new_start.time() < DAY_START or new_end.time() > DAY_END or new_end.date() != new_start.date():
        refuse(f"Sessions must start at or after 08:00 and end by 21:00 IST; this {session['duration_min']}-minute session would run {new_start:%H:%M}-{new_end:%H:%M}. Confirm the time with the user (AM or PM?).")

    # 3. Does it clash with anything?
    for other in store.sessions.values():
        if other["session_id"] == sid or other["status"] == "cancelled":
            continue
        if not (new_start < _end(other) and other["start"] < new_end):
            continue
        if other["student_id"] == student["student_id"]:
            refuse(f"{student['name']} already has session {other['session_id']} at {format_datetime(other['start'])}. Choose another time.")
        if other["mentor_id"] == session["mentor_id"]:
            refuse(f"The mentor, {session['mentor_name']}, is not available at that time. Choose another time.")
