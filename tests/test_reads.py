"""Read tools on the messy parts of the data. Non-negotiable 2: no wrong answer presented as right."""
from .conftest import err, ok


def sessions(call, caller, role, student, status=None):
    args = {"student_id": student} if status is None else {"student_id": student, "status": status}
    return ok(call(caller, role, "list_sessions", **args))["sessions"]


# ---- list_students --------------------------------------------------------

def test_name_with_stray_space_and_lower_case_is_cleaned_and_findable(call):
    found = ok(call("C02", "coach", "list_students", name="khanna"))["students"]
    assert [(s["student_id"], s["name"]) for s in found] == [("ST011", "Aarav Khanna")]


def test_two_aaravs_are_both_returned_never_one_guessed(call):
    found = ok(call("C02", "coach", "list_students", name="  AARAV "))["students"]
    assert [s["student_id"] for s in found] == ["ST003", "ST011"]


def test_a_name_instead_of_an_id_asks_which_student_when_ambiguous(call):
    message = err(call("C02", "coach", "get_roadmap", student_id="Aarav"), "needs_clarification")
    assert "ST003" in message and "ST011" in message


def test_a_unique_name_instead_of_an_id_is_still_refused_with_a_hint(call):
    message = err(call("P001", "parent", "get_roadmap", student_id="Ishaan"), "invalid_request")
    assert "ST001" in message


def test_parent_of_two_must_say_which_child(call):
    message = err(call("P004", "parent", "list_sessions", status="upcoming"), "needs_clarification")
    assert "ST005" in message and "ST006" in message
    err(call("P001", "parent", "list_sessions"), "invalid_request")  # one child: just a missing argument


def test_lower_case_student_id_argument_is_accepted(call):
    ok(call("ST001", "teen", "get_roadmap", student_id=" st001 "))


def test_unknown_student_is_not_found(call):
    err(call("C01", "coach", "get_roadmap", student_id="ST999"), "not_found")


def test_paused_student_is_still_visible_with_status(call):
    assert ok(call("P013", "parent", "list_students"))["students"][0]["status"] == "paused"


# ---- get_roadmap -----------------------------------------------------------

def test_student_without_a_roadmap_gets_not_found_not_an_empty_plan(call):
    message = err(call("P015", "parent", "get_roadmap", student_id="ST015"), "not_found")
    assert "roadmap" in message


def test_roadmap_carries_its_age_so_newer_progress_can_be_weighed(call):
    # ST002's roadmap (updated 1 Dec) says the prototype is done; L057 (18 Dec) says it is not.
    # We return the roadmap as stored with updated_at, and the newer entry is reachable via get_progress.
    roadmap = ok(call("P002", "parent", "get_roadmap", student_id="ST002"))
    assert roadmap["updated_at"] == "2026-12-01"
    m2 = roadmap["goals"][0]["milestones"][1]
    assert (m2["title"], m2["status"]) == ("Build the first prototype", "done")
    entries = ok(call("P002", "parent", "get_progress", student_id="ST002", **{"from": "2026-12-02"}))["entries"]
    assert entries[-1]["log_id"] == "L057"


# ---- list_sessions ---------------------------------------------------------

def test_duplicate_session_row_is_listed_once(call):
    ids = [s["session_id"] for s in sessions(call, "P012", "parent", "ST012")]
    assert ids.count("S057") == 1 and len(ids) == 4


def test_utc_session_today_is_upcoming_and_shown_in_ist(call):
    # S007 is stored as 06:00Z = 11:30 IST today, after 'now' (10:00 IST). String comparison gets this wrong.
    upcoming = sessions(call, "ST007", "teen", "ST007", "upcoming")
    assert upcoming[0]["session_id"] == "S007"
    assert upcoming[0]["start"] == "2026-12-21T11:30:00+05:30"


def test_utc_session_yesterday_is_past(call):
    past = sessions(call, "ST010", "teen", "ST010", "past")
    assert past[-1]["session_id"] == "S008" and past[-1]["start"] == "2026-12-20T18:00:00+05:30"


