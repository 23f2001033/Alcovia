"""Loads the dataset, cleans it once, and holds the live state.

Every data problem found while reading the files is fixed here, so the tools
only ever see clean records. Fields that no tool returns (phone numbers,
emails, mentors' internal notes) are dropped on load: data we do not hold
cannot leak, whatever a later bug does.
"""
from __future__ import annotations

import json
import re
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))


def parse_datetime(text: str) -> datetime:
    """ISO 8601 text to an aware datetime in IST. No offset means IST, the programme's timezone."""
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def format_datetime(dt: datetime) -> str:
    return dt.astimezone(IST).isoformat()


_DMY = re.compile(r"(\d{2})/(\d{2})/(\d{4})")


def parse_log_date(text: str) -> date:
    """Progress logs mix YYYY-MM-DD with DD/MM/YYYY (L006 is 17/12/2026, so day comes first).
    Anything else raises at startup: a log we cannot date must not silently vanish from a range."""
    text = text.strip()
    match = _DMY.fullmatch(text)
    if match:
        day, month, year = map(int, match.groups())
        return date(year, month, day)
    return date.fromisoformat(text)


def clean_name(name: str) -> str:
    """ST011 is stored as ' aarav khanna'. Collapse spaces; capitalise names typed all in lower case."""
    name = " ".join(name.split())
    if name == name.lower():
        name = " ".join(word.capitalize() for word in name.split(" "))
    return name


def normalise_id(value: str) -> str:
    return value.strip().upper()


class Store:
    def __init__(self, data_dir: Path, log_path: Path):
        self.data_dir = Path(data_dir)
        self.log_path = Path(log_path)
        # Refused actions and forbidden reads: a tricked model leaves a trail here for review.
        # Kept apart so actions_log.jsonl holds exactly the successful actions the brief asks for.
        self.refusal_log_path = self.log_path.with_name("refusals_log.jsonl")
        self.lock = threading.RLock()
        self.reset()

    def _read(self, name: str):
        return json.loads((self.data_dir / f"{name}.json").read_text(encoding="utf-8"))

    def reset(self) -> None:
        """Back to the original files, with an empty action log. Also runs at startup."""
        with self.lock:
            self.now = parse_datetime(self._read("meta")["now"])
            self.students = {
                s["student_id"]: {
                    "student_id": s["student_id"],
                    "name": clean_name(s["name"]),
                    "grade": s["grade"],
                    "coach_id": s["coach_id"],
                    "parent_ids": list(s["parent_ids"]),
                    "status": s["status"],
                }
                for s in self._read("students")
            }
            self.parents = {p["parent_id"]: list(p["student_ids"]) for p in self._read("parents")}
            self.coaches = {c["coach_id"]: list(c["student_ids"]) for c in self._read("coaches")}
            self.roadmaps = {normalise_id(r["student_id"]): r for r in self._read("roadmaps")}
            self.sessions = self._load_sessions()
            self.progress = sorted(
                (
                    {
                        "log_id": log["log_id"],
                        "student_id": normalise_id(log["student_id"]),  # L010 says 'st003'
                        "date": parse_log_date(log["date"]),
                        "text": log["text"],
                    }
                    for log in self._read("progress_logs")
                ),
                key=lambda e: (e["date"], e["log_id"]),
            )
            self.faqs = _current_faqs(self._read("faqs"))
            self.actions: list[dict] = []
            self.refusals: list[dict] = []
            self._counters = {"T": 0, "FB": 0}
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self.log_path.write_text("", encoding="utf-8")
            self.refusal_log_path.write_text("", encoding="utf-8")

    def _load_sessions(self) -> dict[str, dict]:
        sessions: dict[str, dict] = {}
        for raw in self._read("sessions"):
            session = {
                "session_id": raw["session_id"],
                "student_id": normalise_id(raw["student_id"]),
                "mentor_id": raw["mentor_id"],
                "mentor_name": raw["mentor_name"],
                "type": raw["type"],
                "start": parse_datetime(raw["start"]),  # S007/S008 are in UTC ('Z')
                "duration_min": raw["duration_min"],
                "status": raw["status"],
                "summary": (raw.get("summary_for_family") or "").strip() or None,
            }
            ended = session["start"] + timedelta(minutes=session["duration_min"]) <= self.now
            if session["status"] == "scheduled" and ended and session["summary"]:
                # S006: the sheet was never updated, but a family summary proves the session happened.
                session["status"] = "completed"
            previous = sessions.get(session["session_id"])
            if previous is not None and previous != session:
                raise ValueError(f"Two different rows for session {session['session_id']}")
            sessions[session["session_id"]] = session  # S057 appears twice, identically
        return sessions

    # ---- actions -----------------------------------------------------------

    def new_id(self, prefix: str) -> str:
        self._counters[prefix] += 1
        return f"{prefix}-{self._counters[prefix]:04d}"

    def record_action(self, tool: str, caller, args: dict, result: dict) -> None:
        """Append to actions_log.jsonl first, so state never changes without a log line."""
        entry = {
            "seq": len(self.actions) + 1,
            "at": format_datetime(self.now),
            "tool": tool,
            "caller_id": caller.caller_id,
            "role": caller.role,
            "args": args,
            "result": result,
        }
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.actions.append(entry)

    def record_refusal(self, tool: str, body: dict, code: str, message: str) -> None:
        entry = {
            "seq": len(self.refusals) + 1,
            "at": format_datetime(self.now),
            "tool": tool,
            "caller_id": body.get("caller_id"),
            "role": body.get("role"),
            "args": body.get("args"),
            "code": code,
            "message": message,
        }
        with self.refusal_log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        self.refusals.append(entry)

    def reschedules_this_month(self, student_id: str) -> int:
        month = (self.now.year, self.now.month)
        return sum(
            1
            for a in self.actions
            if a["tool"] == "reschedule_session"
            and a["result"]["student_id"] == student_id
            and (parse_datetime(a["at"]).year, parse_datetime(a["at"]).month) == month
        )


def _current_faqs(faqs: list[dict]) -> list[dict]:
    """F002/F017 and F003/F018 are old and new versions of one question. Keep only the newest."""
    newest: dict[str, dict] = {}
    for faq in faqs:
        key = " ".join(re.findall(r"[a-z0-9]+", faq["question"].lower()))
        if key not in newest or faq["updated_at"] > newest[key]["updated_at"]:
            newest[key] = faq
    return sorted(newest.values(), key=lambda f: f["faq_id"])
