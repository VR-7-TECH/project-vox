"""Signed provider-shaped fixtures through real Uvicorn HTTP + WebSockets on loopback.

The provider is a local test client. No DNS lookup, account, TLS or telephone line is used.
"""

import json
import secrets
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from xml.etree import ElementTree

import httpx
import uvicorn
from twilio.request_validator import RequestValidator
from websockets.sync.client import connect

from vox.config import Settings
from vox.server import create

from .examples import SAMPLE
from .test_corrections import CHANGE


class Loopback(unittest.TestCase):
    def test_signed_call_over_local_socket(self):
        self.run_session()

    def test_signed_mid_sentence_change(self):
        result = self.run_session(repair=True)
        self.assertEqual(
            [row["total"] for row in result["checks"]], [79600, 76100, 76100, 76100, 76100]
        )
        self.assertEqual([row["orders"] for row in result["checks"]], [0, 0, 0, 1, 1])

    def run_session(self, repair=False, transcribe=None):
        """The optional callback only receives a known synthetic caller phrase."""
        with tempfile.TemporaryDirectory() as folder, socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            host = f"127.0.0.1:{listener.getsockname()[1]}"
            cfg = Settings(
                str(Path(folder) / "fixture.db"),
                secrets.token_hex(32),
                "7731",
                "https://vox.invalid",
                "AC" + "1" * 32,
                secrets.token_hex(16),
                "+12025550122",
            )
            app = create(cfg)
            server = uvicorn.Server(
                uvicorn.Config(
                    app,
                    access_log=False,
                    log_level="error",
                    proxy_headers=False,
                    ws_max_size=16384,
                    ws="websockets-sansio",
                )
            )
            thread = threading.Thread(
                target=server.run, kwargs={"sockets": [listener]}, daemon=True
            )
            thread.start()
            try:
                for _ in range(120):
                    if server.started:
                        break
                    time.sleep(0.025)
                self.assertTrue(server.started)
                with httpx.Client(base_url="http://" + host, trust_env=False, timeout=4) as client:
                    result = self.exercise(cfg, host, client, repair, transcribe)
            finally:
                server.should_exit = True
                thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
            return result

    def exercise(self, cfg, host, client, repair, transcribe):
        signer = RequestValidator(cfg.token)
        operator = {"Authorization": "Bearer " + cfg.operator}
        sid = "CA" + secrets.token_hex(16)
        form = dict(
            AccountSid=cfg.account,
            CallSid=sid,
            To=cfg.number,
            Direction="inbound",
            From="+12025550199",
        )

        def headers(path, params):
            return {"X-Twilio-Signature": signer.compute_signature(cfg.origin + path, params)}

        self.assertEqual(client.post("/voice", data=form).status_code, 403)
        reply = client.post("/voice", headers=headers("/voice", form), data=form)
        self.assertEqual(reply.status_code, 200)
        relay = ElementTree.fromstring(reply.content).find("Connect/ConversationRelay")
        self.assertEqual(relay.get("url"), "wss://vox.invalid/relay")
        self.assertEqual(relay.get("partialPrompts"), "true")
        ticket = relay.find("Parameter").get("value")
        setup = dict(
            type="setup",
            callSid=sid,
            accountSid=cfg.account,
            sessionId="VX" + secrets.token_hex(16),
            connectionType="initial",
            customParameters=dict(ticket=ticket),
        )

        def open_socket():
            return connect(
                "ws://" + host + "/relay",
                additional_headers=headers("/relay", {}),
                open_timeout=4,
                close_timeout=2,
                proxy=None,
            )

        def desk():
            return client.get("/api/data", headers=operator).raise_for_status().json()

        def hear():
            response = json.loads(ws.recv(timeout=4))
            self.assertEqual(response["type"], "text")
            return response["token"]

        trace = dict(turns=[], checks=[])

        def say(words, label=None):
            if label and transcribe:
                words = transcribe(words)
            ws.send(json.dumps(dict(type="prompt", turnState="end", last=True, voicePrompt=words)))
            result = hear()
            if label:
                trace["turns"].append((label, words, result))
            return result

        def capture(label):
            snapshot = desk()
            state = snapshot["calls"][0]["state"]
            p = state["plan"]
            row = dict(
                label=label,
                phase=state["phase"],
                orders=len(snapshot["orders"]),
                total=p["total"],
                liters=p["liters"],
                big=p["big"],
                small=p["small"],
                stock={x["sku"]: x["qty"] for x in snapshot["inventory"]},
            )
            trace["checks"].append(row)
            return row

        def press(digits):
            for digit in digits:
                ws.send(json.dumps(dict(type="dtmf", digit=digit)))
            return hear()

        with open_socket() as ws:
            ws.send(json.dumps(setup))
            self.assertIn("PIN", say(SAMPLE, "Request"))
            water = press(cfg.pin)
            self.assertIn("still", water)
            trace["turns"].append(("Verified on test keypad", "", water))
            self.assertIn("200 liters", say("still water", "Water choice"))
            self.assertIn("$796.00", say("accept the split", "First quote"))
            old = desk()["calls"][0]["state"]["code"]
            first = capture("Original quote")
            ws.send(json.dumps({"type": "interrupt"}))
            if repair:
                ws.send(
                    json.dumps(
                        dict(type="prompt", turnState="start", last=False, voicePrompt="wait")
                    )
                )
                for digit in old:
                    ws.send(json.dumps(dict(type="dtmf", digit=digit)))
                self.assertIn("180 liters", say(CHANGE, "Correction"))
                edit = capture("Revised draft")
                self.assertEqual(edit["phase"], "Substitute")
                self.assertFalse(edit["orders"])
                self.assertEqual(first["stock"], edit["stock"])
            else:
                self.assertIn("$35.00 less", say("what if i changed the oil to eighteen boxes"))
                self.assertFalse(desk()["orders"])
                self.assertIn("180 liters", say("make that eighteen boxes"))
            self.assertIn("$761.00", say("accept the split", "New quote"))
            mismatch = press(old)
            self.assertIn("doesn't match", mismatch)
            trace["turns"].append(("Old approval tried", "", mismatch))
            blocked = capture("Old approval rejected")
            self.assertFalse(blocked["orders"])
            self.assertEqual(first["stock"], blocked["stock"])
            valid = desk()["calls"][0]["state"]["code"]
            self.assertNotEqual(old, valid)
            placed = press(valid)
            self.assertIn("placed", placed)
            trace["turns"].append(("Fresh approval entered", "", placed))
            booked = capture("Fresh approval accepted")
            self.assertEqual(booked["orders"], 1)
            self.assertEqual(booked["stock"], dict(ST=850, SP=90, O10=0, O5=128, R25=176))
        for _ in range(40):
            if not desk()["live"]:
                break
            time.sleep(0.025)
        with open_socket() as ws:
            ws.send(json.dumps(dict(setup, connectionType="reconnect", reconnectAttempt=1)))
            self.assertIn("Back", hear())
            say("approve " + valid)
            receipt = desk()
            recovered = capture("Retry after reconnect")
            self.assertEqual(booked["stock"], recovered["stock"])
            self.assertEqual(len(receipt["orders"]), 1)
            self.assertEqual(receipt["orders"][0]["body"]["total"], 76100)
            self.assertEqual(receipt["orders"][0]["status"], "Placed")
            self.assertEqual(receipt["orders"][0]["receipt"], "local")
            self.assertEqual(receipt["orders"][0]["body"]["liters"], 180)
            self.assertEqual(receipt["calls"][0]["state"]["cart"], dict(oil=18, water=50, rice=100))
            self.assertIn(receipt["orders"][0]["id"], say("order status"))
            self.assertTrue(
                client.get("/api/integrity", headers=operator).raise_for_status().json()["intact"]
            )
            for private in [ticket, form["From"], cfg.operator, cfg.token, cfg.account, sid]:
                self.assertNotIn(private, str(receipt))
                self.assertNotIn(private, str(trace))
            trace["audit"] = True
            return trace
