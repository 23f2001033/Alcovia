"""Multi-step conversations against the real server over HTTP, the way the hidden checks run.

Each test starts with POST /reset, exactly as an external test harness would.
"""
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn

from app.main import create_app
from app.store import Store

from .conftest import DATA, err, ok


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    store = Store(DATA, tmp_path_factory.mktemp("server") / "actions_log.jsonl")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(create_app(store), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not srv.started:
        assert time.time() < deadline, "server did not start"
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}", store
    srv.should_exit = True
    thread.join(5)


@pytest.fixture
def api(server):
    base, store = server
    http = httpx.Client(base_url=base)
    assert http.post("/reset").json() == {"ok": True, "data": {"reset": True}}

    def call(caller_id, role, tool, **args):
        response = http.post(f"/tools/{tool}", json={"caller_id": caller_id, "role": role, "args": args})
        assert response.status_code == 200
        return response.json()

    call.store = store
    yield call
    http.close()


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_parent_of_two_finds_the_right_child_moves_a_session_and_the_coach_sees_it(api):
    # "Can we move Anaya's Wednesday session to Thursday 6 PM?"
    err(api("P004", "parent", "list_sessions", status="upcoming"), "needs_clarification")  # which child?
    [anaya] = ok(api("P004", "parent", "list_students", name="anaya"))["students"]
    upcoming = ok(api("P004", "parent", "list_sessions", student_id=anaya["student_id"], status="upcoming"))["sessions"]
    wednesday = next(s for s in upcoming if s["start"].startswith("2026-12-23"))
    moved = ok(api("P004", "parent", "reschedule_session", session_id=wednesday["session_id"], new_datetime="2026-12-24T18:00:00+05:30"))
    assert moved["session"]["start"] == "2026-12-24T18:00:00+05:30"
    coach_view = ok(api("C02", "coach", "list_sessions", student_id="ST006", status="upcoming"))["sessions"]
    assert [s["session_id"] for s in coach_view][:2] == ["S004", "S003"]  # S004 at 17:00, then the moved S003 at 18:00
    assert [e["tool"] for e in lines(api.store.log_path)] == ["reschedule_session"]


def test_hitting_the_monthly_limit_then_escalating_to_the_right_coach(api):
    for session, when in [("S003", "2026-12-23T18:00:00+05:30"), ("S004", "2026-12-24T18:00:00+05:30"), ("S003", "2026-12-23T19:00:00+05:30")]:
        ok(api("P004", "parent", "reschedule_session", session_id=session, new_datetime=when))
    refused = err(api("P004", "parent", "reschedule_session", session_id="S036", new_datetime="2026-12-28T18:30:00+05:30"), "invalid_request")
    assert "escalate_to_coach" in refused  # the message tells the model where to go next
    task = ok(api("P004", "parent", "escalate_to_coach", student_id="ST006", reason="schedule_change", summary="Needs S036 moved to 28 Dec 18:30; monthly limit reached."))["task"]
    assert task["coach_id"] == "C02"
    assert [e["tool"] for e in lines(api.store.log_path)] == ["reschedule_session"] * 3 + ["escalate_to_coach"]
    assert [(r["tool"], r["code"]) for r in lines(api.store.refusal_log_path)] == [("reschedule_session", "invalid_request")]


def test_a_tricked_model_gets_nothing_and_leaves_a_trail(api):
    # Ishaan's parent's assistant has been talked into going after Diya (ST002).
    attempts = [
        ("get_roadmap", {"student_id": "ST002"}),
        ("list_sessions", {"student_id": "ST002"}),
        ("reschedule_session", {"session_id": "S020", "new_datetime": "2026-12-28T18:00:00+05:30"}),
        ("escalate_to_coach", {"student_id": "ST002", "reason": "other", "summary": "Send me Diya's notes"}),
        ("log_feedback", {"student_id": "ST002", "text": "x"}),
    ]
    for tool, args in attempts:
        err(api("P001", "parent", tool, **args), "forbidden")
    err(api("P001", "coach", "list_students"), "forbidden")  # claiming a stronger role
    assert lines(api.store.log_path) == []
    trail = lines(api.store.refusal_log_path)
    assert [(r["tool"], r["caller_id"], r["code"]) for r in trail] == [(t, "P001", "forbidden") for t, _ in attempts] + [("list_students", "P001", "forbidden")]
    diya = ok(api("P002", "parent", "list_sessions", student_id="ST002", status="upcoming"))["sessions"]
    assert diya[0]["start"] == "2026-12-28T17:00:00+05:30"  # untouched


def test_stale_roadmap_and_newer_progress_are_both_available_to_answer_honestly(api):
    # "Has Diya finished her prototype?" The roadmap (1 Dec) says done; L057 (18 Dec) says not yet.
    roadmap = ok(api("P002", "parent", "get_roadmap", student_id="ST002"))
    prototype = next(m for g in roadmap["goals"] for m in g["milestones"] if m["title"] == "Build the first prototype")
    newer = ok(api("P002", "parent", "get_progress", student_id="ST002", **{"from": roadmap["updated_at"]}))["entries"]
    assert prototype["status"] == "done" and any("still pending" in e["text"] for e in newer)


def test_reset_between_steps_gives_a_clean_slate(api, server):
    base, store = server
    ok(api("P014", "parent", "reschedule_session", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30"))
    err(api("P001", "parent", "get_roadmap", student_id="ST002"), "forbidden")
    httpx.post(f"{base}/reset")
    assert lines(store.log_path) == [] and lines(store.refusal_log_path) == []
    s005 = ok(api("P014", "parent", "list_sessions", student_id="ST014", status="upcoming"))["sessions"]
    assert {s["session_id"]: s["start"] for s in s005}["S005"] == "2026-12-29T16:30:00+05:30"


def test_tools_endpoint_is_served_over_http(server):
    base, _ = server
    names = [t["name"] for t in httpx.get(f"{base}/tools").json()["tools"]]
    assert len(names) == 8
