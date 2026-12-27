"""Authenticate both legs. Never give caller identity, tokens or raw speech to logging."""

import asyncio
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from collections import deque
from urllib.parse import parse_qsl
from xml.etree import ElementTree as ET

from fastapi import HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from twilio.request_validator import RequestValidator

from .engine import ACTIVE, HELLO

BUSY = '<Response><Reject reason="busy"/></Response>'
PILOT_SECONDS = 240
SETUP_SECONDS = 45
BURST_SECONDS = 10
EVENT_LIMIT = 65
MAX_REPLAY = 500


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def authenticate(cfg, url, params, signature):
    if not cfg.origin or not signature:
        return False
    return RequestValidator(cfg.token).validate(url, params, signature)


def setup_ticket(cfg, sid, nonce):
    """Reproduce the same capability for a retry without storing it in SQLite."""
    scope = ["vox-setup-v2", cfg.account, cfg.number, cfg.origin, cfg.pilot_from, sid, nonce]
    message = json.dumps(scope, separators=(",", ":")).encode()
    return hmac.digest(cfg.operator.encode(), message, "sha256").hex()


def issue(desk, cfg, form):
    sid = form.get("CallSid", "")
    if (
        not re.fullmatch(r"CA[0-9a-fA-F]{32}", sid)
        or form.get("To") != cfg.number
        or form.get("AccountSid") != cfg.account
        or form.get("Direction") != "inbound"
    ):
        raise HTTPException(403)
    # A signed From filter reduces unwanted usage. It does not authenticate the buyer.
    if cfg.pilot_from and form.get("From") != cfg.pilot_from:
        return BUSY
    sid_key = digest(sid)
    with desk.store.db() as db:
        now = desk.clock()
        if not cfg.call_slots or (cfg.pilot_until and now >= cfg.pilot_until):
            return BUSY
        previous = db.execute("SELECT * FROM tickets WHERE sid=?", (sid_key,)).fetchone()
        if previous:
            # A duplicate signed POST must not rotate a pending ticket or reset its clock.
            if previous["used"] or previous["expires"] <= now:
                raise HTTPException(409)
            nonce = previous["secret"]
            if not nonce.startswith("v2:"):  # Older builds only saved a digest.
                raise HTTPException(409)
        else:
            # BEGIN IMMEDIATE serializes the limit check and initial admission.
            used = db.execute("SELECT count(*) FROM tickets").fetchone()[0]
            if used >= cfg.call_slots:
                return BUSY
            nonce = "v2:" + secrets.token_hex(24)
            db.execute("INSERT INTO tickets VALUES(?,?,?,0)", (sid_key, nonce, now + SETUP_SECONDS))
        ticket = setup_ticket(cfg, sid, nonce)
    response = ET.Element("Response")
    connect = ET.SubElement(response, "Connect")
    relay = ET.SubElement(
        connect,
        "ConversationRelay",
        url=cfg.origin.replace("https:", "wss:") + "/relay",
        welcomeGreeting=HELLO,
        welcomeGreetingInterruptible="speech",
        language="en-US",
        dtmfDetection="true",
        partialPrompts="true",
        partialPromptOnHangup="false",
        includeInPrompt="turn-state",
        interruptible="speech",
        reportInputDuringAgentSpeech="any",
        applicationReconnect="true",
        echoPromptFiltering="true",
        elevenlabsTextNormalization="on",
        preemptible="true",
        hints="canola oil,sparkling water,still water,kilograms,boxes,cases",
    )
    ET.SubElement(relay, "Parameter", name="ticket", value=ticket)
    ET.SubElement(response, "Hangup")
    return ET.tostring(response, encoding="unicode")


