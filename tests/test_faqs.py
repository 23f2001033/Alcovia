"""search_faqs: the right entry first, only current policies, nothing when the FAQs have no answer."""
import pytest

from .conftest import err, ok


def first(call, query, caller="P001", role="parent"):
    results = ok(call(caller, role, "search_faqs", query=query))["results"]
    return results[0]["faq_id"] if results else None


@pytest.mark.parametrize("query,expected", [
    ("how long is a mentor session", "F004"),
    ("How do I reschedule a session?", "F017"),
    ("can we move Thursday's session", "F017"),
    ("what is the refund policy", "F018"),
    ("can I get my money back", "F018"),
    ("my brother also wants to join, any discount?", "F015"),
    ("are there sessions during the Christmas holidays", "F016"),
    ("how do I pay the fees", "F014"),
    ("who can see my data", "F019"),
    ("what happens if I miss a session", "F005"),
    ("can we pause the programme for exams", "F011"),
    ("can I change my mentor", "F010"),
    ("when are workshops", "F009"),
    ("what time is whatsapp support", "F022"),
])
def test_common_questions_find_the_right_entry_first(call, query, expected):
    assert first(call, query) == expected


@pytest.mark.parametrize("query", ["How do I reschedule a session?", "reschedule rules", "what is the refund policy", "refund"])
def test_superseded_policies_are_never_returned(call, query):
    # F002 (24h, 2 a month) and F003 (30-day refund) were replaced by F017 and F018.
    ids = [r["faq_id"] for r in ok(call("C01", "coach", "search_faqs", query=query))["results"]]
    assert "F002" not in ids and "F003" not in ids


@pytest.mark.parametrize("query", ["what is the capital of France", "can I bring my dog to a session", "hello", "what is the wifi password"])
def test_questions_the_faqs_do_not_answer_return_nothing(call, query):
    assert ok(call("P001", "parent", "search_faqs", query=query))["results"] == []


def test_results_carry_their_update_date_and_no_internal_fields(call):
    result = ok(call("ST004", "teen", "search_faqs", query="mentor session length"))["results"][0]
    assert set(result) == {"faq_id", "question", "answer", "updated_at"}


def test_blank_query_is_invalid_request(call):
    err(call("P001", "parent", "search_faqs", query="   "), "invalid_request")
    err(call("P001", "parent", "search_faqs"), "invalid_request")
