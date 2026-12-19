"""Two requests racing for the same limit must not both win.

Today FastAPI runs our async route on one event loop, so HTTP requests are already
handled one at a time. The lock is what keeps that true if the service ever moves to
threaded workers, so it is tested directly with threads. The check is slowed down to
widen the gap between "check the rules" and "make the change", where a race would hit.
"""
import contextlib
import threading
import time

from app import rules, tools

from .conftest import ok

# ST006 (P004) has S003, S004, S036 upcoming. After two moves, one reschedule is left this month.
FREE_SLOTS = [f"2026-12-{day}T{hour}:00:00+05:30" for day in (26, 27, 28, 29) for hour in (12, 13)]


def race(store, monkeypatch):
    for session, when in [("S003", "2026-12-23T18:00:00+05:30"), ("S004", "2026-12-24T18:00:00+05:30")]:
        ok(tools.call(store, "reschedule_session", {"caller_id": "P004", "role": "parent", "args": {"session_id": session, "new_datetime": when}}))
    real_check = rules.check_reschedule

    def slow_check(*args):
        real_check(*args)
        time.sleep(0.05)

    monkeypatch.setattr(rules, "check_reschedule", slow_check)
    results, start = [], threading.Barrier(len(FREE_SLOTS))

    def attempt(when):
        start.wait()
        results.append(tools.call(store, "reschedule_session", {"caller_id": "P004", "role": "parent", "args": {"session_id": "S036", "new_datetime": when}}))

    threads = [threading.Thread(target=attempt, args=(when,)) for when in FREE_SLOTS]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return sum(r["ok"] for r in results)


def test_only_one_of_eight_parallel_requests_gets_the_last_reschedule(store, monkeypatch):
    assert race(store, monkeypatch) == 1
    assert store.reschedules_this_month("ST006") == 3
    assert len(store.log_path.read_text(encoding="utf-8").splitlines()) == 3


def test_without_the_lock_the_race_is_real(store, monkeypatch):
    # Proves the test above can fail: remove the lock and several requests slip past the limit.
    store.lock = contextlib.nullcontext()
    assert race(store, monkeypatch) > 1


def test_parallel_escalations_get_unique_ids(store):
    ids = []

    def escalate():
        result = tools.call(store, "escalate_to_coach", {"caller_id": "P009", "role": "parent", "args": {"student_id": "ST009", "reason": "other", "summary": "x"}})
        ids.append(result["data"]["task"]["task_id"])

    threads = [threading.Thread(target=escalate) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(ids)) == 20
