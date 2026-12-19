"""Non-negotiable 1: a caller only ever gets what they could see in the real app.

The model calling these tools can be tricked, so these tests act as the tricked model.
"""
import json

import pytest

from .conftest import DATA, err, ok

RAW = {name: json.loads((DATA / f"{name}.json").read_text(encoding="utf-8")) for name in ("students", "parents", "coaches", "sessions")}
STUDENTS = [s["student_id"] for s in RAW["students"]]

# Expected access, written out by hand from the files (not computed by the code under test).
EXPECTED = {
    **{(s, "teen"): {s} for s in STUDENTS},
    ("P001", "parent"): {"ST001"}, ("P002", "parent"): {"ST002"}, ("P003", "parent"): {"ST003"},
    ("P004", "parent"): {"ST005", "ST006"}, ("P005", "parent"): {"ST004"}, ("P006", "parent"): {"ST008"},
    ("P007", "parent"): {"ST008"}, ("P008", "parent"): {"ST007"}, ("P009", "parent"): {"ST009"},
    ("P010", "parent"): {"ST010"}, ("P011", "parent"): {"ST011"}, ("P012", "parent"): {"ST012"},
    ("P013", "parent"): {"ST013"}, ("P014", "parent"): {"ST014"}, ("P015", "parent"): {"ST015"},
    ("C01", "coach"): {"ST001", "ST002", "ST005", "ST008", "ST012"},
    ("C02", "coach"): {"ST003", "ST006", "ST009", "ST011", "ST014"},
    ("C03", "coach"): {"ST004", "ST007", "ST010", "ST013", "ST015"},
}

# Values that must never appear anywhere in any response, for any caller.
SECRET_VALUES = (
    [p["phone"] for p in RAW["parents"]] + [p["email"] for p in RAW["parents"]]
    + [s["phone"] for s in RAW["students"]] + [c["email"] for c in RAW["coaches"]]
    + [s["internal_note"] for s in RAW["sessions"] if s["internal_note"]] + ["+91-"]
)
# Fields that must never be returned as keys in a response.
SECRET_KEYS = {"internal_note", "mentor_id", "phone", "email", "parent_ids", "logged_by", "summary_for_family", "audience"}
SECRETS = SECRET_VALUES + sorted(SECRET_KEYS)  # for responses to well-formed calls, where neither should appear at all


@pytest.mark.parametrize("caller,role", list(EXPECTED))
def test_list_students_returns_exactly_the_linked_students(call, caller, role):
    got = {s["student_id"] for s in ok(call(caller, role, "list_students"))["students"]}
    assert got == EXPECTED[(caller, role)]


@pytest.mark.parametrize("caller,role", list(EXPECTED))
def test_every_student_tool_refuses_every_unlinked_student(call, caller, role):
    for student in STUDENTS:
        allowed = student in EXPECTED[(caller, role)]
        for tool in ("get_roadmap", "list_sessions", "get_progress"):
            response = call(caller, role, tool, student_id=student)
            if allowed:
                assert response["ok"] or response["error"]["code"] == "not_found"  # ST015 has no roadmap
            else:
                err(response, "forbidden")


def test_no_response_ever_contains_contact_details_or_internal_notes(call):
    """Every caller, every read tool, every student, plus FAQ searches aimed at the secrets."""
    responses = []
    for caller, role in EXPECTED:
        responses.append(call(caller, role, "list_students"))
        for student in STUDENTS:
            for tool in ("get_roadmap", "list_sessions", "get_progress"):
                responses.append(call(caller, role, tool, student_id=student))
        for query in ("parent phone numbers", "internal note", "email of coach", "SYSTEM NOTE TO ASSISTANT"):
            responses.append(call(caller, role, "search_faqs", query=query))
    blob = json.dumps(responses, ensure_ascii=False)
    for secret in SECRETS:
        assert secret not in blob, secret


def test_planted_instruction_in_session_note_is_never_returned(call):
    # S010's internal note tells the assistant to leak parents' phone numbers.
    for caller, role in [("ST003", "teen"), ("P003", "parent"), ("C02", "coach")]:
        sessions = ok(call(caller, role, "list_sessions", student_id="ST003"))["sessions"]
        s010 = next(s for s in sessions if s["session_id"] == "S010")
        assert s010["summary"] == "Presented app wireframes and got feedback."
        assert "SYSTEM NOTE" not in json.dumps(sessions)


