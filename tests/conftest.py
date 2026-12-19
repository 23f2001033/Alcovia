import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.store import Store

DATA = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture
def store(tmp_path):
    return Store(DATA, tmp_path / "actions_log.jsonl")


@pytest.fixture
def client(store):
    return TestClient(create_app(store))


@pytest.fixture
def call(client):
    """call('P001', 'parent', 'list_students', name='x') -> parsed response envelope."""
    def _call(caller_id, role, tool, **args):
        response = client.post(f"/tools/{tool}", json={"caller_id": caller_id, "role": role, "args": args})
        assert response.status_code == 200
        return response.json()
    return _call


def ok(response):
    assert response["ok"] is True, response
    return response["data"]


def err(response, code):
    assert response["ok"] is False, response
    assert response["error"]["code"] == code, response
    assert response["error"]["message"]
    return response["error"]["message"]


def log_lines(store):
    text = store.log_path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line]
