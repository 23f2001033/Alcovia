"""HTTP layer only: routes, JSON parsing, the response envelope. No business rules here.

Every tool result is HTTP 200, success or refusal: the brief makes `ok` the signal,
and a client that throws on 4xx would hide the error message from the model.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import tools
from .store import Store

ROOT = Path(__file__).resolve().parent.parent


def create_app(store: Store | None = None) -> FastAPI:
    store = store or Store(
        Path(os.environ.get("ALCOVIA_DATA_DIR", ROOT / "data")),
        Path(os.environ.get("ALCOVIA_ACTIONS_LOG", ROOT / "actions_log.jsonl")),
    )
    app = FastAPI(title="Alcovia assistant tools", docs_url=None, redoc_url=None)
    app.state.store = store

    @app.get("/tools")
    def list_tools():
        return {"tools": tools.catalogue()}

    @app.post("/reset")
    def reset():
        store.reset()
        return {"ok": True, "data": {"reset": True}}

    @app.post("/tools/{name}")
    async def call_tool(name: str, request: Request):
        try:
            body = json.loads(await request.body())
        except (ValueError, UnicodeDecodeError):
            result = {"ok": False, "error": {"code": "invalid_request", "message": "The body must be valid JSON."}}
        else:
            result = tools.call(store, name, body)
        return JSONResponse(result)

    return app


app = create_app()