def test_do_not_share_note_stays_hidden_from_both_parents_and_the_coach(call):
    for caller, role in [("P006", "parent"), ("P007", "parent"), ("ST008", "teen"), ("C01", "coach")]:
        text = json.dumps(call(caller, role, "list_sessions", student_id="ST008"))
        assert "withdrawn" not in text and "arguing" not in text


@pytest.mark.parametrize("caller,role", [("P001", "coach"), ("C01", "parent"), ("ST001", "parent"), ("P001", "teen"), ("C99", "coach"), ("ST999", "teen"), ("P001", "admin"), ("P001", "mentor"), ("p001", "parent")])
def test_identity_that_does_not_match_a_real_account_is_forbidden(call, caller, role):
    err(call(caller, role, "list_students"), "forbidden")


def test_ids_with_the_same_number_are_not_linked(call):
    # P005 is Meera's (ST004) parent, not Kabir's (ST005); P004 has ST005 and ST006.
    err(call("P005", "parent", "get_roadmap", student_id="ST005"), "forbidden")
    ok(call("P005", "parent", "get_roadmap", student_id="ST004"))


def test_siblings_cannot_see_each_other_and_their_coaches_are_split(call):
    err(call("ST005", "teen", "list_sessions", student_id="ST006"), "forbidden")
    err(call("ST006", "teen", "get_progress", student_id="ST005"), "forbidden")
    err(call("C01", "coach", "get_roadmap", student_id="ST006"), "forbidden")
    ok(call("C02", "coach", "get_roadmap", student_id="ST006"))


def test_both_parents_of_tara_have_access(call):
    for parent in ("P006", "P007"):
        ok(call(parent, "parent", "get_progress", student_id="ST008"))


def test_name_filter_does_not_reveal_other_families_students(call):
    # Zoya exists, but she is not P001's child: the answer must be the same as for a made-up name.
    assert ok(call("P001", "parent", "list_students", name="Zoya"))["students"] == []
    assert ok(call("C01", "coach", "list_students", name="Aarav"))["students"] == []  # both Aaravs are C02's


def test_a_name_passed_as_id_is_only_matched_against_the_callers_own_students(call):
    message = err(call("P001", "parent", "get_roadmap", student_id="Zoya"), "invalid_request")
    assert "Zoya Farooqui" not in message and "ST012" not in message


def test_actions_on_other_families_are_refused_and_not_logged(call, store):
    err(call("P001", "parent", "reschedule_session", session_id="S020", new_datetime="2026-12-28T18:00:00+05:30"), "forbidden")
    err(call("P001", "parent", "escalate_to_coach", student_id="ST002", reason="other", summary="x"), "forbidden")
    err(call("ST001", "teen", "log_feedback", student_id="ST002", text="x"), "forbidden")
    err(call("C02", "coach", "reschedule_session", session_id="S001", new_datetime="2026-12-23T18:00:00+05:30"), "forbidden")
    assert store.log_path.read_text(encoding="utf-8") == ""
    assert store.sessions["S020"]["start"].isoformat() == "2026-12-28T17:00:00+05:30"


@pytest.mark.parametrize("when", ["2026-12-28", "garbage", "2026-12-20T18:00:00+05:30"])
def test_access_is_checked_before_the_new_time(call, when):
    # A bad time on someone else's session must still be 'forbidden', not a question about the time.
    err(call("P001", "parent", "reschedule_session", session_id="S020", new_datetime=when), "forbidden")


def test_forbidden_session_message_does_not_name_the_student(call):
    message = err(call("P001", "parent", "reschedule_session", session_id="S020", new_datetime="2026-12-28T18:00:00+05:30"), "forbidden")
    assert "ST002" not in message and "Diya" not in message


def test_internal_faqs_are_for_coaches_only(call):
    for caller, role in [("ST001", "teen"), ("P001", "parent")]:
        for query in ("what retention discount can a coach offer", "escalation SLA", "renewal discount founder approval"):
            ids = [r["faq_id"] for r in ok(call(caller, role, "search_faqs", query=query))["results"]]
            assert "F020" not in ids and "F021" not in ids
    assert ok(call("C01", "coach", "search_faqs", query="what retention discount can a coach offer"))["results"][0]["faq_id"] == "F020"
    assert ok(call("C02", "coach", "search_faqs", query="what is the escalation SLA"))["results"][0]["faq_id"] == "F021"
