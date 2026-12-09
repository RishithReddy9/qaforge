"""A small public front door for QAForge's release gate (NOT part of QAForge; added by this kit for safety).

Why: QAForge's API has no login. Only the two gate endpoints check QAFORGE_GATE_TOKEN; everything else (approving bugs,
changing connections, reading runs) is open to anyone who can reach the port. So never put QAForge's port 8000 on the internet.
This front exposes ONLY what GitHub's runners need and refuses everything else:

    POST /api/gate/evaluate     (needs the gate token)
    GET  /api/gate/check        (needs the gate token)
    GET  /health                (no token; only says whether QAForge answers)

Run (from the kit folder, in any Python 3.12+ venv that has fastapi, uvicorn and httpx):
    set QAFORGE_GATE_TOKEN=<the same token as in QAForge's .env>
    set QAFORGE_UPSTREAM=http://127.0.0.1:8000
    python -m uvicorn tools.gate_front:app --host 127.0.0.1 --port 8001
Then tunnel port 8001 (not 8000). It refuses to start without a token.
"""
from __future__ import annotations

import hmac
import os

import httpx
from fastapi import FastAPI, Request, Response

UPSTREAM = os.getenv("QAFORGE_UPSTREAM", "http://127.0.0.1:8000").rstrip("/")
TOKEN = os.getenv("QAFORGE_GATE_TOKEN", "")
if len(TOKEN) < 16:
    raise RuntimeError("Set QAFORGE_GATE_TOKEN to a random string of at least 16 characters before starting the gate front.")

ALLOWED = {("POST", "/api/gate/evaluate"), ("GET", "/api/gate/check"), ("GET", "/health")}
MAX_BODY = 3_000_000                       # bytes; the collector's JSON is normally far smaller
FORWARD = {"content-type", "authorization", "x-qaforge-gate-token", "x-qaforge-user"}

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def _token_ok(request: Request) -> bool:
    given = request.headers.get("authorization", "").removeprefix("Bearer ").strip() or request.headers.get("x-qaforge-gate-token", "")
    return hmac.compare_digest(given, TOKEN)


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
async def front(path: str, request: Request) -> Response:
    p = "/" + path
    if (request.method, p) not in ALLOWED:
        return Response("not found", status_code=404)
    if p != "/health" and not _token_ok(request):
        return Response('{"detail":"gate token missing or wrong"}', status_code=401, media_type="application/json")
    body = await request.body()
    if len(body) > MAX_BODY:
        return Response("payload too large", status_code=413)
    headers = {k: v for k, v in request.headers.items() if k.lower() in FORWARD}
    try:
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.request(request.method, UPSTREAM + p, params=dict(request.query_params), content=body, headers=headers)
    except httpx.HTTPError as e:
        return Response(f'{{"detail":"QAForge did not answer: {type(e).__name__}"}}', status_code=502, media_type="application/json")
    if p == "/health":
        return Response('{"status":"ok","qaforge":"reachable"}' if r.status_code == 200 else '{"status":"down"}',
                        status_code=200 if r.status_code == 200 else 502, media_type="application/json")
    return Response(r.content, status_code=r.status_code, media_type=r.headers.get("content-type", "application/json"))