def test_stale_scheduled_session_is_past_and_completed(call):
    # S006 was on 15 Dec; the sheet still says 'scheduled' but it has a family summary.
    assert "S006" not in [s["session_id"] for s in sessions(call, "P002", "parent", "ST002", "upcoming")]
    s006 = next(s for s in sessions(call, "P002", "parent", "ST002", "past") if s["session_id"] == "S006")
    assert s006["status"] == "completed"


def test_cancelled_future_session_is_not_upcoming_but_is_listed_with_its_status(call):
    assert "S009" not in [s["session_id"] for s in sessions(call, "P005", "parent", "ST004", "upcoming")]
    assert "S009" not in [s["session_id"] for s in sessions(call, "P005", "parent", "ST004", "past")]
    s009 = next(s for s in sessions(call, "P005", "parent", "ST004") if s["session_id"] == "S009")
    assert s009["status"] == "cancelled"


def test_missing_family_summary_is_null_not_the_internal_note(call):
    s011 = next(s for s in sessions(call, "P009", "parent", "ST009") if s["session_id"] == "S011")
    assert s011["summary"] is None


def test_sessions_are_sorted_by_real_time_and_split_cleanly(call):
    for student, caller in [("ST007", "P008"), ("ST010", "P010"), ("ST001", "P001")]:
        everything = sessions(call, caller, "parent", student)
        starts = [s["start"] for s in everything]
        assert starts == sorted(starts)  # all IST now, so text order is time order
        upcoming = sessions(call, caller, "parent", student, "upcoming")
        past = sessions(call, caller, "parent", student, "past")
        assert not {s["session_id"] for s in upcoming} & {s["session_id"] for s in past}


def test_paused_student_has_no_upcoming_sessions(call):
    assert sessions(call, "P013", "parent", "ST013", "upcoming") == []


# ---- get_progress ----------------------------------------------------------

def test_day_first_dates_are_read_as_day_first_and_filtered_correctly(call):
    # L023 is '07/12/2026': 7 December, not 12 July.
    entries = ok(call("P004", "parent", "get_progress", student_id="ST006", **{"from": "2026-12-01", "to": "2026-12-31"}))["entries"]
    assert [(e["log_id"], e["date"]) for e in entries] == [("L023", "2026-12-07")]


def test_all_dates_are_returned_in_one_format_and_sorted(call):
    entries = ok(call("C02", "coach", "get_progress", student_id="ST011"))["entries"]
    assert [e["date"] for e in entries] == ["2026-10-28", "2026-11-09", "2026-11-17", "2026-11-28"]


def test_lower_case_student_id_in_a_log_still_belongs_to_the_student(call):
    entries = ok(call("P003", "parent", "get_progress", student_id="ST003"))["entries"]
    assert "L010" in [e["log_id"] for e in entries]
    assert all(e["student_id"] == "ST003" for e in entries)


def test_range_is_inclusive_on_both_ends(call):
    entries = ok(call("P012", "parent", "get_progress", student_id="ST012", **{"from": "2026-11-06", "to": "2026-12-17"}))["entries"]
    assert [e["log_id"] for e in entries] == ["L045", "L046", "L047", "L048"]


def test_empty_range_and_student_with_no_logs_return_an_empty_list(call):
    assert ok(call("P015", "parent", "get_progress", student_id="ST015"))["entries"] == []
    assert ok(call("P001", "parent", "get_progress", student_id="ST001", **{"from": "2027-01-01"}))["entries"] == []


def test_bad_or_reversed_dates_are_invalid_request(call):
    err(call("P001", "parent", "get_progress", student_id="ST001", **{"from": "01/11/2026"}), "invalid_request")
    err(call("P001", "parent", "get_progress", student_id="ST001", **{"from": "2026-02-30"}), "invalid_request")
    err(call("P001", "parent", "get_progress", student_id="ST001", **{"from": "2026-12-01", "to": "2026-11-01"}), "invalid_request")