def bind(desk, cfg, data, active):
    if data.get("type") != "setup" or data.get("accountSid") != cfg.account:
        raise ValueError
    sid = data.get("callSid")
    session = data.get("sessionId")
    if (
        not isinstance(sid, str)
        or not isinstance(session, str)
        or not session
        or data.get("connectionType", "initial") not in ("initial", "reconnect")
        or not cfg.call_slots
        or not re.fullmatch("CA[0-9a-fA-F]{32}", sid)
    ):
        raise ValueError
    cid = digest(sid)[:24]
    if cid in active:
        raise ValueError
    token = data.get("customParameters", {}).get("ticket")
    reconnect = data.get("connectionType") == "reconnect"
    if not isinstance(token, str):
        raise ValueError
    with desk.store.db() as db:
        now = desk.clock()
        if cfg.pilot_from and (
            now >= cfg.pilot_until
            or data.get("from") != cfg.pilot_from
            or data.get("to") != cfg.number
            or data.get("direction") != "inbound"
        ):
            raise ValueError
        t = db.execute("SELECT * FROM tickets WHERE sid=?", (digest(sid),)).fetchone()
        if not t or t["expires"] <= now:
            raise ValueError
        # Legacy or already bound rows contain a digest. Only a pending v2
        # admission carries a nonce, which is never accepted as a ticket.
        expected = t["secret"]
        if expected.startswith("v2:"):
            expected = digest(setup_ticket(cfg, sid, expected))
        if not hmac.compare_digest(expected, digest(token)):
            raise ValueError
        # Match a reconnect to the same provider session and original one-time capability.
        match = digest(session + "|" + token)
        if reconnect:
            prior = db.execute(
                "SELECT reply FROM requests WHERE call=? AND key='wire'", (cid,)
            ).fetchone()
            if not prior or not hmac.compare_digest(prior[0], match) or not t["used"]:
                raise ValueError
            until = t["expires"]
            if cfg.pilot_until:
                started = db.execute("SELECT started FROM calls WHERE id=?", (cid,)).fetchone()
                if not started:
                    raise ValueError
                until = min(until, cfg.pilot_until, started[0] + PILOT_SECONDS)
                if now >= until:
                    raise ValueError
        else:
            if t["used"]:
                raise ValueError
            until = min(now + PILOT_SECONDS, cfg.pilot_until) if cfg.pilot_until else now + ACTIVE
            db.execute(
                "UPDATE tickets SET used=1,expires=?,secret=? WHERE sid=?",
                (until, digest(token), digest(sid)),
            )
            db.execute("INSERT INTO requests VALUES(?,'wire',?)", (cid, match))
            desk.start_in(db, "Twilio", cid, now)
    if reconnect:
        desk.turn(cid, "interrupt", source="Twilio", deadline=until)
    return cid, reconnect, until


