"""A single permitted synthetic caller and an expiring private test window."""

import os
import time
import unittest
from dataclasses import replace
from unittest.mock import patch
from xml.etree import ElementTree

from fastapi.testclient import TestClient

from vox.config import Settings
from vox.server import create

from . import test_transport


class PrivatePilot(unittest.TestCase):
    def setUp(self):
        t = self.t = test_transport.Session()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.now = int(time.time())
        self.env = dict(
            VOX_MODE="pilot",
            VOX_DB=t.cfg.db,
            VOX_PILOT_FROM=t.form["From"],
            VOX_PILOT_UNTIL=str(self.now + 900),
            VOX_OPERATOR=t.cfg.operator,
            VOX_PIN=t.cfg.pin,
            VOX_ORIGIN=t.cfg.origin,
            TWILIO_ACCOUNT_SID=t.cfg.account,
            TWILIO_AUTH_TOKEN=t.cfg.token,
            TWILIO_NUMBER=t.cfg.number,
        )
        t.cfg = self.configure()
        t.app = create(t.cfg)
        t.app.state.desk.clock = lambda: self.now
        t.c = TestClient(t.app)
        self.addCleanup(t.c.close)

    def configure(self, **entries):
        with patch.dict(os.environ, self.env | entries, clear=True):
            return Settings.env()

    def setup_message(self):
        t = self.t
        return {**t.fixture(), "from": t.cfg.pilot_from, "to": t.cfg.number, "direction": "inbound"}

    def post(self, fields, client=None):
        t = self.t
        r = (client or t.c).post("/voice", data=fields, headers=t.signature(form=fields))
        self.assertEqual(r.status_code, 200)
        return ElementTree.fromstring(r.text)[0].tag

    def test_no_fallback_to_open_calls(self):
        self.assertEqual(self.t.cfg.call_slots, 1)
        for field, values in (
            ("VOX_MODE", ["twilio"]),
            ("VOX_PILOT_FROM", ["", "blocked", "＋12025550100", "+1202555010١", self.t.cfg.number]),
            ("VOX_PILOT_UNTIL", ["", "0", "tomorrow", "1e9", str(self.now + 3600)]),
            ("VOX_CALL_SLOTS", ["2", "3"]),
        ):
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.configure(**{field: value})

    def test_only_signed_caller_can_take_the_slot(self):
        t = self.t
        for source in [None, "anonymous", "+12025550101", ""]:
            form = dict(t.form, From=source)
            if source is None:
                form.pop("From")
            self.assertEqual(self.post(form), "Reject")
        self.assertEqual(t.poll()["call_slots"]["used"], 0)
        self.assertEqual(self.post(t.form), "Connect")
        self.assertEqual(self.post(t.form), "Connect")
        other = dict(t.form, CallSid="CA" + "b" * 32)
        with TestClient(create(t.cfg)) as restarted:
            self.assertEqual(self.post(other, restarted), "Reject")
        self.assertEqual(t.poll()["call_slots"], {"used": 1, "allowed": 1})

    def test_caller_is_not_in_operator_data_or_database(self):
        t = self.t
        setup = self.setup_message()
        with t.ws() as ws:
            code = t.quote_for_keypad(ws, setup)
            self.assertIn("placed", t.key(ws, code))
        self.assertEqual(len(t.poll()["orders"]), 1)
        with t.app.state.desk.store.db(False) as db:
            dump = "\n".join(db.iterdump())
        for item in (repr(t.cfg), str(t.poll()), dump):
            self.assertNotIn(t.cfg.pilot_from, item)

    def test_wrong_setup_does_not_use_ticket(self):
        t = self.t
        setup = self.setup_message()
        for wrong in ({"from": "anonymous"}, {"to": ""}, {"direction": "outbound-api"}):
            with t.ws() as ws:
                ws.send_json(setup | wrong)
                self.assertEqual(ws.receive_json()["type"], "end")
        self.assertFalse(t.poll()["calls"])
        with t.ws() as ws:
            ws.send_json(setup)
            self.assertIn("PIN", t.speak(ws, "50 cases of water"))

    def test_expired_deployment_issues_no_ticket_after_restart(self):
        t = self.t
        cfg = self.configure(VOX_PILOT_UNTIL=str(self.now - 1))
        with TestClient(create(cfg)) as c:
            self.assertEqual(self.post(t.form, c), "Reject")
            snap = c.get("/api/data", headers=t.bearer).json()
            self.assertTrue(snap["pilot_closed"])
            self.assertEqual(snap["call_slots"]["used"], 0)

    def test_deadline_before_setup(self):
        t = self.t
        self.now = t.cfg.pilot_until - 10
        setup = self.setup_message()
        self.now += 10
        with t.ws() as ws:
            ws.send_json(setup)
            self.assertEqual(ws.receive_json()["type"], "end")
        self.assertFalse(t.poll()["calls"])

    def test_expiry_while_waiting_for_keypad(self):
        t = self.t
        self.now = t.cfg.pilot_until - 30
        setup = self.setup_message()
        with t.ws() as ws:
            code = t.quote_for_keypad(ws, setup)
            self.now = t.cfg.pilot_until
            for digit in code:
                ws.send_json({"type": "dtmf", "digit": digit})
            self.assertEqual(ws.receive_json()["type"], "end")
        self.assertFalse(t.poll()["orders"])
        self.assertTrue(t.poll()["pilot_closed"])

    def test_expiry_at_write_lock_denies_queued_approval(self):
        t = self.t
        with t.ws() as ws:
            code = t.quote_for_keypad(ws, self.setup_message())
            snapshot = t.poll()
            cid = snapshot["calls"][0]["id"]
            with self.assertRaises(TimeoutError):
                t.app.state.desk.turn(cid, "approve", code, source="Twilio", deadline=self.now)
            self.assertEqual(t.poll()["inventory"], snapshot["inventory"])
            self.assertFalse(t.poll()["orders"])

    def test_reconnect_does_not_extend_four_minute_session(self):
        t = self.t
        setup = self.setup_message()
        with t.ws() as ws:
            ws.send_json(setup)
            self.assertIn("PIN", t.speak(ws, "50 cases of water"))
        self.now += 220
        reconnect = dict(setup, connectionType="reconnect", reconnectAttempt=1)
        with t.ws() as ws:
            ws.send_json(reconnect)
            self.assertIn("Back", ws.receive_json()["token"])
        self.now += 20
        with t.ws() as ws:
            ws.send_json(reconnect)
            self.assertEqual(ws.receive_json()["type"], "end")
        self.assertEqual(len(t.poll()["calls"]), 1)

    def test_zero_slots_rejects_webhook(self):
        t = self.t
        with TestClient(create(replace(t.cfg, call_slots=0))) as c:
            self.assertEqual(self.post(t.form, c), "Reject")
