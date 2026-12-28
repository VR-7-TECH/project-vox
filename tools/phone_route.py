"""Read only the selected number's US1 routing. Never change it, call, or send SMS."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import time

import httpx

from tools.connection import client_tls


def parse_route(body, cfg, pinned=None):
    """Return a fixed state and a number identifier for private in-memory comparison."""
    if not isinstance(body, dict) or body.get("next_page_uri", True) is not None:
        return "unknown", None
    rows = body.get("incoming_phone_numbers")
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        return "number", None
    row = rows[0]
    sid = row.get("sid")
    if (row.get("phone_number") != cfg.number or row.get("account_sid") != cfg.account
            or not isinstance(sid, str) or not re.fullmatch(r"PN[a-fA-F0-9]{32}", sid)
            or (pinned is not None and sid != pinned)):
        return "number", None
    capabilities = row.get("capabilities")
    if (not isinstance(capabilities, dict) or capabilities.get("voice") is not True
            or row.get("voice_receive_mode") != "voice" or row.get("status") != "in-use"
            or row.get("voice_caller_id_lookup") is not False):
        return "voice", None
    # A trunk or app can override the URL. Refuse callbacks, fallback handlers and
    # non-default routing. Missing fields are unknown, not equivalent to a blank.
    if (any(row.get(key, True) not in (None, "") for key in
            ("voice_application_sid", "trunk_sid", "voice_fallback_url", "status_callback"))
            or any(row.get(key) != "POST" for key in
                   ("voice_method", "voice_fallback_method", "status_callback_method"))):
        return "conflict", None
    url = row.get("voice_url", True)
    if url in ("", None):
        return "blank", sid
    if url == cfg.origin + "/voice":
        return "matched", sid
    return "conflict", None


def read_route(cfg, pinned=None):
    # Keep auth confined to one exact HTTPS host. Do not follow links in responses.
    if not re.fullmatch("AC[0-9A-Fa-f]{32}", cfg.account):
        return "account", None
    endpoint = "https://api.twilio.com/2010-04-01/Accounts/" + cfg.account + "/IncomingPhoneNumbers.json"
    try:
        with httpx.Client(verify=client_tls(), follow_redirects=False, trust_env=False,
                          timeout=6) as client:
            with client.stream("GET", endpoint, params={"PhoneNumber": cfg.number, "PageSize": 2},
                               auth=(cfg.account, cfg.token)) as result:
                if result.status_code in (401, 403):
                    return "account", None
                if result.status_code != 200:
                    return "unknown", None
                data = bytearray()
                for chunk in result.iter_bytes(chunk_size=16384):
                    if len(data) + len(chunk) > 131072:
                        return "unknown", None
                    data.extend(chunk)
                return parse_route(json.loads(data), cfg, pinned)
    except (httpx.HTTPError, OSError, ValueError, RecursionError):
        return "unknown", None


def blank_number(cfg):
    state, sid = read_route(cfg)
    if state == "blank" and sid:
        return sid
    hint = {
        "account": "Check the Account SID and primary Auth Token privately.",
        "number": "Check that the Dallas number belongs to this Twilio account.",
        "voice": "Check voice capability, receive mode and caller name lookup.",
        "unknown": "Could not verify the number. Keep its settings unchanged.",
    }.get(state, "The original US1 route is not empty and standard. Keep it unchanged.")
    raise ValueError("VOX-ROUTE | Stop. Do not dial. " + hint)


def used_slot(path):
    # An unreadable or missing database must never be treated as an available slot.
    with closing(sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        return bool(db.execute("SELECT EXISTS(SELECT 1 FROM tickets)").fetchone()[0])


async def watch_route(server, probe):
    """A status aid only. Admission and order approval remain separate server checks."""
    cfg = server.settings
    seen_match = False
    seen_slot = False
    def signal(kind):
        notify = getattr(server, "notify", None)
        if notify is not None:
            notify(kind, None)
    try:
        while not server.should_exit and server.tunnel.poll() is None:
            if cfg.pilot_until - time.time() <= 0:
                return
            state, sid = await asyncio.to_thread(read_route, cfg, server.number_sid)
            if server.should_exit or server.tunnel.poll() is not None:
                return
            if state not in ("blank", "matched") or sid != server.number_sid:
                signal("unsafe")
                print("VOX-ROUTE | Cannot verify the route. Do not dial. Remove any temporary Vox URL in Console.", flush=True)
                return
            if state == "blank" and seen_match:
                signal("cleared")
                print("ROUTE CLEARED | US1 webhook is blank. Do not redial. After hangup press Ctrl+C.", flush=True)
                return
            if state == "matched":
                if not seen_match:
                    if not await asyncio.to_thread(probe, cfg.origin, server.marker):
                        raise ValueError
                used = await asyncio.to_thread(used_slot, cfg.db)
                if server.should_exit or server.tunnel.poll() is not None:
                    return
                if used and not seen_slot:
                    signal("used")
                    print("ADMISSION RECORDED | Do not redial. After hangup clear the primary webhook and save.", flush=True)
                    seen_slot = True
                elif not used and not seen_slot:
                    if cfg.pilot_until - time.time() < 300:
                        signal("unsafe")
                        print("Too little time left. Clear the temporary route now. Do not dial.", flush=True)
                        return
                    signal("verified")
                    if not seen_match:
                        print("ROUTE VERIFIED | US1 points to this Vox session. No call confirmed yet.", flush=True)
                        print("Only with approval, dial once now from your designated phone. Never redial.", flush=True)
                seen_match = True
            await asyncio.sleep(12)
    except Exception:
        signal("unsafe")
        print("VOX-ROUTE | Unable to verify readiness. Do not dial. Remove any temporary Vox URL in Console.", flush=True)