def attach(app, desk, cfg, allow):
    active = set()

    @app.post("/voice")
    async def voice(req: Request):
        if not cfg.origin:
            raise HTTPException(404)
        if (
            req.url.query
            or req.headers.get("content-type", "").split(";")[0]
            != "application/x-www-form-urlencoded"
        ):
            raise HTTPException(400)
        data = bytearray()
        async for part in req.stream():
            data.extend(part)
            if len(data) > 24576:
                raise HTTPException(413)
        try:
            pairs = parse_qsl(
                data.decode(), keep_blank_values=True, max_num_fields=100, strict_parsing=True
            )
        except ValueError:
            raise HTTPException(400)
        form = dict(pairs)
        if len(form) != len(pairs) or not authenticate(
            cfg, cfg.origin + "/voice", form, req.headers.get("x-twilio-signature")
        ):
            raise HTTPException(403)
        if not allow("signed", 30):
            return Response(BUSY, media_type="application/xml")
        return Response(
            await run_in_threadpool(issue, desk, cfg, form), media_type="application/xml"
        )

    @app.websocket("/relay")
    async def socket(ws: WebSocket):
        sig = ws.headers.get("x-twilio-signature")
        # Providers/signing proxies can represent the upgrade with either scheme.
        bases = (cfg.origin + "/relay", cfg.origin.replace("https:", "wss:") + "/relay")
        if ws.url.query or not any(
            authenticate(cfg, b + suffix, {}, sig) for b in bases for suffix in ("", "/")
        ):
            await ws.close(code=1008)
            return
        await ws.accept()
        cid = None

        async def say(reply):
            if reply:
                # Keep the speech-only interruption policy set in TwiML. A per-token
                # boolean override would also let keypad input interrupt playback.
                await ws.send_json(dict(type="text", token=reply, last=True, preemptible=True))

        try:
            data = await asyncio.wait_for(ws.receive_json(), 5)
            # Single worker protects the active socket registry. SQLite protects stock.
            cid, reconnect, until = bind(desk, cfg, data, active)
            active.add(cid)
            if reconnect:
                await say("Back with you. Say review for the latest order or status for a receipt.")
            digits = ""
            speech_pending = False
            last_digit = 0.0
            recent = deque()
            # Replayed interim STT can arrive in one burst. Allow an extra
            # bounded batch only for non-actionable speech on a resumed socket.
            replay_left = MAX_REPLAY if reconnect else 0
            replay_end = time.monotonic() + BURST_SECONDS
            while True:
                remaining = until - desk.clock()
                if remaining <= 0:
                    raise asyncio.TimeoutError
                msg = await asyncio.wait_for(ws.receive_json(), min(remaining, 90))
                if desk.clock() >= until:
                    raise asyncio.TimeoutError
                now = time.monotonic()
                typ = msg.get("type")
                interim = typ == "prompt" and (
                    msg.get("last") is not True or msg.get("turnState", "end") != "end"
                )
                if interim and replay_left and now < replay_end:
                    replay_left -= 1
                    digits = ""
                    speech_pending = True
                    continue
                while recent and recent[0] < now - BURST_SECONDS:
                    recent.popleft()
                if len(recent) >= EVENT_LIMIT:
                    raise ValueError
                recent.append(now)
                if typ == "interrupt":
                    digits = ""
                    # An interrupt can arrive after the first interim prompt.
                    # Only the final prompt ends that open speech segment.
                    kind, txt = "interrupt", ""
                elif typ == "prompt":
                    # A new speech segment breaks keypad continuity, even before final STT.
                    digits = ""
                    speech_pending = interim
                    if speech_pending:
                        continue
                    kind, txt = "say", msg.get("voicePrompt")
                    if not isinstance(txt, str):
                        raise ValueError
                elif typ == "dtmf" and msg.get("digit") == "*":
                    digits = ""
                    speech_pending = False
                    kind, txt = "say", "representative"
                elif typ == "dtmf":
                    # A buyer may already be saying "wait" or correcting a line.
                    # Discard overlapping digits. Never buffer them for later replay.
                    if speech_pending:
                        continue
                    d = msg.get("digit", "")
                    with desk.store.db(False) as db:
                        state = json.loads(
                            db.execute("SELECT state FROM calls WHERE id=?", (cid,)).fetchone()[0]
                        )
                    gap = bool(digits) and now - last_digit >= 8
                    last_digit = now
                    if state.get("keypad"):
                        # Never recycle a suffix of a bad or timed-out quantity.
                        # Pound ends the field. It cannot authorize a purchase.
                        if gap:
                            digits = "!"
                        if d != "#":
                            digits = (
                                digits + d
                                if len(digits) < 3 and digits != "!" and re.fullmatch("[0-9]", d)
                                else "!"
                            )
                            continue
                        kind, txt = "quantity_key", digits
                    else:
                        if not re.fullmatch("[0-9]", d) or state["auth"] and not state["code"]:
                            digits = ""
                            continue
                        if gap:
                            digits = ""
                        digits += d
                        expected = 2 if state["auth"] else 4
                        if len(digits) < expected:
                            continue
                        kind, txt = ("approve" if expected == 2 else "pin"), digits
                    digits = ""
                elif typ == "error":
                    raise ValueError
                else:
                    continue
                r = await run_in_threadpool(
                    desk.turn, cid, kind, txt, None, "Twilio", deadline=until
                )
                await say(r["reply"])
        except WebSocketDisconnect:
            pass
        except (
            asyncio.TimeoutError,
            KeyError,
            ValueError,
            AttributeError,
            TypeError,
            sqlite3.Error,
        ):
            try:
                await ws.send_json({"type": "end"})
                await ws.close()
            except (WebSocketDisconnect, RuntimeError):
                pass
        finally:
            if cid:
                try:
                    desk.disconnect(cid)
                finally:
                    active.discard(cid)

    return active
