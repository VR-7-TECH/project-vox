import hmac
import sqlite3
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .config import Settings
from .demo import sample
from .engine import Desk
from .relay import attach
from .speech import MAX_BYTES, MIN_BYTES, Recognizer, low_contrast
from .store import Store, verify

ROOT = Path(__file__).parent / "static"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[0-9a-f]{16,24}$")
    kind: Literal["say", "pin", "approve", "interrupt", "quantity_key"]
    text: str = Field(default="", max_length=550)
    key: str = Field(pattern=r"^[\w-]{10,72}$")

    @model_validator(mode="after")
    def validate_data(self):
        if self.kind == "quantity_key" and not (
            self.text.isascii() and self.text.isdigit() and 1 <= len(self.text) <= 3
        ):
            raise ValueError("Invalid quantity")
        if self.kind in {"pin", "approve"} and not (
            self.text.isascii()
            and self.text.isdigit()
            and len(self.text) == (4 if self.kind == "pin" else 2)
        ):
            raise ValueError("Invalid keypad entry")
        return self


def dashboard_snapshot(desk, call):
    """Redact the operator copy only. Preserve the original event chain on disk."""
    result = desk.snapshot(call)
    for row in result["calls"]:
        if row["source"] == "Twilio":
            state = row["state"]
            state["approval_pending"] = bool(state.pop("code", ""))
            if row["id"] == result["chosen"]:
                for event in result["events"]:
                    # This includes superseded quotes and cancellation requests.
                    before, marker, _ = event["agent"].partition("To approve, press ")
                    if marker:
                        event["agent"] = before + "Keypad prompt hidden."
    return result


def create(cfg: Settings):
    desk = Desk(Store(cfg.db), cfg.pin)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.desk = desk
    rates = defaultdict(deque)
    recognizer = Recognizer() if cfg.mic else None

    def allow(domain, n):
        q = rates[domain]
        now = time.monotonic()
        while q and now - q[0] >= 60:
            q.popleft()
        if len(q) >= n:
            return False
        q.append(now)
        return True

    active = set() if cfg.preview else attach(app, desk, cfg, allow)
    app.state.active_calls = active

    @app.middleware("http")
    async def controls(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            header = request.headers.get("authorization", "")
            if not header.isascii() or not hmac.compare_digest(header, "Bearer " + cfg.operator):
                return JSONResponse(
                    {"detail": "Unlock the desk first"},
                    status_code=401 if allow("bad", 25) else 429,
                )
            if not allow("desk", 240):
                return JSONResponse({"detail": "Slow down"}, status_code=429)
            if request.method == "POST":
                length = request.headers.get("content-length", "")
                cap = MAX_BYTES if cfg.mic and request.url.path == "/api/transcribe" else 4096
                if (
                    not length.isascii()
                    or not length.isdigit()
                    or len(length) > 6
                    or int(length) > cap
                ):
                    return JSONResponse({"detail": "Invalid length"}, status_code=413)
        resp = await call_next(request)
        resp.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Permissions-Policy": "camera=(), microphone="
                + ("(self)" if cfg.mic else "()")
                + ", geolocation=()",
                "Content-Security-Policy": "default-src 'self'; style-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
            }
        )
        return resp

    @app.exception_handler(RequestValidationError)
    async def invalid(req, exc):
        return JSONResponse({"detail": "Invalid input"}, status_code=422)

    @app.exception_handler(sqlite3.Error)
    async def unavailable(req, exc):
        return JSONResponse(
            {"detail": "Storage unavailable. Reload to check status before retrying."},
            status_code=503,
        )

    @app.get("/")
    def index():
        return FileResponse(ROOT / ("demo.html" if cfg.preview else "index.html"))

    @app.get("/demo")
    def demo():
        return FileResponse(ROOT / "demo.html")

    @app.get("/demo/quote")
    async def example(oil: int = Query(ge=1, le=40), large: int = Query(ge=0, le=12)):
        if not allow("sample", 120):
            raise HTTPException(429)
        return sample(oil, large)

    @app.get("/ui/{path}")
    def ui(path: str):
        if cfg.preview and path not in {"demo.js", "demo.css"}:
            raise HTTPException(404)
        if path not in (
            "app.js",
            "app.css",
            "dictate.js",
            "capture.js",
            "demo.js",
            "demo.css",
            "quantity-review.js",
            "quantity-review.css",
        ):
            raise HTTPException(404)
        return FileResponse(ROOT / path)

    @app.get("/health")
    def health():
        with desk.store.db(False) as db:
            db.execute("SELECT 1 FROM calls LIMIT 1")
        return {"ok": True}

    # Nothing registered below here is reachable in read-only deployment.
    if cfg.preview:
        return app

    @app.get("/api/data")
    def data(call: str = ""):
        with desk.store.db(False) as db:
            issued = db.execute("SELECT count(*) FROM tickets").fetchone()[0]
        return dict(
            **dashboard_snapshot(desk, call),
            live=list(active),
            mode="Twilio" if cfg.origin else "Bench",
            mic=cfg.mic,
            pilot_until=cfg.pilot_until or None,
            pilot_closed=bool(cfg.pilot_until and desk.clock() >= cfg.pilot_until),
            call_slots={"used": issued, "allowed": cfg.call_slots} if cfg.origin else None,
        )

    if recognizer:

        @app.post("/api/transcribe")
        async def transcribe(request: Request):
            # Only the authenticated loopback UI is allowed to propose transcripts.
            if (
                request.url.hostname != "127.0.0.1"
                or request.headers.get("origin") != "http://" + request.url.netloc
            ):
                raise HTTPException(403)
            if request.headers.get("content-type") != "application/octet-stream":
                raise HTTPException(415)
            if not allow("practice", 15):
                raise HTTPException(429)
            buf = bytearray()
            async for chunk in request.stream():
                if len(buf) + len(chunk) > MAX_BYTES:
                    raise HTTPException(413)
                buf.extend(chunk)
            if (
                len(buf) % 2
                or len(buf) < MIN_BYTES
                or len(buf) != int(request.headers["content-length"])
            ):
                raise HTTPException(400)
            # No session ID or write access. Results are editable, never an order event.
            pcm = bytes(buf)
            if await run_in_threadpool(low_contrast, pcm):
                return {"draft": "", "low_contrast": True}
            result = await run_in_threadpool(recognizer.transcribe, pcm)
            return {"draft": result, "low_contrast": False}

    @app.get("/api/integrity")
    def integrity():
        with desk.store.db(False) as db:
            return {"intact": verify(db)}

    @app.post("/api/start")
    def start():
        if cfg.origin:
            raise HTTPException(403)
        return {"id": desk.start()}

    @app.post("/api/turn")
    def turn(item: Input):
        if cfg.origin:
            raise HTTPException(403)
        try:
            return desk.turn(item.id, item.kind, item.text, item.key)
        except KeyError:
            raise HTTPException(404)

    @app.post("/api/action/{cid}/{action}")
    def action(cid: str, action: Literal["assign", "resolve", "end", "compete"]):
        if cfg.origin and action in {"end", "compete"}:
            raise HTTPException(403)
        try:
            desk.action(cid, action)
        except (ValueError, KeyError):
            raise HTTPException(409, "Action no longer available")
        return {"ok": True}

    return app
