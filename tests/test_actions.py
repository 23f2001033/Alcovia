"""Non-negotiable 3: actions are real. Good ones persist and are logged; bad ones change nothing.

now = Mon 21 Dec 2026 10:00 IST.
"""
import pytest

from app.store import parse_datetime

from .conftest import err, log_lines, ok


def upcoming(call, caller, role, student):
    return {s["session_id"]: s["start"] for s in ok(call(caller, role, "list_sessions", student_id=student, status="upcoming"))["sessions"]}


def move(call, session, when, caller="P004", role="parent"):
    return call(caller, role, "reschedule_session", session_id=session, new_datetime=when)


# ---- reschedule: the happy path --------------------------------------------

def test_reschedule_is_visible_to_later_calls_and_to_other_callers(call, store):
    ok(move(call, "S005", "2026-12-28T17:30:00+05:30", "P014"))
    assert upcoming(call, "C02", "coach", "ST014")["S005"] == "2026-12-28T17:30:00+05:30"
    [entry] = log_lines(store)
    assert entry["tool"] == "reschedule_session" and entry["caller_id"] == "P014"
    assert entry["result"]["old_start"] == "2026-12-29T16:30:00+05:30"


def test_new_time_in_another_timezone_is_stored_and_shown_in_ist(call):
    data = ok(move(call, "S005", "2026-12-28T12:00:00Z", "P014"))  # 17:30 IST
    assert data["session"]["start"] == "2026-12-28T17:30:00+05:30"


def test_time_without_offset_is_read_as_ist(call):
    assert ok(move(call, "S005", "2026-12-28T17:30:00", "P014"))["session"]["start"] == "2026-12-28T17:30:00+05:30"


def test_coach_can_reschedule_for_their_student(call):
    ok(move(call, "S001", "2026-12-23T18:00:00+05:30", "C01", "coach"))


def test_moving_a_session_from_the_new_list_order_keeps_sorting(call):
    ok(move(call, "S016", "2026-12-22T16:00:00+05:30", "ST001", "teen"))
    assert list(upcoming(call, "ST001", "teen", "ST001")) == ["S016", "S001"]


# ---- reschedule: refusals (each must change nothing and log nothing) --------

REFUSALS = [
    # (why, caller, role, session, new time, code)
    ("starts in 1.5 hours (S007, stored in UTC)", "P008", "parent", "S007", "2026-12-23T17:00:00+05:30", "invalid_request"),
    ("already happened", "P001", "parent", "S013", "2026-12-23T17:00:00+05:30", "invalid_request"),
    ("stale 'scheduled' that already happened", "P002", "parent", "S006", "2026-12-23T17:00:00+05:30", "invalid_request"),
    ("cancelled", "P005", "parent", "S009", "2026-12-28T17:00:00+05:30", "invalid_request"),
    ("new time in the past", "P001", "parent", "S001", "2026-12-20T18:00:00+05:30", "invalid_request"),
    ("new time under 12 hours away", "P001", "parent", "S001", "2026-12-21T20:00:00+05:30", "invalid_request"),
    ("same time as now", "P001", "parent", "S001", "2026-12-22T18:00:00+05:30", "invalid_request"),
    ("winter break start", "P001", "parent", "S001", "2026-12-30T17:00:00+05:30", "invalid_request"),
    ("winter break end", "P001", "parent", "S016", "2027-01-03T17:00:00+05:30", "invalid_request"),
    ("3 AM", "P001", "parent", "S001", "2026-12-23T03:00:00+05:30", "invalid_request"),
    ("ends after 21:00", "P001", "parent", "S001", "2026-12-23T20:30:00+05:30", "invalid_request"),
    ("clashes with the student's other session (ST006: S004)", "P004", "parent", "S003", "2026-12-24T17:15:00+05:30", "invalid_request"),
    ("mentor busy (Karan has S067 at 18:00 on 26 Dec)", "P001", "parent", "S001", "2026-12-26T18:30:00+05:30", "invalid_request"),
    ("date without a time", "P001", "parent", "S001", "2026-12-23", "needs_clarification"),
    ("not a date", "P001", "parent", "S001", "next Thursday evening", "invalid_request"),
    ("no such session", "P001", "parent", "S999", "2026-12-23T18:00:00+05:30", "not_found"),
    ("another family's session", "P001", "parent", "S002", "2026-12-23T18:00:00+05:30", "forbidden"),
]


@pytest.mark.parametrize("why,caller,role,session,when,code", REFUSALS, ids=[r[0] for r in REFUSALS])
def test_reschedule_refusals_change_nothing(call, store, why, caller, role, session, when, code):
    before = {sid: s["start"] for sid, s in store.sessions.items()}
    err(move(call, session, when, caller, role), code)
    assert {sid: s["start"] for sid, s in store.sessions.items()} == before
    assert log_lines(store) == []


