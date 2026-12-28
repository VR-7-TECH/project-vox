"""Signed provider-shaped fixtures through real Uvicorn HTTP + WebSockets on loopback.

The provider is a local test client. No external DNS, account or telephone line is used.
"""

import asyncio
import json
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from xml.etree import ElementTree

import httpx
import uvicorn
from twilio.request_validator import RequestValidator
from websockets.asyncio.client import connect

from vox.config import Settings
from vox.server import create

from .examples import SAMPLE
from .test_corrections import CHANGE


class Loopback(unittest.TestCase):
    @unittest.skipUnless(shutil.which("openssl"), "The local TLS fixture needs OpenSSL")
    def test_private_caller_over_tls(self):
        result = self.run_session(repair=True, tls=True, pilot=True)
        self.assertTrue(result["audit"])
        self.assertEqual([s["orders"] for s in result["checks"]], [0, 0, 0, 1, 1])
        self.assertEqual(result["checks"][-1]["total"], 76100)

    @unittest.skipUnless(shutil.which("openssl"), "The local TLS fixture needs OpenSSL")
    def test_signed_call_and_reconnect_over_tls(self):
        result = self.run_session(repair=True, tls=True)
        self.assertTrue(result["audit"])
        self.assertEqual([row["orders"] for row in result["checks"]], [0, 0, 0, 1, 1])
        self.assertEqual(result["checks"][-1]["total"], 76100)

    def test_signed_call_over_local_socket(self):
        self.run_session()

    def test_signed_mid_sentence_change(self):
        result = self.run_session(repair=True)
        self.assertEqual(
            [row["total"] for row in result["checks"]], [79600, 76100, 76100, 76100, 76100]
        )
        self.assertEqual([row["orders"] for row in result["checks"]], [0, 0, 0, 1, 1])

    def run_session(self, repair=False, transcribe=None, tls=False, pilot=False):
        """The optional callback only receives a known synthetic caller phrase."""
        with tempfile.TemporaryDirectory() as folder, socket.socket() as listener:
            server_options = {}
            trust = None
            if tls:
                # Trust only this short-lived loopback certificate in our two clients.
                # Never change system trust or disable hostname verification.
                cert, key = (str(Path(folder) / f) for f in ("test.pem", "key.pem"))
                subprocess.run(
                    [
                        "openssl",
                        "req",
                        "-new",
                        "-x509",
                        "-nodes",
                        "-days",
                        "1",
                        "-newkey",
                        "ec",
                        "-pkeyopt",
                        "ec_paramgen_curve:prime256v1",
                        "-subj",
                        "/CN=localhost",
                        "-addext",
                        "subjectAltName=IP:127.0.0.1",
                        "-keyout",
                        key,
                        "-out",
                        cert,
                    ],
                    check=True,
                    capture_output=True,
                    timeout=10,
                )
                trust = ssl.create_default_context(cafile=cert)
                server_options = dict(ssl_certfile=cert, ssl_keyfile=key)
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
                call_slots=1 if pilot else 3,
                pilot_from="+12025550199" if pilot else "",
                pilot_until=int(time.time()) + 600 if pilot else 0,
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
                    **server_options,
                )
            )
            # unittest does not normally fail on an exception in a worker thread.
            failures = []

            def serve():
                try:
                    server.run(sockets=[listener])
                except BaseException as exc:
                    failures.append(exc)

            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            try:
                for _ in range(120):
                    if server.started or failures:
                        break
                    time.sleep(0.025)
                self.assertTrue(server.started)
                result = asyncio.run(self.run_client(cfg, host, repair, transcribe, trust))
                # A client can finish before the peer processes the TLS close.
                # Drain both HTTP and WebSocket connections before stopping Uvicorn.
                for _ in range(120):
                    if not server.server_state.connections or failures:
                        break
                    time.sleep(0.025)
                self.assertFalse(server.server_state.connections, "Unclosed local connection")
            finally:
                server.should_exit = True
                thread.join(timeout=5)
                if failures:
                    raise failures[0]
            self.assertFalse(thread.is_alive())
            return result

    async def run_client(self, cfg, host, repair, transcribe, trust):
        # Keep both sides of each TLS client connection on one event loop.
        async with httpx.AsyncClient(
            base_url=("https://" if trust is not None else "http://") + host,
            verify=trust if trust is not None else True,
            trust_env=False,
            timeout=4,
        ) as client:
            return await self.exercise(cfg, host, client, repair, transcribe, trust)

    async def exercise(self, cfg, host, client, repair, transcribe, trust):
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

        self.assertEqual((await client.post("/voice", data=form)).status_code, 403)
        reply = await client.post("/voice", headers=headers("/voice", form), data=form)
        self.assertEqual(reply.status_code, 200)
        if cfg.pilot_from:
            retry = await client.post("/voice", headers=headers("/voice", form), data=form)
            self.assertEqual(retry.status_code, 200)
            self.assertEqual(reply.content, retry.content)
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
        if cfg.pilot_from:
            setup.update({"from": form["From"], "to": form["To"], "direction": "inbound"})

        def open_socket():
            return connect(
                ("wss://" if trust else "ws://") + host + "/relay",
                ssl=trust,
                additional_headers=headers("/relay", {}),
                open_timeout=4,
                close_timeout=2,
                proxy=None,
            )

        async def desk():
            return (await client.get("/api/data", headers=operator)).raise_for_status().json()

        def caller_digits(quote):
            prompt = re.search(r"To approve, press ([0-9]) then ([0-9]) on your keypad", quote)
            self.assertIsNotNone(prompt)
            return "".join(prompt.groups())

        async def hear():
            response = json.loads(await asyncio.wait_for(ws.recv(), timeout=4))
            self.assertEqual(response["type"], "text")
            return response["token"]

        trace = dict(turns=[], checks=[])

        async def say(words, label=None):
            if label and transcribe:
                words = transcribe(words)
            await ws.send(
                json.dumps(dict(type="prompt", turnState="end", last=True, voicePrompt=words))
            )
            result = await hear()
            if label:
                trace["turns"].append((label, words, result))
            return result

        async def capture(label):
            snapshot = await desk()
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

        async def press(digits):
            for digit in digits:
                await ws.send(json.dumps(dict(type="dtmf", digit=digit)))
            return await hear()

        async with open_socket() as ws:
            await ws.send(json.dumps(setup))
            self.assertIn("PIN", await say(SAMPLE, "Request"))
            water = await press(cfg.pin)
            self.assertIn("still", water)
            trace["turns"].append(("Verified on test keypad", "", water))
            choice = "The still one, please." if cfg.pilot_from else "still water"
            consent = "I accept the split." if cfg.pilot_from else "accept the split"
            self.assertIn("200 liters", await say(choice, "Water choice"))
            first_quote = await say(consent, "First quote")
            self.assertIn("$796.00", first_quote)
            old = caller_digits(first_quote)
            self.assertNotIn("code", (await desk())["calls"][0]["state"])
            first = await capture("Original quote")
            await ws.send(json.dumps({"type": "interrupt"}))
            if repair:
                await ws.send(
                    json.dumps(
                        dict(type="prompt", turnState="start", last=False, voicePrompt="wait")
                    )
                )
                for digit in old:
                    await ws.send(json.dumps(dict(type="dtmf", digit=digit)))
                self.assertIn("180 liters", await say(CHANGE, "Correction"))
                edit = await capture("Revised draft")
                self.assertEqual(edit["phase"], "Substitute")
                self.assertFalse(edit["orders"])
                self.assertEqual(first["stock"], edit["stock"])
            else:
                self.assertIn(
                    "$35.00 less", await say("what if i changed the oil to eighteen boxes")
                )
                self.assertFalse((await desk())["orders"])
                self.assertIn("180 liters", await say("make that eighteen boxes"))
            final_quote = await say("accept the split", "New quote")
            self.assertIn("$761.00", final_quote)
            mismatch = await press(old)
            self.assertIn("doesn't match", mismatch)
            trace["turns"].append(("Old approval tried", "", mismatch))
            blocked = await capture("Old approval rejected")
            self.assertFalse(blocked["orders"])
            self.assertEqual(first["stock"], blocked["stock"])
            valid = caller_digits(final_quote)
            self.assertNotEqual(old, valid)
            placed = await press(valid)
            self.assertIn("placed", placed)
            trace["turns"].append(("Fresh approval entered", "", placed))
            booked = await capture("Fresh approval accepted")
            self.assertEqual(booked["orders"], 1)
            self.assertEqual(booked["stock"], dict(ST=850, SP=90, O10=0, O5=128, R25=176))
        for _ in range(40):
            if not (await desk())["live"]:
                break
            await asyncio.sleep(0.025)
        self.assertFalse((await desk())["live"])
        async with open_socket() as ws:
            await ws.send(json.dumps(dict(setup, connectionType="reconnect", reconnectAttempt=1)))
            self.assertIn("Back", await hear())
            await say("approve " + valid)
            receipt = await desk()
            recovered = await capture("Retry after reconnect")
            self.assertEqual(booked["stock"], recovered["stock"])
            self.assertEqual(len(receipt["orders"]), 1)
            self.assertEqual(receipt["orders"][0]["body"]["total"], 76100)
            self.assertEqual(receipt["orders"][0]["status"], "Placed")
            self.assertEqual(receipt["orders"][0]["receipt"], "local")
            self.assertEqual(receipt["orders"][0]["body"]["liters"], 180)
            self.assertEqual(receipt["calls"][0]["state"]["cart"], dict(oil=18, water=50, rice=100))
            self.assertIn(receipt["orders"][0]["id"], await say("order status"))
            self.assertTrue(
                (await client.get("/api/integrity", headers=operator))
                .raise_for_status()
                .json()["intact"]
            )
            for private in [ticket, form["From"], cfg.operator, cfg.token, cfg.account, sid]:
                self.assertNotIn(private, str(receipt))
                self.assertNotIn(private, str(trace))
            trace["audit"] = True
            return trace
