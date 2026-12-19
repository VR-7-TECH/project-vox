"""Dispatch synthetic turns inside one isolated Pyodide worker. Never import the server."""

import json
import re

from vox.engine import Desk
from vox.store import Store, verify

SESSION = re.compile(r"[0-9a-f]{16}")
KEYPAD = {"pin": r"[0-9]{4}", "approve": r"[0-9]{2}", "quantity_key": r"[0-9]{1,3}"}


def run(desk, request):
    path, body = json.loads(request)
    if path == "start":
        return {"id": desk.start()}
    if path == "integrity":
        with desk.store.db(False) as db:
            return {"intact": verify(db)}
    if path.startswith("data?call="):
        cid = path.removeprefix("data?call=")
        if cid and not SESSION.fullmatch(cid):
            raise ValueError
        return dict(**desk.snapshot(cid), mode="Bench", mic=False, live=[], call_slots=None)
    if path.startswith("action/"):
        _, cid, action = path.split("/")
        if not SESSION.fullmatch(cid) or action not in {"end", "compete", "assign", "resolve"}:
            raise ValueError
        desk.action(cid, action)
        return {"ok": True}
    if path != "turn" or set(body) != {"id", "kind", "text", "key"}:
        raise ValueError
    cid, kind, text, key = (body[k] for k in ("id", "kind", "text", "key"))
    if not SESSION.fullmatch(cid) or not re.fullmatch(r"[a-zA-Z0-9_-]{10,72}", key):
        raise ValueError
    if kind not in ("say", "interrupt", *KEYPAD) or not isinstance(text, str) or len(text) > 550:
        raise ValueError
    if kind in KEYPAD and not re.fullmatch(KEYPAD[kind], text):
        raise ValueError
    return desk.turn(cid, kind, text, key)


def connect():
    desk = Desk(Store("/tmp/vox-browser.db"))

    def dispatch(request):
        # Input travels as data. Never evaluate a buyer's text as Python.
        return json.dumps(run(desk, request), allow_nan=False)

    return dispatch