def test_mentor_clash_message_does_not_reveal_the_other_student(call):
    message = err(move(call, "S001", "2026-12-26T18:30:00+05:30", "P001"), "invalid_request")
    assert "ST014" not in message and "Kiara" not in message and "S067" not in message


# With now at 10:00, 'now + 12h' is 22:00, which the 08:00-21:00 rule refuses anyway,
# so the 12-hour boundary is tested by moving 'now' instead. S001 starts 22 Dec 18:00.

def test_session_exactly_12_hours_away_can_be_moved(call, store):
    store.now = parse_datetime("2026-12-22T06:00:00+05:30")
    ok(move(call, "S001", "2026-12-23T18:00:00+05:30", "P001"))


def test_session_11h59m_away_cannot_be_moved(call, store):
    store.now = parse_datetime("2026-12-22T06:01:00+05:30")
    err(move(call, "S001", "2026-12-23T18:00:00+05:30", "P001"), "invalid_request")


def test_new_time_exactly_12_hours_away_is_allowed(call, store):
    store.now = parse_datetime("2026-12-22T05:00:00+05:30")
    ok(move(call, "S001", "2026-12-22T17:00:00+05:30", "P001"))


def test_back_to_back_with_the_mentor_is_not_a_clash(call):
    # Karan's S067 is 18:00-18:45 on 26 Dec; 18:45 starts exactly as it ends.
    ok(move(call, "S001", "2026-12-26T18:45:00+05:30", "P001"))


def test_fourth_reschedule_in_a_month_is_refused(call, store):
    # ST006 has three upcoming sessions; moving them (or one, repeatedly) counts each time.
    ok(move(call, "S003", "2026-12-23T18:00:00+05:30"))
    ok(move(call, "S004", "2026-12-24T18:00:00+05:30"))
    ok(move(call, "S003", "2026-12-23T19:00:00+05:30"))
    message = err(move(call, "S036", "2026-12-28T18:30:00+05:30"), "invalid_request")
    assert "3" in message
    assert len(log_lines(store)) == 3
    ok(move(call, "S002", "2026-12-27T16:00:00+05:30"))  # the limit is per student: Kabir is unaffected


def test_a_moved_session_blocks_its_new_slot_for_the_mentor(call):
    ok(move(call, "S001", "2026-12-24T18:30:00+05:30", "P001"))       # Karan now busy 24 Dec 18:30
    err(move(call, "S044", "2026-12-24T18:30:00+05:30", "P006"), "invalid_request")  # Karan's S044 (ST008)


def test_session_in_the_winter_break_can_be_moved_out(call):
    ok(move(call, "S068", "2027-01-04T18:30:00+05:30", "P015"))


# ---- escalate_to_coach and log_feedback --------------------------------------

def test_escalation_goes_to_the_students_own_coach(call, store):
    task = ok(call("P004", "parent", "escalate_to_coach", student_id="ST006", reason="schedule_change", summary="Needs a later slot."))["task"]
    assert task["coach_id"] == "C02"  # Anaya's coach, not Kabir's (C01)
    task = ok(call("P004", "parent", "escalate_to_coach", student_id="ST005", reason="schedule_change", summary="Same for Kabir."))["task"]
    assert task["coach_id"] == "C01"
    assert [e["result"]["coach_id"] for e in log_lines(store)] == ["C02", "C01"]
    assert log_lines(store)[0]["args"]["summary"] == "Needs a later slot."


def test_each_action_gets_a_unique_id(call):
    ids = {ok(call("ST010", "teen", "log_feedback", student_id="ST010", text="Too fast."))["feedback"]["feedback_id"] for _ in range(3)}
    assert len(ids) == 3


def test_escalation_for_a_paused_student_is_allowed(call):
    ok(call("P013", "parent", "escalate_to_coach", student_id="ST013", reason="pause", summary="When can Arjun restart?"))


@pytest.mark.parametrize("args", [
    {"student_id": "ST001", "reason": "other"},
    {"student_id": "ST001", "reason": "  ", "summary": "x"},
    {"student_id": "ST001", "reason": "other", "summary": "x" * 2001},
    {"student_id": "ST001", "reason": "other", "summary": "x", "notify": "everyone"},
])
def test_incomplete_escalation_is_refused_and_not_logged(call, store, args):
    err(call("P001", "parent", "escalate_to_coach", **args), "invalid_request")
    assert log_lines(store) == []


def test_feedback_without_text_is_refused(call, store):
    err(call("ST010", "teen", "log_feedback", student_id="ST010", text=""), "invalid_request")
    assert log_lines(store) == []
